"""
Shared account resolver — maps (last4, account_kind) → holding_id.

Used by both the SMS ingest endpoint and the email ingest service so the
lookup logic lives in one place.
"""

import logging
from uuid import UUID

from sqlalchemy import cast, select, String
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.holdings import Holding

logger = logging.getLogger(__name__)


async def resolve_account(
    db: AsyncSession,
    last4: str,
    account_kind: str,
    person_id: UUID | None = None,
    institution: str | None = None,
) -> UUID | None:
    """
    Map the last-4 digits of an account/card number and its kind to a holding_id.

    account_kind: "cc" | "savings" | "wallet"
    person_id   : when given, only consider that person's holdings (prevents an
                  SMS/email resolving to another user's same-last4 account).
    institution : optional bank name hint (case-insensitive substring match on
                  Holding.institution). Used when last4 is absent from the source
                  message (e.g. Axis "debited towards" mandate format) to narrow
                  an empty-last4 match to the correct bank's account.
    Returns None if no active holding matches, OR if more than one does —
    an ambiguous last4 must not be silently booked to an arbitrary account;
    the caller's unresolved flow (unknown-accounts suggestion) surfaces it.
    """
    if account_kind == "cc":
        stmt = (
            select(Holding.id)
            .where(
                Holding.holding_type == "credit_card",
                Holding.is_active.is_(True),
                cast(Holding.metadata_["last4"].astext, String) == last4,
            )
        )
    elif account_kind == "wallet":
        # Wallets have no bank/account context. Pluxee carries a card last4
        # (matched the same way a credit card is); Amazon Pay Balance and
        # Airtel Wallet carry none — those rely entirely on the institution
        # hint, same as Axis's no-last4 mandate-debit SMS below.
        stmt = select(Holding.id).where(
            Holding.holding_type == "wallet",
            Holding.is_active.is_(True),
        )
        if last4:
            stmt = stmt.where(cast(Holding.metadata_["last4"].astext, String) == last4)
    else:
        # Match savings by full account_number SUFFIX or by explicit last4 field
        # (last4 is stored when the account was added via the "unknown accounts"
        # suggestion without a full account number). With no last4 at all (Axis
        # "debited towards" mandate SMS), fall through to the institution hint,
        # mirroring the wallet branch — not to "match every savings account".
        from sqlalchemy import func, or_

        stmt = select(Holding.id).where(
            Holding.holding_type == "savings_account",
            Holding.is_active.is_(True),
        )
        if last4:
            acct_number = cast(Holding.metadata_["account_number"].astext, String)
            stmt = stmt.where(
                or_(
                    # True suffix match. The old `LIKE '%<last4>'` was a
                    # *contains* match, so an account whose number merely had
                    # those digits mid-string could be booked instead.
                    func.right(acct_number, len(last4)) == last4,
                    cast(Holding.metadata_["last4"].astext, String) == last4,
                )
            )
    if person_id is not None:
        stmt = stmt.where(Holding.person_id == person_id)
    if institution is not None:
        stmt = stmt.where(Holding.institution.ilike(f"%{institution}%"))
    result = await db.execute(stmt.limit(2))
    ids = [row[0] for row in result.all()]
    if len(ids) > 1:
        logger.warning(
            "resolve_account: ambiguous match for last4=%r kind=%s institution=%r "
            "(≥2 holdings) — refusing to guess, treating as unresolved",
            last4, account_kind, institution,
        )
        return None
    return ids[0] if ids else None
