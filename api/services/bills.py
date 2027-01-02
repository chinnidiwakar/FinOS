"""
Bills service — the reminder engine on top of the `bills` table.

Four concerns:
  1. Derived status         — overdue / due_soon / upcoming computed from due_date.
  2. Source B (recurring)   — materialize predicted subscription/mandate debits
                              from api/services/recurring.py::detect_recurring.
  3. Reconciliation         — auto-mark a bill paid when a matching payment
                              transaction is found. Runs as a sweep (daily cron)
                              AND inline right after each ingest entry point
                              (SMS/email/statement) so same-day CC payments
                              reflect without waiting for the next morning.
  4. Digest                 — one LLM-composed nudge sentence/day (bill_digest),
                              cached in bill_digests so the LLM is called once
                              per person per day, not per page load.

run_bills_job() is the daily APScheduler entry point: materialize + reconcile +
digest for every person. Status is never persisted — it is derived on read.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.bills import Bill
from api.models.recurring import CONFIRMED, LIVE_STATUSES, RecurringSeries
from api.models.transactions import Transaction, TxnType
from api.repos import bill_digests
from api.repos.bills import dismiss, list_open, list_recent_paid, mark_paid, upsert_bill
from api.repos.recurring import list_series
from api.services.categorization import LLMSkipped, complete_text
from api.services.recurring import normalize_merchant
from api.services.recurring_sync import sync_recurring_series

logger = logging.getLogger(__name__)

DUE_SOON_DAYS = 5          # within this many days → "due_soon"
LOOKAHEAD_DAYS = 14        # predict recurring debits this far out
_RECONCILE_LOOKBACK = 60   # only scan transactions this recent when reconciling
_STALE_RECURRING_BILL_DAYS = 15  # auto-dismiss a recurring bill this many days
                                 # overdue once its series is no longer live


# ── Derived status ──────────────────────────────────────────────────────────────

def display_status(bill: Bill, today: date | None = None) -> str:
    """Compute the display state from persisted status + due_date."""
    if bill.status != "open":
        return bill.status          # "paid" | "dismissed" | "skipped"
    today = today or date.today()
    snoozed_until = getattr(bill, "snoozed_until", None)
    if snoozed_until is not None and snoozed_until >= today:
        return "snoozed"
    if bill.due_date < today:
        return "overdue"
    if (bill.due_date - today).days <= DUE_SOON_DAYS:
        return "due_soon"
    return "upcoming"


def series_tolerance(paid_amounts: list[Decimal], *, default: float = 0.02) -> Decimal:
    """Adaptive amount tolerance from a bill series' prior paid amounts.

    Wide spread → looser tolerance (clamped 2%..20%); sparse/flat history keeps
    the 2% default. Mirrors _amounts_match's fractional style.
    """
    values = [abs(Decimal(str(a))) for a in paid_amounts if a]
    if len(values) < 2:
        return Decimal(str(default))
    expected = sum(values, Decimal("0")) / len(values)
    if expected <= 0:
        return Decimal(str(default))
    spread = max(values) - min(values)
    ratio = spread / (2 * expected)
    return max(Decimal(str(default)), min(Decimal("0.20"), ratio))


def days_until_due(bill: Bill, today: date | None = None) -> int:
    today = today or date.today()
    return (bill.due_date - today).days


# ── Source B: recurring → predicted bills ─────────────────────────────────────────

async def _open_recurring_bills_for_ref(db: AsyncSession, person_id: UUID, source_ref: str) -> list[Bill]:
    res = await db.execute(
        select(Bill).where(
            Bill.person_id == person_id,
            Bill.status == "open",
            Bill.source == "recurring",
            Bill.source_ref == source_ref,
        )
    )
    return list(res.scalars())


async def _supersede_and_expire_recurring_bills(
    db: AsyncSession, person_id: UUID, all_series: list[RecurringSeries]
) -> int:
    """
    Two decay modes a materialized recurring bill can hit, neither of which
    used to retract it:
      1. Shifted prediction — a live series recomputes next_expected (new
         occurrence, revised cadence) while an older bill for the *previous*
         next_expected is still open → dismiss the stale one so there's only
         ever one open reminder per series.
      2. Cancelled/rejected series — the series itself moved off active/
         confirmed (a human rejected it, or the LLM called it a one-off) but
         its last materialized bill is still open, sitting "overdue" forever.
         Dismissed once it's more than _STALE_RECURRING_BILL_DAYS past due —
         never touches manual/email-sourced bills, and never touches a series
         still live (which is handled by mode 1 instead).
    Returns the number of bills dismissed.
    """
    today = date.today()
    dismissed_count = 0

    for s in all_series:
        if s.direction != "expense":  # income series never materialize bills
            continue
        source_ref = f"{s.kind}:{s.merchant_key}"
        open_bills = await _open_recurring_bills_for_ref(db, person_id, source_ref)
        if not open_bills:
            continue

        if s.status in LIVE_STATUSES and s.next_expected is not None:
            for b in open_bills:
                if b.due_date != s.next_expected:
                    await dismiss(db, person_id, b.id)
                    dismissed_count += 1
        elif s.status not in LIVE_STATUSES:
            for b in open_bills:
                if (today - b.due_date).days > _STALE_RECURRING_BILL_DAYS:
                    await dismiss(db, person_id, b.id)
                    dismissed_count += 1

    return dismissed_count


async def materialize_recurring_bills(db: AsyncSession, person_id: UUID) -> int:
    """
    Turn live recurring series into upcoming `subscription` bills.

    Refreshes the persisted recurring_series first (detection only — LLM
    adjudication runs in its own job), then materializes the ones we trust:
    high-confidence active series, plus anything the user explicitly confirmed.
    Only those whose next_expected falls within LOOKAHEAD_DAYS (and not in the
    past) are created. Idempotent via the (person, kind, biller, due_date) key.

    Before creating anything, also retracts stale predicted bills — see
    _supersede_and_expire_recurring_bills.
    """
    await sync_recurring_series(db, person_id, use_llm=False)

    today = date.today()
    horizon = today + timedelta(days=LOOKAHEAD_DAYS)
    all_series = await list_series(db, person_id)
    dismissed_count = await _supersede_and_expire_recurring_bills(db, person_id, all_series)

    series = [s for s in all_series if s.status in LIVE_STATUSES and s.direction == "expense"]

    created = 0
    for s in series:
        trusted = s.confidence == "high" or s.status == CONFIRMED
        if not trusted or s.next_expected is None:
            continue
        if not (today <= s.next_expected <= horizon):
            continue
        await upsert_bill(
            db,
            person_id=person_id,
            kind="subscription",
            biller=s.merchant_label,
            due_date=s.next_expected,
            amount_due=Decimal(str(s.typical_amount)),
            source="recurring",
            source_ref=f"{s.kind}:{s.merchant_key}",
            category="subscription",
        )
        created += 1
    if created or dismissed_count:
        await db.commit()
    return created


# ── Reconciliation ────────────────────────────────────────────────────────────────

def _amounts_match(a: Decimal, b: Decimal, *, tol: float = 0.02) -> bool:
    """True if a and b are within `tol` (fractional) or ₹1 of each other."""
    a, b = abs(Decimal(a)), abs(Decimal(b))
    diff = abs(a - b)
    return diff <= Decimal("1") or (b > 0 and diff / b <= Decimal(str(tol)))


async def _recent_txns(db: AsyncSession, person_id: UUID, since: date) -> list[Transaction]:
    res = await db.execute(
        select(Transaction)
        .where(Transaction.person_id == person_id, Transaction.txn_date >= since)
        .order_by(Transaction.txn_date)
    )
    return list(res.scalars())


MAX_OVERPAYMENT = Decimal("1.2")  # cc_statement match must be within 20% over amount_due


def _fits_sibling_better(
    amount: Decimal, bill: Bill, siblings: list[tuple[UUID, Decimal]]
) -> bool:
    """
    True if `amount` is a tight (`_amounts_match`) fit for a *different*
    cc_statement bill on the same card while not itself being a tight fit for
    `bill`'s own total — i.e. this transaction is really some other bill's
    payment that happens to also fall inside `bill`'s much looser 50–120% band.

    Guards a real incident (2026-08): a ₹25,534 card payment exactly matched
    an older, already-closed HDFC bill's total, but the older bill had no
    paid_txn_id recorded (closed manually before the payment was even
    ingested — its statement lists payments as line items, so a payment can
    land in the DB weeks after the due date it actually settled). With the
    older bill no longer `open`, nothing stopped the payment from being
    loosely absorbed by the *next* cycle's bill instead, whose real total was
    ~18% higher — `paid_txn_id` still pointed at a real transaction, but the
    wrong one, so the actual bill silently looked paid without ever being
    paid. Comparing against sibling bills regardless of their status (not
    just other currently-`open` ones, which `claimed` already covers) is what
    catches this, since the true owner of the payment was already settled.
    """
    if _amounts_match(amount, bill.amount_due):
        return False
    return any(
        sib_id != bill.id and _amounts_match(amount, sib_amount)
        for sib_id, sib_amount in siblings
    )


_PERIOD_DATE_FMTS = ("%d %b %y", "%d %b %Y", "%d %b, %Y", "%B %d, %Y", "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d")


def _statement_period_end(period: str | None) -> date | None:
    """Extract the closing date from statement_period strings like '05 Nov 26 to 04 Dec 26'."""
    if not period:
        return None
    parts = [p.strip() for p in period.replace(" - ", " to ").split(" to ") if p.strip()]
    if len(parts) < 2:
        return None
    end_raw = parts[-1]
    for fmt in _PERIOD_DATE_FMTS:
        try:
            return datetime.strptime(end_raw, fmt).date()
        except ValueError:
            continue
    return None


def _find_payment_for(
    bill: Bill,
    txns: list[Transaction],
    claimed: set[UUID],
    siblings: list[tuple[UUID, Decimal]] | None = None,
    *,
    tol: Decimal = Decimal("0.02"),
    rejected_txn_ids: frozenset[UUID] = frozenset(),
) -> Transaction | None:
    """
    Return the transaction that most plausibly settles this bill, or None.

    `claimed` holds txn ids already linked to another bill earlier in this same
    sweep — a single payment can only ever settle one bill, so once taken it's
    no longer a candidate for the rest of the sweep.

    `siblings` holds (bill_id, amount_due) for every other cc_statement bill
    on the same card, of any status — used to reject a candidate that's a
    much better (tight) fit for one of them. See `_fits_sibling_better`.
    """
    if bill.kind == "cc_statement":
        # A card payment lands on the card holding as a cc_payment, on/before the
        # due date (allow a short grace window). Magnitude ≥ min_due, ~ amount_due.
        # Clamp lo to the statement closing date when known so a payment from
        # the *previous* billing cycle can never settle this cycle's bill.
        lo = bill.due_date - timedelta(days=45)
        period_end = _statement_period_end(bill.statement_period)
        if period_end is not None and period_end > lo:
            lo = period_end
        hi = bill.due_date + timedelta(days=15)
        floor = abs(bill.min_due) if bill.min_due else abs(bill.amount_due) * Decimal("0.5")
        ceiling = abs(bill.amount_due) * MAX_OVERPAYMENT
        best: Transaction | None = None
        for t in txns:
            if t.id in claimed or t.id in rejected_txn_ids:
                continue
            if bill.account_id and t.account_id != bill.account_id:
                continue
            if t.txn_type != TxnType.cc_payment:
                continue
            if not (lo <= t.txn_date <= hi):
                continue
            if not (floor <= abs(t.amount) <= ceiling):
                continue
            if siblings and _fits_sibling_better(t.amount, bill, siblings):
                continue
            # prefer the closest amount to the full statement total
            if best is None or abs(abs(t.amount) - abs(bill.amount_due)) < abs(abs(best.amount) - abs(bill.amount_due)):
                best = t
        if best is not None:
            return best

        # Fallback: third-party bill-pay apps (CRED, Paytm, PhonePe UPI-to-card)
        # post the payment as an outgoing debit on the SOURCE account, not as
        # an incoming credit on the card itself — the issuing bank doesn't
        # always also send its own card-side "payment credited" confirmation
        # (hit in prod 2026-07-24: a CRED payment debited from a savings
        # account, correctly tagged cc_payment via a learned rule, never
        # matched because it never landed on `bill.account_id`). Cross-account
        # candidates get a much tighter amount check than the on-card band
        # above — an outgoing debit from an unrelated account is nowhere near
        # as inherently trustworthy as a credit landing directly on the card,
        # so "≥min_due" isn't enough; require ~amount_due (`_amounts_match`).
        for t in txns:
            if t.id in claimed or t.id in rejected_txn_ids:
                continue
            if t.txn_type != TxnType.cc_payment:
                continue
            if t.amount >= 0:
                continue
            if not (lo <= t.txn_date <= hi):
                continue
            if _amounts_match(t.amount, bill.amount_due, tol=float(tol)):
                return t
        return None

    # utility / subscription: a debit matching the biller key, near the due date.
    lo = bill.due_date - timedelta(days=7)
    hi = bill.due_date + timedelta(days=7)
    biller_key = bill.biller.lower()
    for t in txns:
        if t.id in claimed or t.id in rejected_txn_ids:
            continue
        if t.amount >= 0:                       # must be an outflow
            continue
        if not (lo <= t.txn_date <= hi):
            continue
        if not _amounts_match(t.amount, bill.amount_due, tol=float(tol)):
            continue
        norm = normalize_merchant(t.description_raw)
        key = norm[1].lower() if norm else (t.merchant_clean or "").lower()
        key = key.removeprefix("upi_").removeprefix("upi-")
        if key and (key in biller_key or biller_key in key):
            return t
    return None


async def reconcile_bills(db: AsyncSession, person_id: UUID) -> int:
    """
    Sweep: for each open bill, try to find a settling transaction and mark it paid.
    Idempotent — already-paid/dismissed bills are skipped. Returns count reconciled.

    The transaction lookback is anchored to the *oldest open bill's* due date
    (not "today"), so a backlog that hasn't been swept in months still finds its
    real payments instead of falling back to a nearer, wrong one once the true
    match has aged out of a fixed window.
    """
    res = await db.execute(
        select(Bill).where(
            Bill.person_id == person_id,
            Bill.status == "open",
            Bill.auto_reconcile.is_(True),
        )
    )
    open_bills = list(res.scalars())
    if not open_bills:
        return 0

    oldest_due = min(b.due_date for b in open_bills)
    default_since = date.today() - timedelta(days=_RECONCILE_LOOKBACK)
    since = min(oldest_due - timedelta(days=45), default_since)
    txns = await _recent_txns(db, person_id, since)

    # Pre-populate claimed with transactions already used by paid/dismissed bills
    # so a payment that settled bill A in a prior sweep can't settle bill B now.
    paid_res = await db.execute(
        select(Bill.paid_txn_id).where(
            Bill.person_id == person_id,
            Bill.paid_txn_id.isnot(None),
            Bill.status.in_(["paid", "dismissed"]),
        )
    )
    claimed: set[UUID] = {row[0] for row in paid_res}

    # Every cc_statement bill on the person's cards, any status — lets
    # _find_payment_for reject a transaction that's really a *different*
    # (possibly already-closed) bill's payment. See _fits_sibling_better.
    sibling_res = await db.execute(
        select(Bill.id, Bill.account_id, Bill.amount_due).where(
            Bill.person_id == person_id, Bill.kind == "cc_statement"
        )
    )
    siblings_by_account: dict[UUID, list[tuple[UUID, Decimal]]] = {}
    for sib_id, sib_account_id, sib_amount in sibling_res:
        if sib_account_id:
            siblings_by_account.setdefault(sib_account_id, []).append((sib_id, sib_amount))

    # Reject memory + adaptive tolerance per bill series (learned from paid history).
    from api.models.bill_occurrences import RejectedBillPayment

    rejected_res = await db.execute(
        select(RejectedBillPayment.bill_id, RejectedBillPayment.txn_id).where(
            RejectedBillPayment.person_id == person_id
        )
    )
    rejected_by_bill: dict[UUID, set[UUID]] = {}
    for bill_id, txn_id in rejected_res:
        rejected_by_bill.setdefault(bill_id, set()).add(txn_id)

    paid_history_res = await db.execute(
        select(Bill.kind, Bill.biller, Bill.amount_due).where(
            Bill.person_id == person_id, Bill.status == "paid"
        )
    )
    paid_history: dict[tuple[str, str], list[Decimal]] = {}
    for kind, biller, amount in paid_history_res:
        paid_history.setdefault((kind, biller), []).append(Decimal(str(amount)))

    reconciled = 0
    for bill in sorted(open_bills, key=lambda b: b.due_date):
        siblings = siblings_by_account.get(bill.account_id, []) if bill.account_id else None
        tol = series_tolerance(paid_history.get((bill.kind, bill.biller), []))
        payment = _find_payment_for(
            bill,
            txns,
            claimed,
            siblings,
            tol=tol,
            rejected_txn_ids=frozenset(rejected_by_bill.get(bill.id, ())),
        )
        if payment is not None:
            claimed.add(payment.id)
            paid_at = datetime.combine(payment.txn_date, datetime.min.time(), tzinfo=timezone.utc)
            await mark_paid(db, person_id, bill.id, txn_id=payment.id, paid_at=paid_at)
            reconciled += 1
            logger.info(
                "bills: reconciled %s bill '%s' (due %s) with txn %s",
                bill.kind, bill.biller, bill.due_date, payment.id,
            )
    if reconciled:
        await db.commit()
    return reconciled


async def settle_bill_by_account(
    db: AsyncSession,
    person_id: UUID,
    *,
    kind: str,
    account_ref: str,
    paid_at: date,
    bbps_ref: str | None = None,
) -> Bill | None:
    """
    Mark an open bill paid directly from a payment provider's own
    confirmation (e.g. Amazon Pay's Bharat Connect/BBPS "payment successful"
    email) — trusted as-is, no bank-transaction cross-check needed, since
    it's a first-party statement from the same processor that made the
    payment, not a downstream inference from a bank feed.

    Matched by the account reference embedded in `biller` ("Name ••ref"),
    not a fresh biller-name lookup — the display name can differ between a
    reminder and its confirmation (e.g. "BSES Rajdhani Power Limited" vs
    "BSES"), but the account/subscriber id is the one field confirmed
    identical across both.

    paid_txn_id stays None: there's no bank transaction to link here (the
    actual bank-side debit is a separate ingest event that may not have
    landed yet). The existing reconcile_bills() sweep still runs its
    merchant/amount match independently for bills paid via other channels —
    this is a faster, more certain path for the ones Amazon Pay itself just
    confirmed, not a replacement for it.
    """
    res = await db.execute(
        select(Bill).where(
            Bill.person_id == person_id,
            Bill.kind == kind,
            Bill.status == "open",
            Bill.biller.like(f"%••{account_ref}"),
        )
    )
    bill = res.scalars().first()
    if bill is None:
        return None
    paid_at_dt = datetime.combine(paid_at, datetime.min.time(), tzinfo=timezone.utc)
    settled = await mark_paid(
        db, person_id, bill.id, txn_id=None, paid_at=paid_at_dt,
        source_ref=f"amazonpay:{bbps_ref}" if bbps_ref else "amazonpay",
    )
    if settled is not None:
        await db.commit()
        logger.info(
            "bills: settled %s bill '%s' via account-ref match (account_ref=%s)",
            kind, bill.biller, account_ref,
        )
    return settled


# ── Digest: one LLM-composed nudge sentence per day ───────────────────────────────

ANOMALY_THRESHOLD = 0.25  # flag a bill >25% above its trailing average


async def _amount_anomalies(db: AsyncSession, person_id: UUID, open_bills: list[Bill]) -> list[tuple[Bill, Decimal]]:
    """Open bills whose amount_due is >ANOMALY_THRESHOLD above their trailing average. Returns (bill, pct_over)."""
    series = [
        s for s in await list_series(db, person_id, statuses=list(LIVE_STATUSES))
        if s.direction == "expense"
    ]
    typical_by_ref = {f"{s.kind}:{s.merchant_key}": Decimal(str(s.typical_amount)) for s in series}

    anomalies: list[tuple[Bill, Decimal]] = []
    for bill in open_bills:
        typical: Decimal | None = None
        if bill.kind == "subscription":
            # materialize_recurring_bills sets source_ref to "<kind>:<merchant_key>"
            typical = typical_by_ref.get(bill.source_ref or "")
        else:
            recent = await list_recent_paid(db, person_id, kind=bill.kind, biller=bill.biller, exclude_id=bill.id)
            if recent:
                typical = sum((Decimal(r.amount_due) for r in recent), Decimal(0)) / len(recent)
        if typical and typical > 0:
            pct_over = (Decimal(bill.amount_due) - typical) / typical
            if pct_over > Decimal(str(ANOMALY_THRESHOLD)):
                anomalies.append((bill, pct_over))
    return anomalies


async def bill_digest(db: AsyncSession, person_id: UUID) -> str | None:
    """
    Compose a one-line natural-language nudge from this person's open bills
    (due-this-week total + any amount anomalies vs. trailing average). The
    arithmetic is plain Python — the LLM only phrases the sentence. Returns
    None if there's nothing to say or no LLM key is configured.
    """
    today = date.today()
    open_bills = await list_open(db, person_id)
    if not open_bills:
        return None

    due_this_week = [b for b in open_bills if 0 <= days_until_due(b, today) <= 7]
    overdue = [b for b in open_bills if days_until_due(b, today) < 0]
    anomalies = await _amount_anomalies(db, person_id, open_bills)

    if not due_this_week and not overdue and not anomalies:
        return None

    due_total = sum((Decimal(b.amount_due) for b in due_this_week), Decimal(0))
    lines = [f"{len(due_this_week)} bill(s) due in the next 7 days, totaling {due_total}."]
    if overdue:
        lines.append(f"{len(overdue)} bill(s) are overdue.")
    for bill, pct_over in anomalies:
        lines.append(f"{bill.biller}'s bill of {bill.amount_due} is {pct_over * 100:.0f}% above its usual amount.")

    prompt = (
        "Rewrite these bill-reminder facts as ONE short, friendly sentence "
        "(max ~25 words) for a personal finance app. Use ₹ for amounts. "
        "Don't invent any numbers beyond what's given.\n\n" + "\n".join(lines)
    )
    try:
        text = await complete_text(prompt, max_tokens=80)
    except LLMSkipped:
        return None
    except Exception:
        logger.exception("bills: digest LLM call failed (non-fatal)")
        return None
    return text.strip()


# ── Daily job ─────────────────────────────────────────────────────────────────────

async def run_bills_job() -> None:
    """APScheduler entry point — materialize recurring bills + reconcile, all persons."""
    from api.core.database import AsyncSessionLocal
    from api.repos.persons import list_persons

    async with AsyncSessionLocal() as db:
        persons = await list_persons(db)
        targets = [(p.id, p.name) for p in persons]

    for person_id, person_name in targets:
        # Fresh session per person so one failed transaction can't poison the
        # shared session for every other profile.
        async with AsyncSessionLocal() as db:
            try:
                materialized = await materialize_recurring_bills(db, person_id)
                reconciled = await reconcile_bills(db, person_id)
                if materialized or reconciled:
                    logger.info(
                        "bills job: %s — materialized=%d reconciled=%d",
                        person_name, materialized, reconciled,
                    )
            except Exception:
                logger.exception("bills job: failed for person %s", person_id)
                await db.rollback()

            try:
                digest = await bill_digest(db, person_id)
                if digest:
                    await bill_digests.set_today(db, person_id, date.today(), digest)
                    await db.commit()
            except Exception:
                logger.exception("bills job: digest failed for person %s (non-fatal)", person_id)
                await db.rollback()
