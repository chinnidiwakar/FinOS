"""Transfer auto-matching: debit↔credit pair suggestions across accounts.

Suggestions are derived on read from unpaired transactions and stored only via
a rejection memory (``rejected_transfer_pairs``) — there is no pending row
table. Confirm applies the same pairing mutations as the manual link-transfer
route, with an optional transfer kind that sets the structural category/type.
"""

from __future__ import annotations

import re
import uuid
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.holdings import Holding
from api.models.transactions import Transaction, TxnType
from api.models.transfer_matches import RejectedTransferPair
from api.schemas.transfer_matches import TransferLeg, TransferMatchRead

MANUAL_XFER_PREFIX = "manual_xfer:"
WINDOW_DAYS = 7
LOOKBACK_DAYS = 120
CANDIDATE_TXNS = 600
CONFIDENCE_RANK = {"high": 0, "medium": 1, "low": 2}

TRANSFER_KINDS: dict[str, tuple[str, TxnType]] = {
    "funds_movement": ("Transfer", TxnType.transfer),
    "cc_payment": ("Credit Card Payment", TxnType.cc_payment),
    "investment_contribution": ("Investments", TxnType.investment),
    "loan_payment": ("Loan Payment", TxnType.loan_payment),
}
INVESTMENT_HOLDING_TYPES = {
    "stock", "etf", "mutual_fund", "us_stock", "nps", "epf", "gold", "ppf", "fd", "crypto",
}
_STOP_TOKENS = {
    "from", "paid", "payment", "received", "transfer", "neft", "imps", "rtgs", "bank",
    "account", "card", "savings", "wallet", "credit", "debit", "www",
}


class TransferMatchError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def amount_tolerance(a: Decimal, b: Decimal) -> Decimal:
    larger = max(abs(Decimal(str(a))), abs(Decimal(str(b))))
    return max(Decimal("1"), (larger * Decimal("0.005")).quantize(Decimal("0.01")))


def ordered_pair(a: UUID, b: UUID) -> tuple[UUID, UUID]:
    return (a, b) if a.int < b.int else (b, a)


def _is_paired(txn: Transaction) -> bool:
    return bool(txn.transfer_pair_id) or bool(
        txn.txn_ref and txn.txn_ref.startswith(MANUAL_XFER_PREFIX)
    )


def _norm_ref(ref: str | None) -> str:
    return re.sub(r"\s+", "", ref or "").upper()


def _tokens(*values: str | None) -> set[str]:
    words: set[str] = set()
    for value in values:
        for word in re.findall(r"[a-z0-9]+", (value or "").lower()):
            if len(word) >= 4 and word not in _STOP_TOKENS and not word.isdigit():
                words.add(word)
    return words


def _meta(holding: Holding) -> dict:
    meta = holding.metadata_
    return meta if isinstance(meta, dict) else {}


def _last4(holding: Holding | None) -> str | None:
    if holding is None:
        return None
    meta = _meta(holding)
    explicit = meta.get("last4") or meta.get("last2")
    if explicit:
        return str(explicit)[-4:]
    digits = re.findall(r"\d+", str(meta.get("account_number") or ""))
    joined = "".join(digits)
    return joined[-4:] if joined else None


def account_label(holding: Holding | None) -> str:
    if holding is None:
        return "Account"
    nickname = holding.nickname or holding.holding_type.replace("_", " ").title()
    last4 = _last4(holding)
    return f"{nickname} ••{last4}" if last4 else nickname


def _leg(txn: Transaction, accounts: dict[UUID, Holding]) -> TransferLeg:
    txn_type = txn.txn_type.value if hasattr(txn.txn_type, "value") else str(txn.txn_type)
    return TransferLeg(
        id=txn.id,
        txn_date=txn.txn_date,
        amount=txn.amount,
        description_raw=txn.description_raw,
        merchant_clean=txn.merchant_clean,
        fee_amount=txn.fee_amount,
        account_id=txn.account_id,
        account_label=account_label(accounts.get(txn.account_id)),
        txn_type=txn_type,
        category=txn.category,
        user_category=txn.user_category,
    )


def transfer_kind_fields(kind: str | None) -> tuple[str, TxnType]:
    key = kind or "funds_movement"
    if key not in TRANSFER_KINDS:
        raise ValueError(f"kind must be one of: {', '.join(TRANSFER_KINDS)}")
    return TRANSFER_KINDS[key]


def suggest_transfer_kind(
    debit: Transaction, credit: Transaction, accounts: dict[UUID, Holding]
) -> str:
    cats = {(t.user_category or t.category) for t in (debit, credit)}
    types = {t.txn_type for t in (debit, credit)}
    if "Credit Card Payment" in cats or TxnType.cc_payment in types:
        return "cc_payment"
    if "Loan Payment" in cats or TxnType.loan_payment in types:
        return "loan_payment"
    if "Investments" in cats or TxnType.investment in types:
        return "investment_contribution"
    for leg in (debit, credit):
        holding = accounts.get(leg.account_id)
        if holding is None:
            continue
        if holding.holding_type == "credit_card":
            return "cc_payment"
        if holding.holding_type in INVESTMENT_HOLDING_TYPES:
            return "investment_contribution"
    return "funds_movement"


def score_pair(
    debit: Transaction, credit: Transaction, accounts: dict[UUID, Holding]
) -> tuple[str, str, Decimal, int] | None:
    """Return (confidence, reason, amount_diff, date_diff_days) or None."""
    if debit.id == credit.id or debit.account_id == credit.account_id:
        return None
    if not (debit.amount < 0 < credit.amount):
        return None
    if _is_paired(debit) or _is_paired(credit):
        return None
    if debit.nature is not None or credit.nature is not None:
        return None
    if debit.counterparty_id is not None or credit.counterparty_id is not None:
        return None
    if debit.is_pending or credit.is_pending:
        return None

    date_diff = abs((debit.txn_date - credit.txn_date).days)
    if date_diff > WINDOW_DAYS:
        return None

    debit_amt = abs(Decimal(str(debit.amount)))
    credit_amt = abs(Decimal(str(credit.amount)))
    amount_diff = abs(debit_amt - credit_amt).quantize(Decimal("0.01"))
    tol = amount_tolerance(debit_amt, credit_amt)
    if amount_diff > tol:
        return None

    ref_debit = _norm_ref(debit.txn_ref)
    ref_credit = _norm_ref(credit.txn_ref)
    if ref_debit and ref_credit and ref_debit != ref_credit:
        return None

    hints: list[str] = []
    if amount_diff == 0:
        hints.append("Exact amount")
        confidence = "medium"
    else:
        hints.append(f"Amount within ₹{tol}")
        confidence = "low"

    if ref_debit and ref_credit and ref_debit == ref_credit:
        confidence = "high"
        hints.append("Same ref")

    shared_tokens = _tokens(debit.description_raw, debit.merchant_clean) & _tokens(
        credit.description_raw, credit.merchant_clean
    )
    mentions_account = False
    for leg, other in ((debit, credit), (credit, debit)):
        other_holding = accounts.get(other.account_id)
        if other_holding is None:
            continue
        last4 = _last4(other_holding)
        haystack = f"{leg.description_raw or ''} {leg.merchant_clean or ''}".lower()
        if last4 and len(last4) >= 4 and last4 in haystack:
            mentions_account = True
            break
        label_words = [
            w for w in re.findall(r"[a-z]+", (other_holding.nickname or "").lower())
            if len(w) >= 4 and w not in _STOP_TOKENS
        ]
        if any(w in haystack for w in label_words):
            mentions_account = True
            break

    if shared_tokens:
        hints.append("Matching merchant text")
        if confidence == "low":
            confidence = "medium"
    if mentions_account:
        hints.append("Mentions the other account")
        if confidence == "low":
            confidence = "medium"

    if confidence == "low" and not (shared_tokens or mentions_account):
        # Tolerance-only pairing with no corroborating signal is too weak.
        return None

    hints.append("Same day" if date_diff == 0 else f"{date_diff}d apart")
    return confidence, " · ".join(dict.fromkeys(hints)), amount_diff, date_diff


async def find_transfer_matches(
    db: AsyncSession, person_id: UUID, limit: int = 50
) -> list[TransferMatchRead]:
    cutoff = date.today() - timedelta(days=LOOKBACK_DAYS)
    rows = list(
        (
            await db.execute(
                select(Transaction)
                .where(Transaction.person_id == person_id)
                .where(Transaction.txn_date >= cutoff)
                .where(Transaction.amount != 0)
                .where(Transaction.transfer_pair_id.is_(None))
                .where(Transaction.nature.is_(None))
                .where(Transaction.counterparty_id.is_(None))
                .where(Transaction.is_pending.is_(False))
                .where(
                    or_(
                        Transaction.txn_ref.is_(None),
                        Transaction.txn_ref.notlike(f"{MANUAL_XFER_PREFIX}%"),
                    )
                )
                .order_by(Transaction.txn_date.desc(), Transaction.id)
                .limit(CANDIDATE_TXNS)
            )
        ).scalars()
    )
    accounts = {
        h.id: h
        for h in (
            await db.execute(select(Holding).where(Holding.person_id == person_id))
        ).scalars()
    }
    rejected_rows = (
        await db.execute(
            select(RejectedTransferPair).where(RejectedTransferPair.person_id == person_id)
        )
    ).scalars()
    rejected = {frozenset((r.txn_a_id, r.txn_b_id)) for r in rejected_rows}

    debits = [t for t in rows if t.amount < 0]
    credits = [t for t in rows if t.amount > 0]
    matches: list[tuple[TransferMatchRead, int, float, int]] = []
    seen: set[frozenset[UUID]] = set()
    for debit in debits:
        for credit in credits:
            pair_key = frozenset((debit.id, credit.id))
            if pair_key in rejected or pair_key in seen:
                continue
            scored = score_pair(debit, credit, accounts)
            if scored is None:
                continue
            confidence, reason, amount_diff, date_diff = scored
            match = TransferMatchRead(
                debit=_leg(debit, accounts),
                credit=_leg(credit, accounts),
                confidence=confidence,
                reason=reason,
                amount_diff=amount_diff,
                date_diff_days=date_diff,
                suggested_kind=suggest_transfer_kind(debit, credit, accounts),
            )
            matches.append(
                (match, CONFIDENCE_RANK.get(confidence, 9), float(amount_diff), -match.debit.txn_date.toordinal())
            )
            seen.add(pair_key)

    matches.sort(key=lambda m: (m[1], m[0].date_diff_days, m[2], m[3]))
    return [m[0] for m in matches[:limit]]


async def apply_transfer_pair(
    db: AsyncSession,
    person_id: UUID,
    txn_id: UUID,
    counter_txn_id: UUID,
    *,
    kind: str = "funds_movement",
    allow_tolerance: bool = False,
    fee_amount: Decimal | None = None,
) -> tuple[Transaction, Transaction, UUID]:
    if txn_id == counter_txn_id:
        raise TransferMatchError(422, "Choose two different transactions")
    result = await db.execute(
        select(Transaction).where(
            Transaction.person_id == person_id,
            Transaction.id.in_([txn_id, counter_txn_id]),
        )
    )
    rows = {txn.id: txn for txn in result.scalars()}
    left = rows.get(txn_id)
    right = rows.get(counter_txn_id)
    if left is None or right is None:
        raise TransferMatchError(404, "Transaction not found")
    if _is_paired(left) or _is_paired(right):
        raise TransferMatchError(422, "One of these transactions is already linked")
    if left.account_id == right.account_id:
        raise TransferMatchError(422, "Transfer legs must belong to different accounts")
    if left.amount == 0 or right.amount == 0 or (left.amount > 0) == (right.amount > 0):
        raise TransferMatchError(422, "Transfer legs must have opposite directions")
    diff = abs(abs(left.amount) - abs(right.amount))
    if allow_tolerance:
        tol = amount_tolerance(left.amount, right.amount) + (
            Decimal(str(fee_amount)) if fee_amount is not None else Decimal("0")
        )
        if diff > tol:
            raise TransferMatchError(422, "Transfer legs must have the same amount")
    elif diff != 0:
        raise TransferMatchError(422, "Transfer legs must have the same amount")
    try:
        category, txn_type = transfer_kind_fields(kind)
    except ValueError as exc:
        raise TransferMatchError(422, str(exc))

    pair_id = uuid.uuid4()
    for txn in (left, right):
        txn.txn_type = txn_type
        txn.user_category = category
        txn.transfer_pair_id = pair_id
        txn.needs_review = False
    if fee_amount is not None:
        debit_leg = left if left.amount < 0 else right
        debit_leg.fee_amount = fee_amount
    await db.commit()
    await db.refresh(left)
    await db.refresh(right)
    return left, right, pair_id


async def confirm_transfer_match(
    db: AsyncSession,
    person_id: UUID,
    debit_id: UUID,
    credit_id: UUID,
    kind: str | None = None,
    fee_amount: Decimal | None = None,
) -> UUID:
    if debit_id == credit_id:
        raise TransferMatchError(422, "Choose two different transactions")
    rows = {
        t.id: t
        for t in (
            await db.execute(
                select(Transaction).where(
                    Transaction.person_id == person_id,
                    Transaction.id.in_([debit_id, credit_id]),
                )
            )
        ).scalars()
    }
    debit = rows.get(debit_id)
    credit = rows.get(credit_id)
    if debit is None or credit is None:
        raise TransferMatchError(404, "Transaction not found")
    if debit.amount >= 0:
        raise TransferMatchError(422, "debit_id must be the outflow leg")
    if credit.amount <= 0:
        raise TransferMatchError(422, "credit_id must be the inflow leg")
    _left, _right, pair_id = await apply_transfer_pair(
        db,
        person_id,
        debit_id,
        credit_id,
        kind=kind or "funds_movement",
        allow_tolerance=True,
        fee_amount=fee_amount,
    )
    return pair_id


async def reject_transfer_pair(
    db: AsyncSession, person_id: UUID, txn_a_id: UUID, txn_b_id: UUID
) -> None:
    if txn_a_id == txn_b_id:
        raise TransferMatchError(422, "Choose two different transactions")
    found = set(
        (
            await db.execute(
                select(Transaction.id).where(
                    Transaction.person_id == person_id,
                    Transaction.id.in_([txn_a_id, txn_b_id]),
                )
            )
        ).scalars()
    )
    if len(found) != 2:
        raise TransferMatchError(404, "Transaction not found")
    first, second = ordered_pair(txn_a_id, txn_b_id)
    await db.execute(
        pg_insert(RejectedTransferPair)
        .values(person_id=person_id, txn_a_id=first, txn_b_id=second)
        .on_conflict_do_nothing()
    )
    await db.commit()
