"""
SMS / email ingestion endpoint.

POST /v1/ingest/sms
  Auth   : X-API-Key header. Primary: a person's sms_ingest_token (identifies the
           user → account resolution is scoped to them). Legacy fallback: the
           global settings.sms_ingest_api_key (person inferred from holding).
  Body   : { "body": "<raw SMS>", "sender": "VM-HDFCBK-S", "received_at": "ISO8601" }
  Returns: { "status": "inserted"|"merged"|"duplicate"|"skipped"|"unresolved_account"|"bill_created",
             "id": uuid|null }

GET /v1/ingest/sms/status
  Auth   : session cookie (normal web auth)
  Returns: { "configured": bool, "has_token": bool }

GET  /v1/ingest/sms/token         → { "token": str }  (session auth, mints lazily)
POST /v1/ingest/sms/token/rotate  → { "token": str }  (session auth, new key)

GET /v1/ingest/sms/senders
  Auth   : X-API-Key header, same as POST /sms — fetched periodically by the
           Android app instead of a hardcoded on-device sender allowlist.
  Returns: { "senders": [{ "pattern": str, "provider": str, "kind": "bank"|"wallet" }] }

GET/POST/PATCH/DELETE /v1/ingest/sms/senders/manage[/{rule_id}]
  Auth   : session cookie — CRUD for the Settings "SMS Senders" UI.

GET /v1/ingest/activity
  Auth   : session cookie
  Query  : channel= (sms|email), status=, failures_only=true, limit= (max 200)
  Returns: list[IngestEventRead] — newest first

GET /v1/ingest/activity/unsupported
  Auth   : session cookie
  Returns: list[UnsupportedSender] — grouped failure senders, newest first

Flow:
  1. Authenticate via API key → resolve person (token) or None (legacy global key)
  2. Parse raw SMS → ParsedSMS (or skip if not a transaction)
  3. Resolve account: (last4, account_kind[, person]) → holding_id
  4. match_or_insert via matcher (Tier 0 ref + Tier 1 cross-source)
  5. Run rule-based categorization immediately on insert
  6. Write one row to ingest_events (best-effort, never aborts ingest)
"""

import logging
import secrets
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select, text

from api.core.config import settings
from api.core.deps import DB, PersonID
from api.models.bills import Bill
from api.models.holdings import Holding
from api.models.persons import Person
from api.models.sms_sender_rules import SmsSenderRule
from api.repos import persons as persons_repo
from api.schemas.ingest import (
    IngestEventRead,
    SmsSenderRuleCreate,
    SmsSenderRuleRead,
    SmsSenderRuleUpdate,
    UnknownAccount,
    UnsupportedSender,
)
from api.services.parser_gaps import annotate as _annotate_gap
from api.services.account_resolver import resolve_account
from api.services.bills import reconcile_bills
from api.services.categorization import apply_rules_to_txn
from api.services.email_ingest import (
    _resolve_account_by_bank,
    build_client_for_connection,
    reconcile_message,
    reconcile_unresolved,
)
from api.services.ingest_log import record_event
from api.services.matcher import Candidate, match_or_insert
from api.repos import connections as connections_repo
from api.repos import sms_sender_rules as sms_sender_rules_repo
from api.repos.bills import upsert_bill
from api.repos.holdings import adjust_wallet_balance, upsert_holding_valuation
from parsers.email_parser import NO_ACCOUNT_SENTINEL
from parsers.sms_parser import (
    parse_balance_sms,
    parse_sms,
    parse_statement_sms,
    parse_utility_bill_sms,
)

logger = logging.getLogger(__name__)
router = APIRouter()


class SMSIngestRequest(BaseModel):
    body:        str
    sender:      str
    received_at: str  # ISO 8601 e.g. "2025-06-16T10:34:59"


class SMSIngestResponse(BaseModel):
    status: str   # inserted | duplicate | skipped | unresolved_account
    id:     str | None = None


async def _resolve_ingest_person(db: DB, x_api_key: str | None) -> UUID | None:
    """
    Authenticate an SMS ingest request and return the person it belongs to.

    - Per-user token match  → that person's id (account resolution scoped to them).
    - Legacy global-key match → None (person inferred from the matched holding).
    - Anything else          → 401.
    """
    if not x_api_key:
        raise HTTPException(status_code=401, detail="Missing API key")

    person = await persons_repo.get_by_sms_token(db, x_api_key)
    if person is not None:
        if not person.is_active:
            raise HTTPException(status_code=403, detail="Account disabled")
        return person.id

    global_key = settings.sms_ingest_api_key
    # Constant-time compare — this is a bearer secret, same class as the login
    # invite code (auth.py uses secrets.compare_digest for exactly this reason).
    if global_key and secrets.compare_digest(str(x_api_key), str(global_key)):
        return None  # legacy path — holding-inferred person

    raise HTTPException(status_code=401, detail="Invalid API key")


@router.get("/sms/status")
async def sms_status(person_id: PersonID, db: DB) -> dict:
    """Return SMS webhook config state for the current user (requires session auth)."""
    person = await db.get(Person, person_id)
    return {
        "configured": bool(settings.sms_ingest_api_key),
        "has_token": bool(person and person.sms_ingest_token),
    }


@router.get("/sms/token")
async def sms_token(person_id: PersonID, db: DB) -> dict:
    """Return the current user's SMS ingest token, minting one on first view."""
    return {"token": await persons_repo.ensure_sms_token(db, person_id)}


@router.post("/sms/token/rotate")
async def rotate_sms_token(person_id: PersonID, db: DB) -> dict:
    """Issue a fresh SMS ingest token (the previous key stops working)."""
    return {"token": await persons_repo.rotate_sms_token(db, person_id)}


@router.get("/sms/senders")
async def sms_senders(
    db: DB,
    x_api_key: str | None = Header(default=None),
) -> dict:
    """
    Active SMS sender patterns to forward for ingestion — fetched periodically
    by the Android app instead of a hardcoded on-device list. Same auth as
    POST /sms; the legacy global-key path has no person to scope to, so it
    returns an empty list (that path predates per-person sender config).
    """
    person_id = await _resolve_ingest_person(db, x_api_key)
    if person_id is None:
        return {"senders": []}
    await sms_sender_rules_repo.ensure_defaults_if_empty(db, person_id)
    rules = await sms_sender_rules_repo.list_active_for_person(db, person_id)
    return {"senders": [{"pattern": r.sender_pattern, "provider": r.provider, "kind": r.kind} for r in rules]}


@router.get("/sms/senders/manage", response_model=list[SmsSenderRuleRead])
async def list_sms_sender_rules(person_id: PersonID, db: DB) -> list[SmsSenderRule]:
    """All sender rules (active + inactive) for the Settings UI (session auth)."""
    await sms_sender_rules_repo.ensure_defaults_if_empty(db, person_id)
    return await sms_sender_rules_repo.list_for_person(db, person_id)


@router.post("/sms/senders/manage", response_model=SmsSenderRuleRead)
async def create_sms_sender_rule(body: SmsSenderRuleCreate, person_id: PersonID, db: DB) -> SmsSenderRule:
    if body.kind not in ("bank", "wallet"):
        raise HTTPException(status_code=400, detail="kind must be 'bank' or 'wallet'")
    if not body.sender_pattern.strip():
        raise HTTPException(status_code=400, detail="sender_pattern is required")
    return await sms_sender_rules_repo.create(
        db, person_id, body.sender_pattern, body.provider, body.kind,
    )


@router.patch("/sms/senders/manage/{rule_id}", response_model=SmsSenderRuleRead)
async def update_sms_sender_rule(
    rule_id: UUID, body: SmsSenderRuleUpdate, person_id: PersonID, db: DB,
) -> SmsSenderRule:
    rule = await sms_sender_rules_repo.set_active(db, person_id, rule_id, body.is_active)
    if rule is None:
        raise HTTPException(status_code=404, detail="Sender rule not found")
    return rule


@router.delete("/sms/senders/manage/{rule_id}")
async def delete_sms_sender_rule(rule_id: UUID, person_id: PersonID, db: DB) -> dict:
    deleted = await sms_sender_rules_repo.delete(db, person_id, rule_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Sender rule not found")
    return {"deleted": True}


async def _resolve_statement_sms_holding(
    db: DB, person_id: UUID | None, summary,
) -> Holding | None:
    if summary.last4:
        account_id = await resolve_account(db, summary.last4, "cc", person_id=person_id)
    elif person_id is not None:
        account_id = await _resolve_account_by_bank(db, person_id, "federal", None, "credit_card")
    else:
        return None
    return await db.get(Holding, account_id) if account_id else None


async def _upsert_cc_statement_bill_from_sms(
    db: DB, holding: Holding, summary,
) -> None:
    """Upsert a CC statement bill from a parsed statement SMS and reconcile payments."""
    inst = (holding.institution or "").strip()
    inst_lower = inst.lower()
    if "axis" in inst_lower:
        bank_label = "Axis Bank"
    elif "icici" in inst_lower:
        bank_label = "ICICI Bank"
    elif "federal" in inst_lower:
        bank_label = "Federal Bank"
    else:
        bank_label = inst or "Credit Card"
    last4 = summary.last4 or (holding.metadata_ or {}).get("last4")
    biller = f"{bank_label} ••{last4}" if last4 else bank_label
    await upsert_bill(
        db,
        person_id=holding.person_id,
        kind="cc_statement",
        biller=biller,
        due_date=summary.due_date,
        amount_due=summary.total_due,
        min_due=summary.min_due,
        account_id=holding.id,
        statement_period=summary.statement_period or None,
        source="sms",
        category="credit_card",
    )
    await db.commit()
    try:
        await reconcile_bills(db, holding.person_id)
    except Exception:
        logger.exception("ingest/sms: bill reconciliation failed for %s (non-fatal)", biller)


async def _upsert_utility_bill_from_sms(
    db: DB, person_id: UUID, notice,
) -> None:
    """Upsert a utility bill from an app-notification-derived UtilityBillNotice."""
    biller = f"{notice.biller} ••{notice.account_ref}"
    await upsert_bill(
        db,
        person_id=person_id,
        kind="utility",
        biller=biller,
        due_date=notice.due_date,
        amount_due=notice.amount,
        statement_period=notice.period,
        source="sms",
        source_ref=f"notification:{notice.account_ref}",
        category=notice.category,
    )
    await db.commit()


async def _resolve_parsed_account(
    db: DB, person_id: UUID | None, parsed,
) -> UUID | None:
    """Resolve a parsed SMS's account. Falls back to a CC-only lookup when the
    SMS carried no card last4 (e.g. YES BANK payment receipts)."""
    account_id = await resolve_account(
        db, parsed.account_last4, parsed.account_kind,
        person_id=person_id, institution=parsed.bank,
    )
    if (
        account_id is None
        and person_id is not None
        and parsed.account_kind == "cc"
        and not parsed.account_last4
    ):
        account_id = await _resolve_cc_without_last4(db, person_id, parsed)
    return account_id


async def _resolve_cc_without_last4(db: DB, person_id: UUID, parsed) -> UUID | None:
    """
    Best-effort resolution for a credit-card SMS that has no card last4.
    Narrows to the card by matching the SMS's post-payment total/min due (when
    present) against each candidate card's latest open cc_statement bill;
    otherwise only resolves if the person has exactly one card at that bank.
    """
    q = select(Holding.id).where(
        Holding.person_id == person_id,
        Holding.holding_type == "credit_card",
        Holding.is_active.is_(True),
    )
    if parsed.bank:
        q = q.where(Holding.institution.ilike(f"%{parsed.bank}%"))
    ids = [row[0] for row in (await db.execute(q)).all()]
    if len(ids) == 1:
        return ids[0]
    if len(ids) < 2 or (parsed.cc_min_due is None and parsed.cc_total_due is None):
        return None

    def _close(a, b) -> bool:
        if a is None or b is None:
            return False
        return abs(Decimal(str(a)) - Decimal(str(b))) <= Decimal("0.01")

    matches: list[UUID] = []
    for hid in ids:
        row = (await db.execute(
            select(Bill.amount_due, Bill.min_due, Bill.due_date)
            .where(
                Bill.person_id == person_id,
                Bill.account_id == hid,
                Bill.kind == "cc_statement",
                Bill.status == "open",
            )
            .order_by(Bill.due_date.desc())
            .limit(1)
        )).first()
        if row is None:
            continue
        bill_amount, bill_min, bill_due = row
        due_ok = parsed.cc_due_date is None or bill_due == parsed.cc_due_date
        min_ok = parsed.cc_min_due is not None and _close(bill_min, parsed.cc_min_due)
        after_ok = (
            parsed.cc_total_due is not None
            and _close(Decimal(str(bill_amount)) - parsed.amount, parsed.cc_total_due)
        )
        if due_ok and (min_ok or after_ok):
            matches.append(hid)
    return matches[0] if len(matches) == 1 else None


async def _replay_sms_payload(
    db: DB,
    person_id: UUID,
    sender: str,
    raw: str,
    received_at: datetime,
    *,
    last4_filter: str | None = None,
) -> str | None:
    """
    Re-parse and apply a stored SMS body (txn, statement summary, or balance snapshot).
    Returns resulting status string, or None if skipped by last4_filter.
    """
    parsed = parse_sms(raw, sender, received_at)
    if parsed is not None:
        if last4_filter and parsed.account_last4 != last4_filter:
            return None
        account_id = await _resolve_parsed_account(db, person_id, parsed)
        if account_id is None:
            return "unresolved_account"
        holding = await db.get(Holding, account_id)
        if not holding:
            return "unresolved_account"
        signed = -parsed.amount if parsed.direction == "debit" else parsed.amount
        candidate = Candidate(
            account_id=account_id,
            person_id=holding.person_id,
            txn_date=parsed.txn_date,
            amount=signed,
            description_raw=parsed.description_raw,
            source="sms",
            txn_type=parsed.txn_type,
            txn_ref=parsed.txn_ref,
            merchant_clean=parsed.merchant,
            txn_time=received_at.time(),
            fx_currency=parsed.fx_currency,
            fx_amount=parsed.fx_amount,
        )
        txn_id, status = await match_or_insert(db, candidate)
        await db.commit()
        if status == "inserted" and txn_id:
            try:
                await apply_rules_to_txn(db, txn_id, holding.person_id)
            except Exception:
                pass
            try:
                await reconcile_bills(db, holding.person_id)
            except Exception:
                pass
            if parsed.available_balance is None:
                try:
                    await adjust_wallet_balance(db, holding, signed, parsed.txn_date)
                except Exception:
                    pass
        return status

    summary = parse_statement_sms(raw, sender, received_at)
    if summary is not None:
        holding = await _resolve_statement_sms_holding(db, person_id, summary)
        eff_last4 = summary.last4 or ((holding.metadata_ or {}).get("last4") if holding else None)
        if last4_filter and eff_last4 != last4_filter:
            return None
        if holding is None:
            return "unresolved_account"
        await _upsert_cc_statement_bill_from_sms(db, holding, summary)
        return "bill_created"

    bal = parse_balance_sms(raw, sender, received_at)
    if bal is not None:
        if last4_filter and bal.account_last4 != last4_filter:
            return None
        account_id = await resolve_account(
            db, bal.account_last4, bal.account_kind,
            person_id=person_id, institution=bal.bank,
        )
        if account_id is None:
            return "unresolved_account"
        await upsert_holding_valuation(db, account_id, bal.as_of_date, bal.balance)
        await db.commit()
        return "reconciled"

    utility = parse_utility_bill_sms(raw, sender)
    if utility is not None:
        if last4_filter and utility.account_ref != last4_filter:
            return None
        await _upsert_utility_bill_from_sms(db, person_id, utility)
        return "bill_created"

    return "skipped"


@router.post("/sms", response_model=SMSIngestResponse)
async def ingest_sms(
    body: SMSIngestRequest,
    db: DB,
    x_api_key: str | None = Header(default=None),
):
    # token → person_id, or None for the legacy global-key path
    token_person_id = await _resolve_ingest_person(db, x_api_key)

    try:
        received_at = datetime.fromisoformat(body.received_at)
    except ValueError:
        received_at = datetime.utcnow()

    try:
        parsed = parse_sms(body.body, body.sender, received_at)
    except Exception:
        # A parser crash must never 500 the webhook: the SMS would vanish with
        # no activity-log row at all. Record it as an `error` event (with the
        # raw body) so it shows up in SMS Activity and can be diagnosed.
        logger.exception("ingest/sms: parser failed for sender=%s", body.sender)
        await record_event(
            db,
            channel="sms",
            status="error",
            person_id=token_person_id,
            sender=body.sender,
            raw_body=body.body,
            error="Parser error — this SMS format could not be parsed",
            received_at=received_at,
        )
        return SMSIngestResponse(status="error")

    if parsed is None:
        # Not a transaction — check for a CC statement-generated summary before
        # giving up (these carry a billing summary, not a single transaction, so
        # they never come back from parse_sms/ParsedSMS).
        try:
            summary = parse_statement_sms(body.body, body.sender, received_at)
        except Exception:
            logger.exception("ingest/sms: statement parser failed for sender=%s", body.sender)
            summary = None
        if summary is not None:
            holding = await _resolve_statement_sms_holding(db, token_person_id, summary)
            bank_key = "federal" if summary.last4 is None else ("icici" if "icici" in body.sender.lower() else "axis")
            if holding is not None:
                await _upsert_cc_statement_bill_from_sms(db, holding, summary)
                holding_last4 = summary.last4 or (holding.metadata_ or {}).get("last4")
                await record_event(
                    db,
                    channel="sms",
                    status="bill_created",
                    person_id=holding.person_id,
                    sender=body.sender,
                    bank=bank_key,
                    last4=holding_last4,
                    amount=summary.total_due,
                    received_at=received_at,
                )
                return SMSIngestResponse(status="bill_created")
            await record_event(
                db,
                channel="sms",
                status="unresolved_account",
                person_id=token_person_id,
                sender=body.sender,
                raw_body=body.body,
                bank=bank_key,
                last4=summary.last4,
                amount=summary.total_due,
                received_at=received_at,
            )
            return SMSIngestResponse(status="unresolved_account")

        try:
            bal = parse_balance_sms(body.body, body.sender, received_at)
        except Exception:
            logger.exception("ingest/sms: balance parser failed for sender=%s", body.sender)
            bal = None
        if bal is not None:
            account_id = await resolve_account(
                db, bal.account_last4, bal.account_kind,
                person_id=token_person_id, institution=bal.bank,
            )
            if account_id is None:
                await record_event(
                    db,
                    channel="sms",
                    status="unresolved_account",
                    person_id=token_person_id,
                    sender=body.sender,
                    raw_body=body.body,
                    bank=bal.bank,
                    last4=bal.account_last4,
                    amount=bal.balance,
                    received_at=received_at,
                )
                return SMSIngestResponse(status="unresolved_account")
            await upsert_holding_valuation(db, account_id, bal.as_of_date, bal.balance)
            await db.commit()
            bal_holding = await db.get(Holding, account_id)
            await record_event(
                db,
                channel="sms",
                status="reconciled",
                person_id=bal_holding.person_id if bal_holding else token_person_id,
                sender=body.sender,
                bank=bal.bank,
                last4=bal.account_last4,
                amount=bal.balance,
                received_at=received_at,
            )
            return SMSIngestResponse(status="reconciled")

        try:
            utility = parse_utility_bill_sms(body.body, body.sender)
        except Exception:
            logger.exception("ingest/sms: utility bill parser failed for sender=%s", body.sender)
            utility = None
        if utility is not None and token_person_id is not None:
            await _upsert_utility_bill_from_sms(db, token_person_id, utility)
            try:
                await reconcile_bills(db, token_person_id)
            except Exception:
                logger.exception(
                    "ingest/sms: bill reconciliation failed for %s (non-fatal)",
                    utility.account_ref,
                )
            await record_event(
                db,
                channel="sms",
                status="bill_created",
                person_id=token_person_id,
                sender=body.sender,
                bank="apepdcl",
                last4=utility.account_ref,
                amount=utility.amount,
                received_at=received_at,
            )
            return SMSIngestResponse(status="bill_created")

        logger.debug("ingest/sms: skipped non-transaction from %s", body.sender)
        await record_event(
            db,
            channel="sms",
            status="skipped",
            person_id=token_person_id,
            sender=body.sender,
            raw_body=body.body,
            received_at=received_at,
        )
        return SMSIngestResponse(status="skipped")

    account_id = await _resolve_parsed_account(db, token_person_id, parsed)
    if account_id is None:
        logger.info(
            "ingest/sms: unresolved account last4=%s kind=%s bank=%s",
            parsed.account_last4, parsed.account_kind, parsed.bank,
        )
        await record_event(
            db,
            channel="sms",
            status="unresolved_account",
            person_id=token_person_id,
            sender=body.sender,
            raw_body=body.body,
            bank=parsed.bank,
            last4=parsed.account_last4,
            amount=parsed.amount,
            direction=parsed.direction,
            received_at=received_at,
        )
        return SMSIngestResponse(status="unresolved_account")

    holding = await db.get(Holding, account_id)
    if not holding:
        await record_event(
            db,
            channel="sms",
            status="unresolved_account",
            person_id=token_person_id,
            sender=body.sender,
            raw_body=body.body,
            bank=parsed.bank,
            last4=parsed.account_last4,
            received_at=received_at,
        )
        return SMSIngestResponse(status="unresolved_account")

    # Token path: the holding is already person-scoped, so holding.person_id ==
    # token_person_id. Legacy path: token_person_id is None and the holding is the
    # source of truth. Either way the holding's owner is correct.
    person_id = holding.person_id

    signed_amount = -parsed.amount if parsed.direction == "debit" else parsed.amount

    candidate = Candidate(
        account_id=account_id,
        person_id=person_id,
        txn_date=parsed.txn_date,
        amount=signed_amount,
        description_raw=parsed.description_raw,
        source="sms",
        txn_type=parsed.txn_type,
        txn_ref=parsed.txn_ref,
        merchant_clean=parsed.merchant,
        txn_time=received_at.time(),
        fx_currency=parsed.fx_currency,
        fx_amount=parsed.fx_amount,
    )
    txn_id, status = await match_or_insert(db, candidate)

    if parsed.available_balance is not None and parsed.account_kind in ("savings", "wallet"):
        try:
            await upsert_holding_valuation(
                db, holding.id, parsed.txn_date, parsed.available_balance, source="sms"
            )
        except Exception:
            logger.exception("ingest/sms: balance upsert failed for holding %s (non-fatal)", holding.id)

    await db.commit()

    if status == "inserted" and txn_id:
        try:
            # Single-row scope, not the full-person sweep — a person's entire
            # transaction history was being re-matched against every rule on
            # every inserted SMS, an O(N x rules) cost with no upper bound.
            await apply_rules_to_txn(db, txn_id, person_id)
        except Exception:
            logger.exception("ingest/sms: categorization failed for txn %s (non-fatal)", txn_id)
        try:
            await reconcile_bills(db, person_id)
        except Exception:
            logger.exception("ingest/sms: bill reconciliation failed for txn %s (non-fatal)", txn_id)
        if parsed.available_balance is None:
            try:
                await adjust_wallet_balance(db, holding, signed_amount, parsed.txn_date)
            except Exception:
                logger.exception("ingest/sms: wallet balance update failed for holding %s (non-fatal)", holding.id)

    logger.info(
        "ingest/sms: %s — %s %s %s last4=%s ref=%s",
        status, parsed.direction, parsed.amount, parsed.bank,
        parsed.account_last4, parsed.txn_ref,
    )
    await record_event(
        db,
        channel="sms",
        status=status,
        person_id=person_id,
        sender=body.sender,
        bank=parsed.bank,
        last4=parsed.account_last4,
        amount=parsed.amount,
        direction=parsed.direction,
        txn_ref=parsed.txn_ref,
        txn_id=txn_id,
        received_at=received_at,
    )
    return SMSIngestResponse(status=status, id=str(txn_id) if txn_id else None)


# ---------------------------------------------------------------------------
# Activity feed endpoints (session auth)
# ---------------------------------------------------------------------------

_FAILURE_STATUSES = ("skipped", "unresolved_account", "error")


@router.get("/activity", response_model=list[IngestEventRead])
async def activity_log(
    person_id: PersonID,
    db: DB,
    channel: str | None = Query(default=None),
    status: str | None = Query(default=None),
    failures_only: bool = Query(default=False),
    limit: int = Query(default=100),
    offset: int = Query(default=0),
) -> list[IngestEventRead]:
    """
    Unified SMS + email ingest activity — newest first, person-scoped.

    Sources:
      - ingest_events  : all channels, written by this service going forward
      - email_messages : historical email records written before ingest_events
                         existed; de-duped by external_id so an email processed
                         after migration only appears once (from ingest_events).
    """
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    pid = str(person_id)

    # Build optional WHERE fragments applied to both arms of the UNION.
    # We parameterise everything so there's no SQL injection risk.
    extra_where = ""
    params: dict = {"pid": pid, "lim": limit, "off": offset, "fail_statuses": list(_FAILURE_STATUSES)}

    if channel == "sms":
        extra_where = " AND channel = 'sms'"
    elif channel == "email":
        extra_where = " AND channel = 'email'"
    if failures_only:
        extra_where += " AND status = ANY(:fail_statuses)"
    if status:
        extra_where += " AND status = :status"
        params["status"] = status

    # email_messages arm: only when the caller hasn't filtered to sms-only
    email_arm = "" if channel == "sms" else f"""
        UNION ALL
        SELECT
            id,
            'email'           AS channel,
            person_id,
            status,
            sender,
            subject,
            NULL::text        AS raw_body,
            NULL::text        AS bank,
            NULL::text        AS last4,
            NULL::numeric     AS amount,
            NULL::text        AS direction,
            NULL::text        AS txn_ref,
            error,
            txn_id,
            gmail_msg_id      AS external_id,
            received_at,
            processed_at
        FROM email_messages
        WHERE person_id = :pid
          -- exclude rows already present in ingest_events (post-migration emails)
          AND gmail_msg_id NOT IN (
              SELECT external_id FROM ingest_events
              WHERE channel = 'email' AND external_id IS NOT NULL
                AND person_id = :pid
          )
          {("AND status = ANY(:fail_statuses)" if failures_only else "")}
          {("AND status = :status" if status else "")}
    """

    res = await db.execute(
        text(f"""
            SELECT id, channel, person_id, status, sender, subject, raw_body,
                   bank, last4, amount, direction, txn_ref, error, txn_id,
                   external_id, received_at, processed_at
            FROM (
                SELECT id, channel, person_id, status, sender, subject, raw_body,
                       bank, last4, amount, direction, txn_ref, error, txn_id,
                       external_id, received_at, processed_at
                FROM ingest_events
                WHERE person_id = :pid
                {extra_where}
                {email_arm}
            ) combined
            ORDER BY COALESCE(received_at, processed_at) DESC
            LIMIT :lim OFFSET :off
        """),
        params,
    )
    return [IngestEventRead(**dict(r)) for r in res.mappings().all()]


@router.get("/activity/unsupported", response_model=list[UnsupportedSender])
async def unsupported_senders(person_id: PersonID, db: DB) -> list[UnsupportedSender]:
    """
    Aggregate failure rows by (channel, sender) — shows which banks/cards
    don't have a parser yet, with count + last sample. Unions email_messages
    for historical email failures pre-dating ingest_events.
    """
    res = await db.execute(
        text("""
            SELECT
                channel,
                sender,
                count(*)::int                         AS count,
                max(processed_at)                     AS last_seen,
                (array_agg(subject    ORDER BY processed_at DESC) FILTER (WHERE subject    IS NOT NULL))[1] AS sample_subject,
                (array_agg(raw_body   ORDER BY processed_at DESC) FILTER (WHERE raw_body   IS NOT NULL))[1] AS sample_raw_body
            FROM (
                SELECT channel, sender, subject, raw_body, status, processed_at
                FROM ingest_events
                WHERE status = ANY(:fail_statuses)
                  AND person_id = :pid
                  AND sender IS NOT NULL

                UNION ALL

                SELECT
                    'email' AS channel, sender, subject,
                    NULL    AS raw_body, status, processed_at
                FROM email_messages
                WHERE status = ANY(:fail_statuses)
                  AND person_id = :pid
                  AND sender IS NOT NULL
                  AND gmail_msg_id NOT IN (
                      SELECT external_id FROM ingest_events
                      WHERE channel = 'email' AND external_id IS NOT NULL
                        AND person_id = :pid
                  )
            ) combined
            GROUP BY channel, sender
            ORDER BY max(processed_at) DESC
        """),
        {"fail_statuses": list(_FAILURE_STATUSES), "pid": str(person_id)},
    )
    rows = []
    for r in res.mappings().all():
        d = dict(r)
        ann = _annotate_gap(
            channel=d["channel"],
            sender=d["sender"],
            count=d["count"],
            sample_subject=d.get("sample_subject"),
            sample_raw_body=d.get("sample_raw_body"),
        )
        d["parser_candidate"] = ann.parser_candidate
        d["classification"]   = ann.classification
        d["txn_signal"]       = ann.txn_signal
        rows.append(UnsupportedSender(**d))
    # Parser candidates first, then by most-recent
    rows.sort(key=lambda x: (x.parser_candidate, x.last_seen), reverse=True)
    return rows


# ── Unknown-account detection ────────────────────────────────────────────────

_BANK_INSTITUTION = {
    "hdfc":  "HDFC Bank",
    "axis":  "Axis Bank",
    "kotak": "Kotak Mahindra Bank",
    "icici": "ICICI Bank",
}


def _infer_kind(channel: str, sender: str, bank: str) -> str:
    s = sender.lower()
    if any(p in s for p in ("credit_card", "cards@icici", "creditcard")):
        return "credit_card"
    if bank == "icici" and channel == "email":
        return "credit_card"
    return "savings_account"


def _suggested_nickname(bank: str, last4: str, kind: str) -> str:
    inst = _BANK_INSTITUTION.get(bank, bank.upper())
    label = "CC" if kind == "credit_card" else "Savings"
    return f"{inst} {label} ...{last4}"


@router.get("/unknown-accounts", response_model=list[UnknownAccount])
async def unknown_accounts(person_id: PersonID, db: DB) -> list[UnknownAccount]:
    """
    Accounts detected in ingest failures that have no matching holding.
    Grouped by (bank, last4) — excludes banks/last4 that already have a holding.
    """
    res = await db.execute(
        text("""
            SELECT
                (array_agg(ie.channel  ORDER BY ie.processed_at DESC))[1]           AS channel,
                (array_agg(ie.sender   ORDER BY ie.processed_at DESC))[1]           AS sender,
                ie.bank,
                ie.last4,
                count(*)::int                                                        AS count,
                (array_agg(ie.amount    ORDER BY ie.processed_at DESC)
                  FILTER (WHERE ie.amount    IS NOT NULL))[1]                        AS sample_amount,
                (array_agg(ie.direction ORDER BY ie.processed_at DESC)
                  FILTER (WHERE ie.direction IS NOT NULL))[1]                        AS sample_direction,
                max(ie.processed_at)                                                 AS last_seen,
                (array_agg(ie.raw_body  ORDER BY ie.processed_at DESC)
                  FILTER (WHERE ie.raw_body  IS NOT NULL))[1]                        AS sample_raw_body,
                (array_agg(ie.subject  ORDER BY ie.processed_at DESC)
                  FILTER (WHERE ie.subject  IS NOT NULL))[1]                         AS sample_subject
            FROM ingest_events ie
            WHERE ie.status = 'unresolved_account'
              AND ie.person_id = :pid
              AND ie.bank    IS NOT NULL
              AND ie.last4   IS NOT NULL
              -- email_parser's "no account digits in message" sentinel —
              -- never a real card/account suffix, would otherwise show as
              -- a phantom "new account" suggestion
              AND ie.last4   != :no_account_sentinel
              -- exclude combos already resolved by an existing holding
              AND NOT EXISTS (
                  SELECT 1 FROM holdings h
                  WHERE h.person_id = :pid
                    AND (h.metadata->>'last4' = ie.last4
                         OR right(h.metadata->>'account_number', 4) = ie.last4)
              )
              -- exclude combos the user has explicitly dismissed
              AND NOT EXISTS (
                  SELECT 1 FROM dismissed_untracked_accounts d
                  WHERE d.person_id = :pid
                    AND d.bank  = ie.bank
                    AND d.last4 = ie.last4
              )
            -- group by (bank, last4) only — resolve_account() never considers
            -- sender, and the same card can alert from multiple sender domains
            -- (e.g. ICICI's legacy icicibank.com vs RBI-mandated .bank.in),
            -- which previously produced a duplicate suggestion per sender
            GROUP BY ie.bank, ie.last4
            ORDER BY max(ie.processed_at) DESC
        """),
        {"pid": str(person_id), "no_account_sentinel": NO_ACCOUNT_SENTINEL},
    )
    out = []
    for r in res.mappings().all():
        kind = _infer_kind(r["channel"], r["sender"], r["bank"])
        out.append(UnknownAccount(
            bank=r["bank"],
            last4=r["last4"],
            account_kind=kind,
            institution=_BANK_INSTITUTION.get(r["bank"], r["bank"].upper()),
            suggested_nickname=_suggested_nickname(r["bank"], r["last4"], kind),
            count=r["count"],
            sample_amount=r["sample_amount"],
            sample_direction=r["sample_direction"],
            last_seen=r["last_seen"],
            sample_raw_body=r["sample_raw_body"],
            sample_sender=r["sender"],
            sample_subject=r["sample_subject"],
        ))
    return out


class DismissAccountRequest(BaseModel):
    bank: str
    last4: str


@router.post("/unknown-accounts/dismiss")
async def dismiss_unknown_account(
    body: DismissAccountRequest,
    person_id: PersonID,
    db: DB,
) -> dict:
    """Suppress a (bank, last4) pair from the untracked-accounts suggestion list."""
    await db.execute(
        text("""
            INSERT INTO dismissed_untracked_accounts (person_id, bank, last4)
            VALUES (:pid, :bank, :last4)
            ON CONFLICT (person_id, bank, last4) DO NOTHING
        """),
        {"pid": str(person_id), "bank": body.bank, "last4": body.last4},
    )
    await db.commit()
    return {"ok": True}


# ── Manual reconciliation ─────────────────────────────────────────────────────

class ReconcileRequest(BaseModel):
    last4: str | None = None  # omit to reconcile this person's entire backlog
    limit: int = 25
    offset: int = 0
    days: int | None = None
    include_sms: bool = True


class ReconcileResponse(BaseModel):
    recovered: int       # inserted | merged | duplicate
    still_skipped: int
    errors: int
    remaining: int = 0
    sms_recovered: int = 0
    sms_still_skipped: int = 0
    sms_errors: int = 0
    error_details: list[str] = []


async def _reconcile_sms(
    db: DB,
    person_id: UUID,
    *,
    last4: str | None = None,
    days: int | None = None,
) -> tuple[int, int, int]:
    """Replay skipped/unresolved/error SMS rows for this person."""
    date_filter = "AND received_at >= now() - make_interval(days => :days)" if days else ""
    params: dict = {"pid": str(person_id)}
    if days:
        params["days"] = days

    rows = (await db.execute(
        text(f"""
            SELECT id, sender, raw_body, received_at
            FROM ingest_events
            WHERE channel = 'sms'
              AND status IN ('skipped', 'unresolved_account', 'error')
              AND raw_body IS NOT NULL AND raw_body != ''
              AND person_id = :pid
              {date_filter}
            ORDER BY received_at ASC
            LIMIT 500
        """),
        params,
    )).mappings().all()

    recovered = still_skipped = errors = 0
    for row in rows:
        raw = row["raw_body"]
        sender = row["sender"] or ""
        received_at = row["received_at"] or datetime.utcnow()
        try:
            status = await _replay_sms_payload(
                db, person_id, sender, raw, received_at, last4_filter=last4,
            )
        except Exception as exc:
            logger.exception("ingest/reconcile: SMS replay failed for event %s", row["id"])
            errors += 1
            # Persist why so the row is diagnosable in SMS Activity instead of
            # being a silent repeat-failure forever.
            try:
                await db.rollback()
                await db.execute(
                    text("UPDATE ingest_events SET status = 'error', error = :err WHERE id = :eid"),
                    {"err": f"SMS replay failed: {exc}"[:500], "eid": str(row["id"])},
                )
                await db.commit()
            except Exception:
                logger.exception("ingest/reconcile: could not persist SMS replay error")
                try:
                    await db.rollback()
                except Exception:
                    pass
            continue
        if status is None:
            continue
        if status in ("inserted", "merged", "duplicate", "bill_created", "reconciled"):
            await db.execute(
                text("UPDATE ingest_events SET status = :status, error = NULL WHERE id = :eid"),
                {"status": status, "eid": str(row["id"])},
            )
            await db.commit()
            recovered += 1
        elif status == "unresolved_account":
            errors += 1
            # Keep the row in the backlog (adding the account later will recover
            # it) but store a helpful reason so the reconcile result can say
            # which SMS is stuck and what's missing.
            reason = "No matching account for this SMS — add the account, then reconcile again"
            try:
                p = parse_sms(raw, sender, received_at)
                if p is not None:
                    reason = (
                        f"No matching account for last4={p.account_last4 or '?'} "
                        f"({p.account_kind}, {p.bank or 'unknown bank'}) — add it in "
                        "Accounts, then reconcile again"
                    )
            except Exception:
                pass
            await db.execute(
                text("UPDATE ingest_events SET error = :err WHERE id = :eid"),
                {"err": reason[:500], "eid": str(row["id"])},
            )
            await db.commit()
        else:
            still_skipped += 1
    return recovered, still_skipped, errors


@router.post("/reconcile", response_model=ReconcileResponse)
async def reconcile(body: ReconcileRequest, person_id: PersonID, db: DB) -> ReconcileResponse:
    """
    Re-run this person's email + SMS ingest backlog (skipped/unresolved_account/error)
    in small batches so large backlogs never hit HTTP proxy timeouts.
    """
    # An unexpected failure (a transient DB/Gmail error mid-batch) used to
    # surface as a bare 500 with no clue. Map it to a 502 that says retrying is
    # safe, and log the traceback for the server logs.
    try:
        sms_recovered = sms_still_skipped = sms_errors = 0
        if body.include_sms and body.offset == 0:
            sms_recovered, sms_still_skipped, sms_errors = await _reconcile_sms(
                db, person_id, last4=body.last4, days=body.days,
            )
            try:
                await reconcile_bills(db, person_id)
            except Exception:
                logger.exception("ingest/reconcile: bill reconciliation failed for person %s", person_id)

        conns = [c for c in await connections_repo.list_for_person(db, person_id)
                 if c.provider == "google" and c.status == "active"]
        if not conns:
            if body.include_sms:
                return ReconcileResponse(
                    recovered=sms_recovered,
                    still_skipped=sms_still_skipped,
                    errors=sms_errors,
                    remaining=0,
                    sms_recovered=sms_recovered,
                    sms_still_skipped=sms_still_skipped,
                    sms_errors=sms_errors,
                )
            raise HTTPException(status_code=424, detail="No active Gmail connection — connect Gmail first")

        try:
            gmail_client = build_client_for_connection(conns[0])
        except Exception:
            logger.exception("ingest/reconcile: could not build Gmail client for person %s", person_id)
            raise HTTPException(
                status_code=424,
                detail="Gmail connection needs reconnecting — the stored token could not be used.",
            )

        counts, remaining = await reconcile_unresolved(
            db,
            gmail_client,
            person_id,
            last4=body.last4,
            limit=max(1, min(body.limit, 100)),
            offset=max(0, body.offset),
            days=body.days,
        )
        email_recovered = (
            counts.get("inserted", 0)
            + counts.get("merged", 0)
            + counts.get("duplicate", 0)
            + counts.get("bill_created", 0)
            + counts.get("reconciled", 0)
        )
        total_errors = counts.get("error", 0) + counts.get("unresolved_account", 0) + sms_errors
        error_details: list[str] = []
        if total_errors > 0:
            err_rows = (await db.execute(
                text("""
                    SELECT status, sender, subject, error
                    FROM email_messages
                    WHERE person_id = :pid AND status IN ('error', 'unresolved_account')
                    ORDER BY received_at DESC
                    LIMIT 5
                """),
                {"pid": str(person_id)},
            )).mappings().all()
            for er in err_rows:
                detail = (er["error"] or er["subject"] or er["sender"] or "unknown").strip()
                error_details.append(f"[{er['status']}] {er['sender'] or 'unknown'}: {detail[:180]}")
            # SMS failures live in ingest_events, not email_messages — without
            # this the toast showed a bare "1 error(s)" and never said which SMS.
            sms_err_rows = (await db.execute(
                text("""
                    SELECT status, sender, last4, bank, error
                    FROM ingest_events
                    WHERE person_id = :pid AND channel = 'sms'
                      AND status IN ('error', 'unresolved_account')
                    ORDER BY received_at DESC
                    LIMIT 5
                """),
                {"pid": str(person_id)},
            )).mappings().all()
            for er in sms_err_rows:
                fallback = (
                    f"no matching account (last4={er['last4'] or '?'}"
                    + (f", {er['bank']}" if er["bank"] else "") + ")"
                    if er["status"] == "unresolved_account"
                    else "this SMS could not be parsed"
                )
                detail = (er["error"] or fallback).strip()
                error_details.append(
                    f"[SMS {er['status']}] {er['sender'] or 'unknown'}: {detail[:180]}"
                )

        return ReconcileResponse(
            recovered=email_recovered + sms_recovered,
            still_skipped=counts.get("skipped", 0) + sms_still_skipped,
            errors=total_errors,
            remaining=remaining,
            sms_recovered=sms_recovered,
            sms_still_skipped=sms_still_skipped,
            sms_errors=sms_errors,
            error_details=error_details,
        )
    except HTTPException:
        raise
    except Exception:
        logger.exception("ingest/reconcile: failed for person %s", person_id)
        try:
            await db.rollback()
        except Exception:
            pass
        raise HTTPException(
            status_code=502,
            detail="Reconcile failed partway through — check the API logs for the traceback. Retrying is safe.",
        )


@router.post("/events/{event_id}/retry")
async def retry_ingest_event(event_id: UUID, person_id: PersonID, db: DB) -> dict:
    """Retry a single failed/skipped SMS or email ingest event."""
    row = (await db.execute(
        text("""
            SELECT id, channel, sender, raw_body, external_id, received_at
            FROM ingest_events
            WHERE id = :eid AND person_id = :pid
        """),
        {"eid": str(event_id), "pid": str(person_id)},
    )).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Ingest event not found")

    if row["channel"] == "sms":
        if not row["raw_body"]:
            raise HTTPException(status_code=400, detail="SMS event has no raw body to retry")
        status = await _replay_sms_payload(
            db, person_id, row["sender"] or "", row["raw_body"],
            row["received_at"] or datetime.utcnow(),
        )
        if status is None:
            status = "skipped"
        await db.execute(
            text("UPDATE ingest_events SET status = :status WHERE id = :eid"),
            {"status": status, "eid": str(event_id)},
        )
        await db.commit()
        return {"status": status}

    if row["channel"] == "email":
        if not row["external_id"]:
            raise HTTPException(status_code=400, detail="Email event has no Gmail message id")
        conns = [c for c in await connections_repo.list_for_person(db, person_id)
                 if c.provider == "google" and c.status == "active"]
        if not conns:
            raise HTTPException(status_code=424, detail="No active Gmail connection")
        try:
            gmail_client = build_client_for_connection(conns[0])
        except Exception:
            logger.exception("ingest/retry: could not build Gmail client for person %s", person_id)
            raise HTTPException(status_code=424, detail="Gmail connection needs reconnecting")
        status = await reconcile_message(
            db, gmail_client, row["external_id"], person_id,
            row["received_at"] or datetime.utcnow(),
        )
        return {"status": status}

    raise HTTPException(status_code=400, detail=f"Unsupported channel '{row['channel']}'")
