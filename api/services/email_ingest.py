"""
Gmail email ingest service.

Polls Gmail every ~5 minutes (registered in api/main.py lifespan).
For each unseen bank transaction alert:
  1. Parse with parsers/email_parser.py → resolve account → match_or_insert
  2. For statement PDF attachments → download → ingest_statement_file
  3. Record gmail_msg_id in email_messages table (idempotency)
  4. Label the message finos/processed (or finos/error)

The poller is silently disabled if GMAIL_REFRESH_TOKEN is not set.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.holdings import Holding
from api.repos.bills import upsert_bill
from api.repos.holdings import adjust_wallet_balance, upsert_holding_valuation
from api.services.account_resolver import resolve_account
from api.services.bills import reconcile_bills, settle_bill_by_account
from api.services.categorization import apply_rules_to_txn
from api.services.gmail_client import PROCESSED_LABEL, ERROR_LABEL, GmailClient, GmailMessageNotFound
from api.services.ingest_log import record_event
from api.services.matcher import Candidate, match_or_insert
from parsers.bill_email_parser import (
    BillNotice,
    extract_html_body,
    parse_airtel_bill_email,
    parse_airtel_black_bill_email,
    parse_airtel_receipt_amount,
    parse_amazonpay_bill_email,
    parse_onecard_bill_email,
    parse_onecard_statement_email,
)
from parsers.email_parser import (
    ParsedEmail,
    extract_email_body,
    parse_axis_cc_statement_email,
    parse_balance_email,
    parse_email_raw,
)
from parsers.sms_parser import _classify

logger = logging.getLogger(__name__)

# Scheduled poller query — only known bank-alert/statement senders, last 3 days (efficient)
_POLL_QUERY = (
    "from:(alerts@hdfcbank.bank.in OR alerts@axis.bank.in OR AxisBank.Alerts@axis.bank.in"
    " OR statements@axis.bank.in OR cc.statements@axis.bank.in"
    " OR Emailstatements.cards@hdfcbank.bank.in"
    " OR emailstatement@idbi.co.in"
    " OR estatement@yes.bank.in OR alerts@yes.bank.in"
    " OR credit_cards@icici.bank.in OR cards@icici.bank.in"
    " OR services@custcomm.icicibank.com OR services@customer.icici.bank.in"
    " OR services@customercomm.icicibank.com OR services@custcomm.icici.bank.in"
    " OR scapiacards@federalbank.co.in OR statement@getonecard.app OR no-reply@getonecard.app"
    " OR donotreply@camsonline.com"
    " OR no-reply@amazonpay.in OR ebill@airtel.com OR update@airtel.com)"
    " -label:finos/ok -label:finos/processed"
    " newer_than:3d"
)

# Manual "Sync now" discovery query — domain-scoped, 1 year window.
# Add bank/card domains here to pick up emails from senders not yet in
# _POLL_QUERY. Unknown senders land as 'skipped' in the activity log
# with raw body, making parser gaps visible and actionable.
_DISCOVERY_DOMAINS = [
    # --- Confirmed from real email samples ---
    "@hdfcbank.bank.in",        # HDFC alerts (confirmed in parser)
    "@axis.bank.in",            # Axis alerts (confirmed in parser)
    "@axisbankmail.in",         # Axis marketing/alert mailer domain
    "@axisbankmail.com",        # Axis alternate mailer
    "@alerts.sbi.co.in",       # SBI (confirmed via SBI official Twitter)

    # --- RBI .bank.in mandate (Oct 2025 deadline) — likely active ---
    "@sbi.bank.in",
    "@icici.bank.in",
    "@yes.bank.in",
    "@kotak.bank.in",
    "@indusind.bank.in",
    "@yesbank.bank.in",
    "@idfcfirstbank.bank.in",
    "@federalbank.bank.in",
    "@pnb.bank.in",
    "@canarabank.bank.in",
    "@unionbank.bank.in",
    "@bankofbaroda.bank.in",
    "@bob.bank.in",
    "@hsbc.bank.in",
    "@sc.bank.in",              # Standard Chartered
    "@rbl.bank.in",
    "@aubank.bank.in",          # AU Small Finance Bank
    "@equitasbank.bank.in",
    "@idbi.bank.in",
    "@idbi.co.in",
    "@idbibank.com",

    # --- Legacy / pre-mandate domains (still in use during transition) ---
    "@icicibank.com",
    "@kotak.com",
    "@sc.com",                  # Standard Chartered legacy
    "@indusind.com",
    "@yesbank.in",
    "@idfcfirstbank.com",
    "@federalbank.co.in",
    "@pnb.co.in",
    "@hsbc.co.in",

    # --- Fintechs / neo-banks / investments ---
    "@jupiter.money",
    "@fampay.in",
    "@niyo.co",
    "@onecard.app",
    "@getonecard.app",
    "@go-scapia.com",
    "@slicepay.in",
    "@proteantech.in",
    "@mailer.proteantech.in",
    "@cra-nsdl.com",
    "@nsdl.co.in",
    "@mmtcpamp.com",
    "@paytm.com",
]
# Known marketing/non-transaction senders detected via parser-gap analysis.
# Excluded from the discovery query so they don't clog the activity log.
# Add senders here when the gap detector consistently classifies them as "noise".
_NOISE_SENDERS = [
    "information@hdfcbank.bank.in",
    "information@mailers.hdfcbank.bank.in",
]

_DISCOVERY_QUERY = (
    "from:(" + " OR ".join(_DISCOVERY_DOMAINS) + ")"
    + (" -from:(" + " OR ".join(_NOISE_SENDERS) + ")" if _NOISE_SENDERS else "")
    + " -label:finos/ok -label:finos/processed"
    + " newer_than:365d"
)

# File extensions that statement parsers support
_PDF_EXTS = {".pdf", ".csv", ".xlsx", ".txt"}


_SUCCESS_STATUSES = {"inserted", "merged", "duplicate", "bill_created", "reconciled"}
_FAILURE_STATUSES = {"error", "unresolved_account"}


async def _is_processed(db: AsyncSession, gmail_msg_id: str, person_id: UUID) -> bool:
    res = await db.execute(
        text(
            "SELECT 1 FROM email_messages "
            "WHERE gmail_msg_id = :id AND person_id = :pid LIMIT 1"
        ),
        {"id": gmail_msg_id, "pid": str(person_id)},
    )
    return res.first() is not None


async def _record(
    db: AsyncSession,
    gmail_msg_id: str,
    person_id: UUID,
    status: str,
    txn_id: UUID | None = None,
    error: str | None = None,
    received_at: datetime | None = None,
    sender: str | None = None,
    subject: str | None = None,
) -> None:
    await db.execute(
        text("""
            INSERT INTO email_messages
                (gmail_msg_id, person_id, status, txn_id, error, received_at,
                 sender, subject, processed_at)
            VALUES
                (:mid, :pid, :status, :tid, :error, :rat, :sender, :subject, now())
            ON CONFLICT (person_id, gmail_msg_id) DO NOTHING
        """),
        {
            "mid": gmail_msg_id,
            "pid": str(person_id),
            "status": status,
            "tid": str(txn_id) if txn_id else None,
            "error": error,
            "rat": received_at,
            "sender": sender,
            "subject": subject,
        },
    )
    await db.commit()


def _parse_received_at(header_date: str | None) -> datetime:
    if not header_date:
        return datetime.utcnow()
    try:
        from email.utils import parsedate_to_datetime
        return parsedate_to_datetime(header_date).replace(tzinfo=None)
    except Exception:
        return datetime.utcnow()


def _extract_plain_text(raw: bytes) -> str | None:
    """Extract body from RFC822 bytes for failure logging; delegates to parser."""
    text = extract_email_body(raw)
    return text if text else None


# Bill-notification senders: HTML-body reminders/confirmations for utility
# bills, not bank transaction alerts or statement attachments. Matched by
# exact sender address (not whole-domain) — airtel.com in particular sends a
# lot of unrelated marketing mail that shouldn't be pulled into this path.
_BILL_NOTIFICATION_SENDERS = (
    "no-reply@amazonpay.in",
    "ebill@airtel.com",
    "update@airtel.com",
    "alert@getonecard.app",   # OneCard: third-party BBPS bill reminders (utility bills)
)


def _is_bill_notification_sender(sender: str) -> bool:
    sender_lower = sender.lower()
    return any(addr in sender_lower for addr in _BILL_NOTIFICATION_SENDERS)


async def _process_bill_notification(
    db: AsyncSession,
    raw: bytes,
    sender: str,
    subject: str,
    received_at: datetime,
    person_id: UUID,
) -> str:
    """
    Parse a bill reminder / payment-confirmation email (Amazon Pay Bharat
    Connect, Airtel) and upsert/settle the corresponding `kind="utility"`
    bill. These never insert a transaction row, only a bills-table row/state
    change, so there's no txn_id to return here (unlike _process_txn_alert).
    Status vocabulary deliberately doesn't reuse "inserted" (that means a
    *transaction* row landed elsewhere in the activity feed) — a reminder
    returns "bill_created", a settled payment returns "reconciled".

    Amazon Pay's own "Amazon Pay ICICI Bank Credit Card" bill reminder is
    silently skipped by the parser (unrecognized category) — that bill is
    already tracked via the CC statement pipeline and would otherwise
    duplicate as a second bill.
    """
    sender_lower = sender.lower()
    html = extract_html_body(raw)
    if not html:
        return "skipped"

    # Airtel Black carries the connection id and due date as custom MIME
    # headers on the multipart container ("homesId" / "dueDate") — read them
    # once here and hand them to the parser. Its body alone has the amount.
    homes_id = due_date_hdr = None
    try:
        import email as _email
        container = _email.message_from_bytes(raw)
        homes_id = str(container.get("homesId") or "") or None
        due_date_hdr = str(container.get("dueDate") or "") or None
    except Exception:
        logger.debug("email_ingest: could not read Airtel Black custom headers", exc_info=True)

    notice: BillNotice | None = None
    if "amazonpay.in" in sender_lower:
        notice = parse_amazonpay_bill_email(html, subject, received_at.date())
    elif "ebill@airtel.com" in sender_lower:
        # Airtel Black (bundled plan) first — the generic Wi-Fi/Mobile parser
        # only matches subjects that name a connection id.
        notice = parse_airtel_black_bill_email(
            html, subject, due_date_header=due_date_hdr, homes_id_header=homes_id,
        ) or parse_airtel_bill_email(html, subject)
    elif "alert@getonecard.app" in sender_lower:
        notice = parse_onecard_bill_email(html, subject)
    elif "update@airtel.com" in sender_lower:
        # Airtel's payment receipt carries no account reference at all —
        # only an amount, so there's no direct settle_bill_by_account match
        # possible here. Fall back to the existing merchant/amount sweep,
        # which already covers "utility" bills paid by channels other than
        # a first-party confirmation email.
        amount = parse_airtel_receipt_amount(html)
        if amount is None:
            return "skipped"
        reconciled = await reconcile_bills(db, person_id)
        return "reconciled" if reconciled else "skipped"

    if notice is None:
        return "skipped"

    biller = f"{notice.biller_name} ••{notice.account_ref}"

    if notice.event == "reminder":
        await upsert_bill(
            db,
            person_id=person_id,
            kind="utility",
            biller=biller,
            due_date=notice.due_date,
            amount_due=notice.amount,
            source="email",
            source_ref=f"{sender_lower.split('@')[0]}:{notice.account_ref}",
            category=notice.category,
        )
        await db.commit()
        logger.info(
            "email_ingest: utility bill upserted biller=%s due=%s amount=%s",
            biller, notice.due_date, notice.amount,
        )
        try:
            await reconcile_bills(db, person_id)
        except Exception:
            logger.exception("email_ingest: bill reconciliation failed (non-fatal)")
        return "bill_created"

    # notice.event == "paid"
    settled = await settle_bill_by_account(
        db, person_id, kind="utility", account_ref=notice.account_ref, paid_at=notice.paid_at,
        bbps_ref=notice.bbps_ref,
    )
    return "reconciled" if settled is not None else "skipped"


async def _process_txn_alert(
    db: AsyncSession,
    gmail_client: GmailClient,
    msg_id: str,
    raw: bytes,
    sender: str,
    subject: str,
    received_at: datetime,
    person_id: UUID,
) -> tuple[str, UUID | None, str | None, str | None, Decimal | None, str | None, str | None]:
    """
    Parse a transaction alert email, resolve account, ingest.
    Returns (status, txn_id, bank, last4, amount, direction, txn_ref) — all but
    status/txn_id are None when the email isn't a recognized transaction alert.
    """
    parsed: ParsedEmail | None = parse_email_raw(raw, sender, subject, received_at)
    if parsed is None:
        bal = parse_balance_email(raw, sender, subject, received_at)
        if bal is not None:
            account_id = await resolve_account(
                db, bal.account_last4, bal.account_kind,
                person_id=person_id, institution=bal.bank,
            )
            if account_id is None:
                return ("unresolved_account", None, bal.bank, bal.account_last4,
                        bal.balance, None, None)
            await upsert_holding_valuation(db, account_id, bal.as_of_date, bal.balance)
            await db.commit()
            return ("reconciled", None, bal.bank, bal.account_last4,
                    bal.balance, None, None)
        return "skipped", None, None, None, None, None, None

    account_id = await resolve_account(
        db, parsed.account_last4, parsed.account_kind,
        person_id=person_id, institution=parsed.bank,
    )
    if account_id is None:
        logger.info(
            "email_ingest: unresolved account last4=%s kind=%s bank=%s msg=%s",
            parsed.account_last4, parsed.account_kind, parsed.bank, msg_id,
        )
        return ("unresolved_account", None, parsed.bank, parsed.account_last4,
                parsed.amount, parsed.direction, parsed.txn_ref)

    holding = await db.get(Holding, account_id)
    if not holding:
        return ("unresolved_account", None, parsed.bank, parsed.account_last4,
                parsed.amount, parsed.direction, parsed.txn_ref)

    signed_amount = -parsed.amount if parsed.direction == "debit" else parsed.amount
    txn_type = _classify(parsed.merchant, parsed.description_raw)
    if parsed.txn_type and parsed.txn_type.value != "standard":
        txn_type = parsed.txn_type

    candidate = Candidate(
        account_id=account_id,
        person_id=holding.person_id,
        txn_date=parsed.txn_date,
        amount=signed_amount,
        description_raw=parsed.description_raw,
        source="email",
        txn_type=txn_type,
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
            # Single-row scope — see the matching comment in ingest.py's SMS
            # path. This runs once per email too, so the cost was the same.
            await apply_rules_to_txn(db, txn_id, holding.person_id)
            if parsed.merchant == "Amazon Pay Cashback":
                await db.execute(
                    text(
                        "UPDATE transactions SET category = 'Cashback' "
                        "WHERE id = :tid AND user_category IS NULL"
                    ),
                    {"tid": str(txn_id)},
                )
                await db.commit()
        except Exception:
            logger.exception("email_ingest: categorization failed for txn %s", txn_id)
        try:
            await reconcile_bills(db, holding.person_id)
        except Exception:
            logger.exception("email_ingest: bill reconciliation failed for txn %s", txn_id)
        try:
            await adjust_wallet_balance(db, holding, signed_amount, parsed.txn_date)
        except Exception:
            logger.exception("email_ingest: wallet balance update failed for txn %s", txn_id)
    elif txn_id and getattr(txn_type, "value", txn_type) == "cc_payment":
        # Even when a CC payment confirmation merges with or duplicates an earlier
        # alert (e.g. a CRED debit), still sweep open bills so it gets marked paid.
        try:
            await reconcile_bills(db, holding.person_id)
        except Exception:
            logger.exception("email_ingest: bill reconciliation failed for cc_payment txn %s", txn_id)

    logger.info(
        "email_ingest: %s — %s %s %s last4=%s ref=%s",
        status, parsed.direction, parsed.amount, parsed.bank,
        parsed.account_last4, parsed.txn_ref,
    )
    return (status, txn_id, parsed.bank, parsed.account_last4,
            parsed.amount, parsed.direction, parsed.txn_ref)


def _extract_attachments(raw: bytes) -> list[tuple[str, bytes]]:
    """
    Return list of (filename, content_bytes) for PDF/CSV/XLSX/TXT attachments.
    Extracts content directly from the RFC822 message bytes — no extra API call needed
    because get_raw() already returns the full message including attachment payloads.
    """
    import email as _e
    import email.policy
    try:
        msg = _e.message_from_bytes(raw, policy=email.policy.default)
        results = []
        for part in msg.walk():
            fn = part.get_filename("")
            if fn and Path(fn.lower()).suffix in _PDF_EXTS:
                payload = part.get_payload(decode=True)
                if payload:
                    results.append((fn, payload))
        return results
    except Exception:
        return []


_BANK_SENDER_MAP = {
    "axis.bank.in": "axis",
    "hdfcbank.bank.in": "hdfc",
    "hdfcbank.net": "hdfc",  # HDFC's "Combined Email Statement" sender — different domain from the alert/CC sender
    "icici.bank.in": "icici",
    "icicibank.com": "icici",
    "yes.bank.in": "yes",
    "kotak.bank.in": "kotak",
    "kotak.com": "kotak",
    "federalbank.co.in": "federal",  # Scapia Federal Credit Card (co-branded, issued by Federal Bank)
    "getonecard.app": "federal",     # Federal Bank OneCard
    "idbi.bank.in": "idbi",
    "idbi.co.in": "idbi",
    "idbibank.com": "idbi",
    "camsonline.com": "cams",        # CAMS/KFintech Consolidated Account Statement mailback
}

# "ending XX1234" / "ending in 1234" / mask runs of XX..XXXX, OR a single "X"
# immediately before exactly 4 digits ("Kotak A/c X3703") — some banks only
# reveal one masking character rather than a run of them.
_LAST4_RE = re.compile(r"(?:(?:ending|ending in|XX|XXXX)[\s\-]*(\d{4})|\bX(\d{4})\b)", re.IGNORECASE)

# Some banks only mask down to the last 2 digits in the statement subject
# ("Your Axis Bank Neo Credit Card Statement ending XX84 - May 2026") rather
# than revealing a full last4. Used as a fallback when _LAST4_RE finds nothing.
_LAST2_SUFFIX_RE = re.compile(r"(?:ending\s+XX|XX)(\d{2})\b", re.IGNORECASE)

# bank key (from _bank_from_sender) -> substring to match against Holding.institution
_BANK_INSTITUTION_HINTS = {
    "axis": "axis",
    "hdfc": "hdfc",
    "icici": "icici",
    "yes": "yes",
    "kotak": "kotak",
    "federal": "federal",
    "idbi": "idbi",
}


def _bank_from_sender(sender: str) -> str:
    """Derive a lowercase bank key from sender address."""
    sender_lower = sender.lower()
    for domain, bank in _BANK_SENDER_MAP.items():
        if domain in sender_lower:
            return bank
    return "unknown"


def _extract_last4(text: str) -> str | None:
    """Extract card/account last-4 digits from subject or filename."""
    m = _LAST4_RE.search(text)
    return (m.group(1) or m.group(2)) if m else None


def _extract_last2_suffix(text: str) -> str | None:
    """Extract a masked 2-digit card suffix when only that much is revealed."""
    m = _LAST2_SUFFIX_RE.search(text)
    return m.group(1) if m else None


def _metadata_last4(meta: dict | None) -> str:
    meta = meta or {}
    last4 = str(meta.get("last4") or "").strip()
    if last4:
        return last4
    account_number = str(meta.get("account_number") or "").strip()
    return account_number[-4:] if len(account_number) >= 4 else ""


def _extract_last4_from_idbi_filename(filename: str) -> str | None:
    """
    IDBI email statements carry the account suffix as the last underscore token:
      I_<DDMMYYYY>_<branch>_<seq>_<last6>.PDF  →  last-4 = trailing 4 of last6.
    Used only when the bank is IDBI (so date/sequence digits in other banks'
    filenames can never be misread as a card suffix).
    """
    m = re.search(r"_(\d{6,})$", Path(filename).stem)
    return m.group(1)[-4:] if m else None


def _statement_extra_passwords(
    bank: str,
    holding,
    subject: str,
    email_text: str | None,
) -> list[str]:
    """
    Password hints that can't be derived from name/DOB/last4.

    IDBI Bank e-statements are locked with the 8-digit Customer ID (CIF):
      - explicit `customer_id` / `cif` stored on holding metadata
      - labelled ids in the email body/subject ("Customer ID: …", "CIF No. …")
      - unlabelled standalone 8-digit numbers in the email/subject as a bounded
        fallback (wrong guesses only cost one failed PDF open)
      - IDBI account-number forms (cheap fallback for unusual statements)
    """
    from api.services.statement_password import (
        extract_customer_id_hints,
        holding_password_extras,
    )

    meta = (getattr(holding, "metadata_", None) or {}) if holding is not None else {}
    # Labelled ids from the email/subject first (the most specific signal), then
    # metadata identifiers and account-number fallbacks.
    hints: list[str] = extract_customer_id_hints(email_text, subject)
    hints.extend(holding_password_extras(bank, meta))

    if bank == "idbi":
        # Bounded scan of bare 8-digit tokens (IDBI CIF length) for emails whose
        # wording doesn't match the labelled patterns above.
        for text in (subject, email_text):
            if not text or len(hints) >= 16:
                continue
            for m in re.finditer(r"(?<!\d)(\d{8})(?!\d)", text):
                hints.append(m.group(1))
                if len(hints) >= 16:
                    break

    out: list[str] = []
    seen: set[str] = set()
    for h in hints:
        h = str(h).strip()
        if h and h not in seen:
            seen.add(h)
            out.append(h)
    return out


async def _resolve_account_by_bank(
    db: AsyncSession, person_id: UUID, bank: str, suffix: str | None, holding_type: str,
) -> UUID | None:
    """
    Fallback account resolution for statement emails that don't reveal a full
    last4 (Axis masks to 2 digits, HDFC's subject has no digits at all, and
    some relationship/combined statements have no per-account identifier in
    the subject at all). Matches this person's active holdings of the given
    type by institution name, narrowed by last-2-digit suffix when known.
    Only resolves when exactly one holding matches — an ambiguous match (e.g.
    two cards from the same bank, no suffix to narrow by) is left unresolved
    rather than guessed.
    """
    hint = _BANK_INSTITUTION_HINTS.get(bank)
    if hint is None:
        return None
    result = await db.execute(
        select(Holding.id, Holding.metadata_).where(
            Holding.person_id == person_id,
            Holding.holding_type == holding_type,
            Holding.is_active.is_(True),
            Holding.institution.ilike(f"%{hint}%"),
        )
    )
    rows = result.all()
    if suffix is not None:
        rows = [r for r in rows if _metadata_last4(r.metadata_).endswith(suffix)]
    return rows[0].id if len(rows) == 1 else None


async def _process_statement_attachment(
    db: AsyncSession,
    msg_id: str,
    sender: str,
    subject: str,
    filename: str,
    content: bytes,
    person_id: UUID,
    email_text: str | None = None,
) -> tuple[str, int, str | None, str | None]:
    """
    Ingest a CC or bank-account statement PDF attachment.
    Returns (status, inserted_count, last4, error_message).

    `email_text` is the message body (plain text, HTML stripped) when available —
    used to harvest non-derivable password hints such as an IDBI Customer ID.
    """
    from api.models.holdings import Holding
    from api.models.persons import Person
    from api.repos.statement_secrets import get_dob, get_override, set_override
    from api.services.statement_ingest import ingest_statement_bytes
    from api.services.statement_password import candidate_passwords as _candidate_passwords

    bank = _bank_from_sender(sender)

    # CAMS CAS emails are holdings snapshots, not transaction statements —
    # ingestion for these was retired 2026-08-07 (MFCentral is now the sole
    # MF sync path; this had no staleness guard and could silently overwrite
    # current holdings with an old re-surfaced email — see CLAUDE.md).
    if bank == "cams":
        logger.info("email_ingest: CAMS CAS email received but ingestion is retired — skipping (person=%s)", person_id)
        return "skipped", 0, None, None

    from api.services import statement_vault as vault

    try:
        vault_doc, _ = await vault.store_statement_document(
            db,
            person_id,
            filename,
            content,
            source="email",
            source_ref=msg_id,
            content_type="application/pdf" if filename.lower().endswith(".pdf") else None,
        )
    except Exception:
        logger.exception("email_ingest: failed to store statement in vault (non-fatal)")
        vault_doc = None

    async def _note(**fields) -> None:
        if vault_doc is None:
            return
        try:
            await vault.update_document_outcome(db, vault_doc, **fields)
        except Exception:
            logger.exception("email_ingest: failed to update vault outcome (non-fatal)")

    # Check investment PDFs (MMTC-PAMP Gold/Silver invoice, Protean NPS statement)
    # before bank-account resolution, since they create/update their own holdings.
    if filename.lower().endswith(".pdf"):
        import tempfile
        from pathlib import Path
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp.write(content)
            tmp_path = Path(tmp.name)
        try:
            from parsers.mmtc_pamp_pdf import parse_mmtc_pamp_invoice
            inv = parse_mmtc_pamp_invoice(tmp_path)
            if inv is not None:
                from sync.precious_metals_sync import sync_mmtc_pamp_invoice
                res = await sync_mmtc_pamp_invoice(db, person_id, inv)
                is_dup = res["status"] == "duplicate"
                await _note(
                    status="parsed",
                    parser_name="MmtcPampPdf",
                    parser_label="MMTC-PAMP invoice",
                    inserted=0 if is_dup else 1,
                    skipped=1 if is_dup else 0,
                    error=None,
                )
                return ("inserted" if not is_dup else "skipped"), (1 if not is_dup else 0), None, None

            from parsers.nps_statement_pdf import parse_protean_nps_pdf
            dob_pw = await get_dob(db, person_id)
            pw_candidates: list[str | None] = [None]
            stem_digits = "".join(ch for ch in Path(filename).stem if ch.isdigit())
            if len(stem_digits) >= 8:
                pw_candidates.append(stem_digits)
            # Check any explicit NPS holding password override first (works even without DOB).
            nps_holdings = (
                await db.execute(
                    select(Holding.id).where(
                        Holding.person_id == person_id,
                        Holding.holding_type == "nps",
                        Holding.is_active.is_(True),
                    )
                )
            ).scalars().all()
            for hid in nps_holdings:
                override = await get_override(db, person_id, hid)
                if override and override.get("password"):
                    pw_candidates.append(override["password"])
            if dob_pw:
                ddmm = dob_pw.strftime("%d%m")
                # Protean monthly email statements use first 4 letters of name (lowercase) + DDMM.
                person_name = (
                    await db.execute(select(Person.name).where(Person.id == person_id))
                ).scalar_one_or_none() or ""
                alpha_only = "".join(ch for ch in person_name if ch.isalpha())
                first_token = "".join(ch for ch in person_name.split()[0] if ch.isalpha()) if person_name.split() else ""
                for base in (first_token[:4], alpha_only[:4]):
                    if len(base) == 4:
                        pw_candidates.extend([
                            f"{base.lower()}{ddmm}",
                            f"{base.upper()}{ddmm}",
                            f"{base.capitalize()}{ddmm}",
                        ])
                pw_candidates.extend([dob_pw.strftime("%d%m%Y"), dob_pw.strftime("%d-%m-%Y")])
            # Deduplicate while preserving order.
            seen_pw: set[str | None] = set()
            dedup_pws: list[str | None] = []
            for cand in pw_candidates:
                if cand not in seen_pw:
                    seen_pw.add(cand)
                    dedup_pws.append(cand)
            for pw in dedup_pws:
                nps_parsed = parse_protean_nps_pdf(tmp_path, password=pw)
                if nps_parsed is not None:
                    from sync.nps_sync import sync_nps_statement
                    res = await sync_nps_statement(db, person_id, nps_parsed)
                    await _note(
                        status="parsed",
                        parser_name="ProteanNpsPdf",
                        parser_label="Protean NPS statement",
                        inserted=res["schemes_count"],
                        skipped=0,
                        error=None,
                    )
                    return "inserted", res["schemes_count"], res["pran_last4"], None
            if "proteantech.in" in sender.lower() or "cra-nsdl.com" in sender.lower():
                message = "Protean NPS PDF could not be unlocked or parsed — verify DOB/name or set an NPS holding password override in Settings"
                await _note(status="failed", error=message[:500])
                return (
                    "error",
                    0,
                    None,
                    message,
                )
        finally:
            tmp_path.unlink(missing_ok=True)

    last4 = _extract_last4(subject) or _extract_last4(filename)
    if last4 is None and bank == "idbi":
        last4 = _extract_last4_from_idbi_filename(filename)

    if last4 is not None:
        # last4 alone doesn't say which kind of account this is, and the two
        # are mutually exclusive in resolve_account() — try both kinds.  The
        # sender-derived bank is also required: last four digits are not
        # globally unique across a person's accounts.
        institution = _BANK_INSTITUTION_HINTS.get(bank)
        candidate_account_ids = [
            aid for aid in (
                await resolve_account(db, last4, "cc", person_id=person_id, institution=institution),
                await resolve_account(db, last4, "savings", person_id=person_id, institution=institution),
            )
            if aid is not None
        ]
    else:
        # No full last4 in the subject/filename — some banks (Axis) only
        # reveal a 2-digit suffix, others (HDFC) reveal nothing at all, and
        # relationship/combined statements often reveal no account identifier
        # in the subject/filename at all. Try matching this person's holdings
        # for the same bank instead, both kinds — which one is actually right
        # isn't decidable from the subject, so below we try ingestion against
        # each candidate in turn rather than committing to one up front.
        suffix = _extract_last2_suffix(subject) or _extract_last2_suffix(filename)
        candidate_account_ids = [
            aid for aid in (
                await _resolve_account_by_bank(db, person_id, bank, suffix, "credit_card"),
                await _resolve_account_by_bank(db, person_id, bank, suffix, "savings_account"),
            )
            if aid is not None
        ]

    if not candidate_account_ids and last4 is None and bank == "yes" and filename.lower().endswith(".pdf"):
        # YES BANK emails omit the card last4 even when a person holds multiple
        # YES BANK cards (e.g. Uni + Uni RuPay). Unlock page 1 with DOB and read
        # the masked card number directly from the PDF to route accurately.
        import tempfile
        from pathlib import Path
        from parsers.yes_bank_card_pdf import extract_card_last4

        dob_yes = await get_dob(db, person_id)
        person_yes = await db.get(Person, person_id)
        yes_pws = _candidate_passwords("yes", person_yes.name if person_yes else "", dob_yes, None, None)
        if yes_pws:
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
                tmp.write(content)
                tmp_path = Path(tmp.name)
            try:
                pdf_last4 = extract_card_last4(tmp_path, yes_pws)
            finally:
                tmp_path.unlink(missing_ok=True)
            if pdf_last4:
                resolved = await resolve_account(
                    db, pdf_last4, "cc",
                    person_id=person_id,
                    institution=_BANK_INSTITUTION_HINTS.get(bank),
                )
                if resolved is not None:
                    last4 = pdf_last4
                    candidate_account_ids = [resolved]

    if not candidate_account_ids:
        logger.info(
            "email_ingest: unresolved account last4=%s bank=%s subject=%r msg=%s",
            last4, bank, subject[:80], msg_id,
        )
        if last4 is not None:
            await _note(status="needs_account", error=None)
            return ("unresolved_account", 0, last4, None)
        await _note(status="unsupported", error="No matching account could be resolved for the attachment")
        return ("skipped", 0, last4, None)

    dob = await get_dob(db, person_id)
    person = await db.get(Person, person_id)
    person_name = person.name if person else ""

    # Try each resolution candidate in order (CC before savings) — a no-op
    # password derivation or a "no parser matched" ValueError means we picked
    # the wrong account for an ambiguous (no-last4) statement, so fall through
    # to the next candidate rather than giving up. A real password/parser
    # match (even with 0 new rows, e.g. an idempotent re-run) is terminal —
    # that confirms the account was right, just nothing new to insert.
    last_error: ValueError | None = None
    for account_id in candidate_account_ids:
        override = await get_override(db, person_id, account_id)
        holding = await db.get(Holding, account_id)
        holding_last4 = _metadata_last4(holding.metadata_) if holding else ""

        extras = _statement_extra_passwords(bank, holding, subject, email_text)
        candidates = _candidate_passwords(
            bank, person_name, dob, holding_last4 or last4, override, extras=extras,
        ) or [None]

        try:
            inserted, skipped_count, working_password = await ingest_statement_bytes(
                db,
                holding_id=account_id,
                person_id=person_id,
                filename=filename,
                content=content,
                candidate_passwords=candidates,
                source="email",
                source_ref=msg_id,
                return_password=True,
            )
        except ValueError as exc:
            last_error = exc
            continue
        except Exception as exc:
            # e.g. pdfminer's PdfminerException — str() is empty, so name the
            # type explicitly to keep the Activity error row readable.
            name = type(exc).__name__
            msg = str(exc)[:400]
            last_error = ValueError(
                f"{name} parsing '{filename}'" + (f": {msg}" if msg else "")
            )
            continue

        if bank == "idbi" and working_password and override.get("password") != working_password:
            # Persist the IDBI unlock password (the Customer ID) once it has
            # been proven — later statements unlock even when the email text
            # doesn't repeat it and no override was configured manually.
            try:
                await set_override(db, person_id, account_id, password=working_password)
                await db.commit()
            except Exception:
                logger.exception(
                    "email_ingest: could not persist IDBI statement password (non-fatal)"
                )

        await _note(
            status="parsed",
            inserted=inserted,
            skipped=skipped_count,
            error=None,
            holding_id=account_id,
        )
        return ("inserted" if inserted > 0 else "skipped"), inserted, last4, None

    if last_error is not None:
        logger.info("email_ingest: statement parse failed for '%s': %s", filename, last_error)
        message = str(last_error)
        if bank == "idbi" and "No parser matched" in message:
            message = (
                "IDBI Bank statements are locked with your Customer ID. Add your "
                "Customer ID as the statement password override for this account "
                "(Settings → Statement Unlock), then run Reconcile."
            )
        await _note(status="failed", error=message[:500])
        return "error", 0, last4, message[:500]

    logger.info(
        "email_ingest: no unlock data for person_id=%s bank=%s — statement skipped (set DOB in Settings)",
        person_id, bank,
    )
    message = "Missing DOB or statement unlock password in Settings"
    await _note(status="unsupported", error=message)
    return "skipped", 0, last4, message


async def _try_axis_cc_email_summary_backup(
    db: AsyncSession,
    plain_text: str | None,
    sender: str,
    subject: str,
    msg_id: str,
    person_id: UUID,
) -> tuple[str | None, Decimal | None] | None:
    """
    Fallback when an Axis CC statement email has no usable PDF/XLSX attachment
    or the attachment failed to parse/unlock: extract the billing summary from
    the email body so the CC bill is still created and reconciled.
    """
    if not plain_text or _bank_from_sender(sender) != "axis":
        return None
    summary = parse_axis_cc_statement_email(plain_text, subject)
    if summary is None:
        return None

    account_id: UUID | None = None
    if summary.last4 and len(summary.last4) == 4:
        account_id = await resolve_account(
            db, summary.last4, "cc", person_id=person_id, institution="axis",
        )
    else:
        suffix = summary.last4 if summary.last4 and len(summary.last4) == 2 else None
        account_id = await _resolve_account_by_bank(
            db, person_id, "axis", suffix, "credit_card",
        )

    if account_id is None:
        return None

    holding = await db.get(Holding, account_id)
    if holding is None:
        return None

    holding_last4 = (holding.metadata_ or {}).get("last4") or summary.last4
    biller = f"Axis Bank ••{holding_last4}" if holding_last4 else "Axis Bank"
    await upsert_bill(
        db,
        person_id=person_id,
        kind="cc_statement",
        biller=biller,
        due_date=summary.due_date,
        amount_due=summary.total_due,
        min_due=summary.min_due,
        account_id=holding.id,
        source="email",
        source_ref=msg_id,
        category="credit_card",
    )
    await db.commit()
    try:
        await reconcile_bills(db, person_id)
    except Exception:
        logger.exception("email_ingest: backup bill reconciliation failed for %s (non-fatal)", biller)
    logger.info(
        "email_ingest: Axis CC statement summary extracted from email body biller=%s due=%s amount=%s",
        biller, summary.due_date, summary.total_due,
    )
    return holding_last4, summary.total_due


async def process_message(
    db: AsyncSession,
    gmail_client: GmailClient,
    msg_id: str,
    person_id: UUID,
) -> str:
    """
    Process a single Gmail message. Returns final status string.
    Labels the message in Gmail, records in email_messages (idempotency),
    and records in ingest_events (activity feed).
    """
    if await _is_processed(db, msg_id, person_id):
        return "already_processed"

    try:
        raw = await gmail_client.get_raw(msg_id)
    except GmailMessageNotFound:
        await _record(db, msg_id, person_id, "skipped", error="message deleted in Gmail")
        await record_event(
            db,
            channel="email",
            status="skipped",
            person_id=person_id,
            external_id=msg_id,
            error="message deleted in Gmail",
        )
        return "skipped"
    if raw is None:
        await _record(db, msg_id, person_id, "error", error="could not fetch raw")
        await record_event(
            db,
            channel="email",
            status="error",
            person_id=person_id,
            external_id=msg_id,
            error="could not fetch raw",
        )
        await gmail_client.add_label(msg_id, ERROR_LABEL)
        return "error"

    # Parse minimal headers from raw
    import email as _e
    import email.policy
    try:
        msg_obj = _e.message_from_bytes(raw, policy=email.policy.default)
        sender   = msg_obj.get("From", "")
        subject  = msg_obj.get("Subject", "")
        received_at = _parse_received_at(msg_obj.get("Date"))
    except Exception:
        sender = subject = ""
        received_at = datetime.utcnow()

    # Extract plain text now — needed for failure raw_body before processing
    plain_text = _extract_plain_text(raw)

    # Branch: statement attachment → statement path; otherwise → txn alert path.
    # _extract_attachments already filters to _PDF_EXTS (pdf/csv/xlsx/txt —
    # everything the statement parser registry supports), so re-filtering to
    # ".pdf" only here silently dropped CSV/XLSX/TXT statements (e.g. Axis CC's
    # XLSX-on-request, HDFC's TXT format) straight into the txn-alert parser,
    # where they'd fail to parse and land "skipped" — same silent-miss class
    # as the Kotak incident. No re-filter needed; `attachments` is already right.
    statement_attachments = _extract_attachments(raw)

    status: str = "skipped"
    txn_id: UUID | None = None
    bank: str | None = None
    last4: str | None = None
    amount: Decimal | None = None
    direction: str | None = None
    txn_ref: str | None = None
    error_msg: str | None = None

    try:
        if "statement@getonecard.app" in sender.lower():
            html = extract_html_body(raw)
            summary = parse_onecard_statement_email(html, subject) if html else None
            if summary is not None:
                account_id = await _resolve_account_by_bank(db, person_id, "federal", None, "credit_card")
                holding = await db.get(Holding, account_id) if account_id else None
                if holding is not None:
                    holding_last4 = (holding.metadata_ or {}).get("last4")
                    biller = f"Federal Bank ••{holding_last4}" if holding_last4 else "Federal Bank"
                    await upsert_bill(
                        db,
                        person_id=person_id,
                        kind="cc_statement",
                        biller=biller,
                        due_date=summary.due_date,
                        amount_due=summary.total_due,
                        min_due=summary.min_due,
                        account_id=holding.id,
                        source="email",
                        source_ref=msg_id,
                        category="credit_card",
                    )
                    await db.commit()
                    try:
                        await reconcile_bills(db, person_id)
                    except Exception:
                        logger.exception("email_ingest: OneCard bill reconciliation failed (non-fatal)")
                    status = "bill_created"
                    bank = "federal"
                    last4 = holding_last4
                    amount = summary.total_due
        elif _is_bill_notification_sender(sender):
            # Checked first: Airtel's payment-receipt email carries a PDF
            # attachment too, which would otherwise be wrongly routed into
            # the bank-statement path below (bank="unknown" for airtel.com,
            # so it'd just land unresolved — but the bill-notification body
            # itself is the real signal here, not the PDF).
            status = await _process_bill_notification(db, raw, sender, subject, received_at, person_id)
            if status == "skipped" and "amazonpay.in" in sender.lower():
                # Not a BBPS utility bill — check if it's an Amazon Pay wallet
                # merchant payment (e.g. Swiggy) that won't appear elsewhere.
                status, txn_id, bank, last4, amount, direction, txn_ref = await _process_txn_alert(
                    db, gmail_client, msg_id, raw, sender, subject, received_at, person_id
                )
        elif statement_attachments:
            bank = _bank_from_sender(sender)
            for filename, content in statement_attachments:
                att_status, att_inserted, att_last4, att_err = await _process_statement_attachment(
                    db, msg_id, sender, subject, filename, content, person_id,
                    email_text=plain_text,
                )
                if att_inserted > 0:
                    status = att_status
                    last4 = att_last4
                    error_msg = None
                elif status == "skipped":
                    status = att_status
                    last4 = att_last4
                    if att_err:
                        error_msg = att_err
        else:
            status, txn_id, bank, last4, amount, direction, txn_ref = await _process_txn_alert(
                db, gmail_client, msg_id, raw, sender, subject, received_at, person_id
            )

        if status not in _SUCCESS_STATUSES:
            backup = await _try_axis_cc_email_summary_backup(
                db, plain_text, sender, subject, msg_id, person_id,
            )
            if backup is not None:
                status = "bill_created"
                bank = "axis"
                last4, amount = backup
                error_msg = None
    except Exception as e:
        err_str = (str(e) or type(e).__name__)[:500]
        logger.exception("email_ingest: error processing msg %s", msg_id)
        await _record(db, msg_id, person_id, "error", error=err_str, received_at=received_at,
                      sender=sender, subject=subject)
        await record_event(
            db,
            channel="email",
            status="error",
            person_id=person_id,
            sender=sender,
            subject=subject,
            raw_body=plain_text,
            error=err_str,
            external_id=msg_id,
            received_at=received_at,
        )
        await gmail_client.add_label(msg_id, ERROR_LABEL)
        return "error"

    await _record(db, msg_id, person_id, status, txn_id=txn_id, error=error_msg,
                  received_at=received_at, sender=sender, subject=subject)
    await record_event(
        db,
        channel="email",
        status=status,
        person_id=person_id,
        sender=sender,
        subject=subject,
        raw_body=plain_text if status in {"skipped", "unresolved_account", "error"} else None,
        bank=bank,
        last4=last4,
        amount=amount,
        direction=direction,
        txn_ref=txn_ref,
        error=error_msg,
        txn_id=txn_id,
        external_id=msg_id,
        received_at=received_at,
    )
    if status in _SUCCESS_STATUSES:
        await gmail_client.add_label(msg_id, PROCESSED_LABEL)
    elif status in _FAILURE_STATUSES:
        await gmail_client.add_label(msg_id, ERROR_LABEL)
    return status


def build_client_for_connection(connection) -> GmailClient:
    """Build a GmailClient from a stored google connection's (decrypted) token."""
    from api.core.config import settings
    from api.repos.connections import refresh_token_of

    return GmailClient(
        client_id=settings.google_oauth_client_id,
        client_secret=settings.google_oauth_client_secret,
        refresh_token=refresh_token_of(connection),
    )


async def reconcile_message(
    db: AsyncSession,
    gmail_client: GmailClient,
    msg_id: str,
    person_id: UUID,
    received_at_fallback: datetime,
) -> str:
    """
    Re-fetch and reprocess one previously skipped/unresolved_account/error email
    — the live poller never retries these (Gmail already labeled them processed).
    Returns the resulting status. Shared by reconcile_unresolved() (API-triggered)
    and scripts/replay_skipped_emails.py (CLI, supports a --dry-run preview this
    function does not).
    """
    try:
        return await _reconcile_message_inner(
            db, gmail_client, msg_id, person_id, received_at_fallback,
        )
    except Exception as exc:
        logger.exception("reconcile: unexpected error for msg %s", msg_id)
        try:
            await db.rollback()
        except Exception:
            pass
        # Persist the reason: previously the exception was swallowed and the
        # row was left as a bare "error" with an empty error column, so the
        # Activity page could never tell you *why* a message failed.
        try:
            await db.execute(
                text(
                    "UPDATE email_messages SET status = 'error', error = :err "
                    "WHERE gmail_msg_id = :mid AND person_id = :pid"
                ),
                {"err": (str(exc) or type(exc).__name__)[:1000], "mid": msg_id, "pid": str(person_id)},
            )
            await db.commit()
        except Exception:
            logger.exception("reconcile: could not persist error for msg %s", msg_id)
            try:
                await db.rollback()
            except Exception:
                pass
        return "error"


async def _persist_email_failure(
    db: AsyncSession, msg_id: str, person_id: UUID, error: str, status: str = "error",
) -> None:
    """Best-effort: write why an email failed so the Activity / Reconcile view
    can show a real reason instead of falling back to the subject line."""
    try:
        await db.rollback()
    except Exception:
        pass
    try:
        await db.execute(
            text(
                "UPDATE email_messages SET status = :status, error = :err "
                "WHERE gmail_msg_id = :mid AND person_id = :pid"
            ),
            {"status": status, "err": error[:1000], "mid": msg_id, "pid": str(person_id)},
        )
        await db.commit()
    except Exception:
        logger.exception("could not persist email failure for msg %s", msg_id)
        try:
            await db.rollback()
        except Exception:
            pass


async def _reconcile_message_inner(
    db: AsyncSession,
    gmail_client: GmailClient,
    msg_id: str,
    person_id: UUID,
    received_at_fallback: datetime,
) -> str:
    pid = str(person_id)
    try:
        raw = await gmail_client.get_raw(msg_id)
    except GmailMessageNotFound:
        await _record(db, msg_id, person_id, "skipped", error="message deleted in Gmail")
        await record_event(
            db,
            channel="email",
            status="skipped",
            person_id=person_id,
            external_id=msg_id,
            error="message deleted in Gmail",
        )
        return "skipped"
    except Exception as exc:
        logger.warning("reconcile: could not fetch %s", msg_id)
        await _persist_email_failure(
            db, msg_id, person_id,
            f"Could not fetch email from Gmail ({type(exc).__name__}) — retry reconcile",
        )
        return "error"
    if raw is None:
        await _persist_email_failure(
            db, msg_id, person_id,
            "Could not fetch email from Gmail (empty response) — retry reconcile",
        )
        return "error"

    import email as _e
    import email.policy as _ep
    try:
        msg_obj = _e.message_from_bytes(raw, policy=_ep.default)
        sender  = str(msg_obj.get("From", ""))
        subject = str(msg_obj.get("Subject", ""))
    except Exception:
        sender = subject = ""

    received_at = received_at_fallback
    plain_text = _extract_plain_text(raw)

    if _is_bill_notification_sender(sender):
        status = await _process_bill_notification(db, raw, sender, subject, received_at, person_id)
        if status in ("bill_created", "reconciled"):
            await db.execute(
                text("UPDATE email_messages SET status = :status, error = NULL WHERE gmail_msg_id = :mid AND person_id = :pid"),
                {"status": status, "mid": msg_id, "pid": pid},
            )
            await record_event(
                db, channel="email", status=status, person_id=person_id,
                sender=sender, subject=subject, external_id=msg_id, received_at=received_at,
            )
            await db.commit()
            await gmail_client.remove_label(msg_id, ERROR_LABEL)
            await gmail_client.add_label(msg_id, PROCESSED_LABEL)
        return status

    # See the matching comment in process_message — don't re-filter to ".pdf"
    # only, _extract_attachments already scopes to the supported _PDF_EXTS set.
    statement_attachments = _extract_attachments(raw)

    if statement_attachments:
        status = "skipped"
        last4: str | None = None
        att_err: str | None = None
        for filename, content in statement_attachments:
            att_status, att_inserted, att_last4, err = await _process_statement_attachment(
                db, msg_id, sender, subject, filename, content, person_id,
                email_text=plain_text,
            )
            if att_inserted > 0:
                status = att_status
                last4 = att_last4
                att_err = None
            elif status == "skipped":
                status = att_status
                last4 = att_last4
                att_err = err
        if status == "inserted":
            await db.execute(
                text("UPDATE email_messages SET status = :status, error = NULL WHERE gmail_msg_id = :mid AND person_id = :pid"),
                {"status": status, "mid": msg_id, "pid": pid},
            )
            await record_event(
                db, channel="email", status=status, person_id=person_id,
                sender=sender, subject=subject, bank=None, last4=last4,
                external_id=msg_id, received_at=received_at,
            )
            await db.commit()
            await gmail_client.remove_label(msg_id, ERROR_LABEL)
            await gmail_client.add_label(msg_id, PROCESSED_LABEL)
        elif status in ("error", "unresolved_account"):
            # Persist the reason from the attachment attempt (previously the
            # 4th tuple value was discarded, leaving error blank).
            await _persist_email_failure(
                db, msg_id, person_id,
                att_err or f"Statement attachment {status} (no parser matched)",
                status=status,
            )
        return status

    status, txn_id, bank, last4, amount, direction, txn_ref = await _process_txn_alert(
        db, gmail_client, msg_id, raw, sender, subject, received_at, person_id,
    )
    if status in ("inserted", "merged", "duplicate"):
        await db.execute(
            text("""
                UPDATE email_messages SET status = :status, txn_id = :txn_id, error = NULL
                WHERE gmail_msg_id = :mid AND person_id = :pid
            """),
            {"status": status, "txn_id": str(txn_id) if txn_id else None, "mid": msg_id, "pid": pid},
        )
        await record_event(
            db, channel="email", status=status, person_id=person_id,
            sender=sender, subject=subject, bank=bank, last4=last4,
            amount=amount, direction=direction, txn_ref=txn_ref, txn_id=txn_id,
            external_id=msg_id, received_at=received_at,
        )
        await db.commit()
        await gmail_client.remove_label(msg_id, ERROR_LABEL)
        await gmail_client.add_label(msg_id, PROCESSED_LABEL)
    return status


async def reconcile_unresolved(
    db: AsyncSession,
    gmail_client: GmailClient,
    person_id: UUID,
    *,
    last4: str | None = None,
    limit: int = 25,
    offset: int = 0,
    days: int | None = None,
) -> tuple[dict[str, int], int]:
    """
    Reconcile a batch of this person's email ingest backlog
    (skipped/unresolved_account/error). Returns (status_counts, remaining_count)
    so callers can page through large backlogs without hitting HTTP timeouts.
    """
    pid = str(person_id)
    date_filter = "AND em.received_at >= now() - make_interval(days => :days)" if days else ""
    params: dict = {"pid": pid, "lim": limit, "off": offset}
    if days:
        params["days"] = days

    if last4:
        params["last4"] = last4
        if len(last4) >= 2:
            params["suffix_pat"] = f"%XX{last4[-2:]}%"
            last4_match = "(ie.last4 = :last4 OR (ie.last4 IS NULL AND ie.subject ILIKE :suffix_pat))"
        else:
            last4_match = "ie.last4 = :last4"
        total = (await db.execute(
            text(f"""
                SELECT count(DISTINCT em.gmail_msg_id)
                FROM email_messages em
                JOIN ingest_events ie
                  ON ie.external_id = em.gmail_msg_id AND ie.channel = 'email'
                WHERE em.person_id = :pid
                  AND em.status IN ('skipped', 'unresolved_account', 'error')
                  AND {last4_match}
                  AND (ie.person_id = :pid OR ie.person_id IS NULL)
                  {date_filter}
            """),
            params,
        )).scalar_one()
        rows = (await db.execute(
            text(f"""
                SELECT DISTINCT em.gmail_msg_id, em.received_at
                FROM email_messages em
                JOIN ingest_events ie
                  ON ie.external_id = em.gmail_msg_id AND ie.channel = 'email'
                WHERE em.person_id = :pid
                  AND em.status IN ('skipped', 'unresolved_account', 'error')
                  AND {last4_match}
                  AND (ie.person_id = :pid OR ie.person_id IS NULL)
                  {date_filter}
                ORDER BY em.received_at DESC
                LIMIT :lim OFFSET :off
            """),
            params,
        )).mappings().all()
    else:
        date_filter_plain = "AND received_at >= now() - make_interval(days => :days)" if days else ""
        total = (await db.execute(
            text(f"""
                SELECT count(*) FROM email_messages
                WHERE person_id = :pid AND status IN ('skipped', 'unresolved_account', 'error')
                {date_filter_plain}
            """),
            params,
        )).scalar_one()
        rows = (await db.execute(
            text(f"""
                SELECT gmail_msg_id, received_at FROM email_messages
                WHERE person_id = :pid AND status IN ('skipped', 'unresolved_account', 'error')
                {date_filter_plain}
                ORDER BY received_at DESC LIMIT :lim OFFSET :off
            """),
            params,
        )).mappings().all()

    counts: dict[str, int] = {}
    for row in rows:
        status = await reconcile_message(
            db, gmail_client, row["gmail_msg_id"], person_id,
            row["received_at"] or datetime.utcnow(),
        )
        counts[status] = counts.get(status, 0) + 1
        if status in ("skipped", "unresolved_account", "error"):
            # Persist the replay outcome. Without this, an email that stays
            # unresolved_account (or now replays to skipped) keeps its stale
            # status forever — it's replayed on every reconcile, and a
            # skipped→unresolved_account flip stays invisible to the
            # reconcile error_details query (which filters on email status).
            try:
                await db.execute(
                    text(
                        "UPDATE email_messages SET status = :status "
                        "WHERE gmail_msg_id = :mid AND person_id = :pid"
                    ),
                    {"status": status, "mid": row["gmail_msg_id"], "pid": pid},
                )
                await db.commit()
            except Exception:
                logger.exception(
                    "reconcile: could not persist status for msg %s", row["gmail_msg_id"]
                )
                try:
                    await db.rollback()
                except Exception:
                    pass
    remaining = max(0, int(total) - (offset + len(rows)))
    return counts, remaining


async def sync_connection(
    db: AsyncSession, connection, *, discovery: bool = False
) -> dict[str, int]:
    """
    Poll and ingest new mail for a single google connection. Returns status counts.
    discovery=True: broad query (365d, no sender filter) for manual "Sync now" —
    finds ALL financial emails so unknown banks show as 'skipped' in activity log.
    discovery=False: narrow query (3d, known senders) for the scheduled poller.
    """
    client = build_client_for_connection(connection)
    query = _DISCOVERY_QUERY if discovery else _POLL_QUERY
    max_results = 200 if discovery else 50
    msg_ids = await client.list_new(query=query, max_results=max_results)
    # Gmail's messages.list returns newest-first. Process oldest-first instead —
    # a bill reminder and its payment confirmation can land in the same poll
    # window (user pays right after being reminded), and _process_bill_notification
    # only settles a bill that already exists. Newest-first would process the
    # confirmation before the reminder created the bill, permanently logging
    # "skipped" with no automatic retry (found on a real DHBVN payment: the
    # confirmation skipped, the reminder landed 5s later, and only a manual
    # reconcile 8 minutes on caught it).
    msg_ids = list(reversed(msg_ids))
    counts: dict[str, int] = {}
    for mid in msg_ids:
        status = await process_message(db, client, mid, connection.person_id)
        counts[status] = counts.get(status, 0) + 1
    return counts


async def run_email_ingest_job() -> None:
    """
    APScheduler entry point — iterates every active, auto-syncing google
    connection across all profiles. No-ops when there are none.
    Creates its own DB session (mirrors run_ingestion_job pattern).
    """
    from datetime import timezone

    from api.core.database import AsyncSessionLocal
    from api.repos.connections import get as get_connection, list_active_by_provider, set_status
    from api.services.categorization import run_categorization
    from api.services.connections.oauth import is_transient_network_error

    person_ids_with_new: set = set()

    async with AsyncSessionLocal() as db:
        connections = await list_active_by_provider(db, "google")
        targets = [(c.id, c.person_id, c.external_account) for c in connections]
    if not targets:
        return

    for conn_id, conn_person_id, external_account in targets:
        # Fresh session per connection: a failure in one connection rolls back
        # only that session and can never poison the rest of the run.
        async with AsyncSessionLocal() as db:
            conn = await get_connection(db, conn_person_id, conn_id)
            if conn is None:
                continue
            try:
                counts = await sync_connection(db, conn)
                await set_status(
                    db, conn, status="active", last_error=None,
                    last_synced_at=datetime.now(timezone.utc),
                )
                if counts:
                    logger.info(
                        "email_ingest: %s (%s) — %s",
                        external_account, conn_person_id, counts,
                    )
                    if counts.get("inserted", 0) > 0:
                        person_ids_with_new.add(conn_person_id)
            except Exception as e:  # noqa: BLE001 — isolate one bad connection
                logger.exception("email_ingest: connection %s failed", conn_id)
                await db.rollback()
                conn = await get_connection(db, conn_person_id, conn_id)
                if conn is None:
                    continue
                if is_transient_network_error(e):
                    logger.warning(
                        "email_ingest: transient network error for connection %s — keeping active for retry",
                        conn_id,
                    )
                    await set_status(db, conn, status="active", last_error=str(e)[:500])
                else:
                    await set_status(db, conn, status="error", last_error=str(e)[:500])

    if person_ids_with_new:
        async with AsyncSessionLocal() as db:
            for pid in person_ids_with_new:
                await run_categorization(db, pid)
