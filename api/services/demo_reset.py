"""
Seeds and nightly-resets the public demo account (`persons.is_demo = true`)
shown on the marketing landing page (`web/app/page.tsx`) so anyone can log in
and see the app populated with realistic, entirely fake data without going
anywhere near real financial data.

Data is *generated*, not a literal recipe: a category → merchant-pool table
drives a `random.Random(_SEED)` seeded RNG that picks amounts/days/merchants
for 12 months of history (the 11 full calendar months before the current one,
plus the current partial month up to today), anchored to `date.today()` so
the demo always looks current — bill due-dates and recurring-series windows
are computed relative to today rather than frozen calendar dates that would
otherwise silently go stale between resets. The fixed integer seed (not
time-based) keeps a same-day reset byte-for-byte reproducible even though the
recipe covers far more variety than a hardcoded list would: ~16 holdings
across cash/cards/FDs/wallet plus all 8 investment types, ~400+ transactions
across every standard category (including a couple of pending/SMS-sourced and
needs_review rows), ~9 recurring series spanning active/confirmed/candidate
states, and ~9 bills spanning every derived display_status.

`reset_demo_account` deletes every dependent row for the demo person (same
FK-safe order as scripts/seed_dummy_user.py's `delete()`) and reseeds from
scratch — this is both the initial seed and the nightly reset, run via
`run_demo_reset_job` (registered in api/main.py) or manually via
scripts/seed_demo_user.py.

Sign convention (matches api/routes/v1/spend.py): outflow < 0, inflow > 0.
"""

from __future__ import annotations

import calendar
import logging
import random
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.bills import Bill
from api.models.holdings import Holding, HoldingFlow, HoldingValuation
from api.models.persons import Person
from api.models.recurring import RecurringSeries
from api.models.transactions import Transaction, TxnType
from api.repos.persons import _new_token
from api.repos.transactions import compute_source_row_hash
from api.schemas.transactions import resolve_txn_type

logger = logging.getLogger(__name__)

try:
    from argon2 import PasswordHasher

    _PH = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)
except ImportError:  # pragma: no cover
    _PH = None

# Keep in sync with web/lib/demo.ts (shown on the landing page).
DEMO_EMAIL = "demo@finos.app"
DEMO_PASSWORD = "FinosDemo#2026"
DEMO_NAME = "Demo Account"

D = Decimal
# Fixed, not time-based — keeps a same-day reset reproducible even though the
# recipe below draws heavily on randomness for amounts/days/merchants.
_SEED = 20260812

# ── monthly anchors: exactly one transaction/month each, if the (possibly
# partial) month has reached that day-of-month ────────────────────────────
# (day, category, subcategory, merchant, desc, account key, credit?, amount range)
_MONTHLY_ANCHORS: list[dict] = [
    {"day": 1, "category": "Salary", "subcategory": None, "merchant": "Acme Technologies",
     "desc": "ACH CR SALARY ACME TECHNOLOGIES", "account": "savings1", "credit": True, "amount": (118000, 123000)},
    {"day": 3, "category": "Rent", "subcategory": None, "merchant": "Landlord - Priya Nair",
     "desc": "NEFT DR RENT LANDLORD PRIYA NAIR", "account": "savings1", "credit": False, "amount": (24500, 25500)},
    {"day": 5, "category": "Investments", "subcategory": "Mutual Fund", "merchant": "Groww",
     "desc": "ACH-DR-Groww SIP MUTUAL FUND", "account": "savings1", "credit": False, "amount": (15000, 15000),
     "holding": "mf"},
    {"day": 5, "category": "Investments", "subcategory": "Stocks", "merchant": "Zerodha",
     "desc": "ACH-DR-ZERODHA SIP EQUITY", "account": "savings1", "credit": False, "amount": (10000, 10000),
     "holding": "equity"},
    {"day": 6, "category": "Utilities", "subcategory": "Mobile", "merchant": "Airtel Postpaid",
     "desc": "UPI AIRTEL POSTPAID BILLPAY", "account": "savings2", "credit": False, "amount": (450, 650)},
    {"day": 7, "category": "EMI", "subcategory": None, "merchant": "Bajaj Finserv",
     "desc": "NACH-DR-BAJAJ FINSERV EMI", "account": "savings1", "credit": False, "amount": (3200, 3400)},
    {"day": 12, "category": "Entertainment", "subcategory": "OTT", "merchant": "Netflix",
     "desc": "NETFLIX SUBSCRIPTION", "account": "card2", "credit": False, "amount": (649, 649)},
    {"day": 15, "category": "Entertainment", "subcategory": "Music", "merchant": "Spotify",
     "desc": "SPOTIFY PREMIUM SUBSCRIPTION", "account": "card2", "credit": False, "amount": (119, 119)},
    {"day": 16, "category": "Utilities", "subcategory": "Electricity", "merchant": "BESCOM",
     "desc": "BESCOM ELECTRICITY BILL", "account": "savings2", "credit": False, "amount": (1200, 2400)},
    {"day": 20, "category": "Utilities", "subcategory": "Wifi", "merchant": "ACT Fibernet",
     "desc": "ACT FIBERNET BROADBAND BILL", "account": "savings2", "credit": False, "amount": (1099, 1099)},
    {"day": 25, "category": "Credit Card Payment", "subcategory": None, "merchant": "HDFC Card Payment",
     "desc": "BPPY CC PAYMENT HDFC CARD", "account": "savings1", "credit": False, "amount": (14000, 20000)},
    {"day": 26, "category": "Credit Card Payment", "subcategory": None, "merchant": "Axis Card Payment",
     "desc": "BPPY CC PAYMENT AXIS CARD", "account": "savings1", "credit": False, "amount": (1500, 4000)},
]

# ── variable categories: N occurrences/month, random day/merchant/amount ──
_VARIABLE_CATEGORIES: list[dict] = [
    {"category": "Groceries", "subcategory": None, "account": "card1", "credit": False,
     "count": (5, 7), "amount": (300, 3500),
     "merchants": ["BigBasket", "DMart", "Blinkit", "Zepto", "Nature's Basket"]},
    {"category": "Food & Dining", "subcategory": None, "account": "card1", "credit": False,
     "count": (6, 9), "amount": (150, 1800),
     "merchants": ["Swiggy", "Zomato", "Dominos", "Third Wave Coffee", "Barbeque Nation", "Chai Point"]},
    {"category": "Fuel", "subcategory": None, "account": "card1", "credit": False,
     "count": (2, 2), "amount": (1500, 3000),
     "merchants": ["BPCL", "HP Petrol Pump", "Indian Oil"]},
    {"category": "Shopping", "subcategory": None, "account": "card1", "credit": False,
     "count": (3, 5), "amount": (400, 6000),
     "merchants": ["Amazon", "Myntra", "Flipkart", "Decathlon", "Ikea"]},
    {"category": "Transport", "subcategory": None, "account": "card1", "credit": False,
     "count": (2, 4), "amount": (100, 600),
     "merchants": ["Namma Metro Recharge", "Uber", "Ola", "Rapido"]},
]

# ── sparse categories: independent per-month probability of one occurrence ─
_SPARSE_CATEGORIES: list[dict] = [
    {"category": "Health", "subcategory": None, "account": "card1", "credit": False,
     "prob": 0.5, "amount": (150, 2500), "merchants": ["Apollo Pharmacy", "Practo Consultation", "MedPlus"]},
    {"category": "Insurance", "subcategory": None, "account": "savings1", "credit": False,
     "prob": 0.15, "amount": (8000, 15000), "merchants": ["LIC Premium", "HDFC Ergo Health"]},
    {"category": "Travel", "subcategory": None, "account": "card1", "credit": False,
     "prob": 0.2, "amount": (5000, 20000), "merchants": ["MakeMyTrip", "IRCTC", "Airbnb"]},
    {"category": "Banking Fees", "subcategory": None, "account": "savings2", "credit": False,
     "prob": 0.1, "amount": (100, 500), "merchants": ["Axis Bank"]},
    {"category": "Dividend Income", "subcategory": None, "account": "savings1", "credit": True,
     "prob": 0.35, "amount": (20, 180), "merchants": ["Zerodha Dividend", "Groww Dividend"]},
    {"category": "Other", "subcategory": None, "account": "savings1", "credit": False,
     "prob": 0.2, "amount": (500, 2000), "merchants": ["ATM Withdrawal"]},
]

# ── one-off cross-month events (month index into the 12-month window) ─────
_LENDING_OUT_IDX, _LENDING_RETURN_IDX, _TRANSFER_IDX = 2, 4, 6
_RENT_REVISION_IDX = 6  # rent bumps up from this month index onward
_SALARY_BONUS_IDX = 9   # one month gets an extra bonus credit

# recent-days SMS-sourced rows — bank SMS is confirmed proof, same as email.
_PENDING_SMS: list[tuple[int, str, str, tuple[int, int]]] = [
    (0, "Blinkit", "Groceries", (240, 640)),
    (1, "Swiggy", "Food & Dining", (180, 520)),
    (2, "Uber", "Transport", (120, 340)),
]


def _last_n_months(today: date, n: int = 12) -> list[tuple[int, int]]:
    """Ascending (year, month) tuples ending with the current calendar month."""
    months: list[tuple[int, int]] = []
    y, m = today.year, today.month
    for i in range(n - 1, -1, -1):
        mm, yy = m - i, y
        while mm <= 0:
            mm += 12
            yy -= 1
        months.append((yy, mm))
    return months


def _month_end(year: int, month: int, today: date) -> date:
    last_day = calendar.monthrange(year, month)[1]
    return min(date(year, month, last_day), today)


def _desc(merchant: str, credit: bool) -> str:
    tag = merchant.upper()
    return f"ACH CR {tag}" if credit else f"UPI {tag}"


def _valuation_walk(
    start: float, monthly_growth: float, volatility: float,
    months: list[tuple[int, int]], today: date, rng: random.Random,
) -> dict[str, str]:
    """Seeded random walk of month-end valuations, ending near `today`."""
    values: dict[str, str] = {}
    v = float(start)
    for year, month in months:
        v *= 1 + monthly_growth + rng.uniform(-volatility, volatility)
        as_of = _month_end(year, month, today)
        values[as_of.isoformat()] = str(round(v))
    return values


def _holdings_specs(today: date, months: list[tuple[int, int]], rng: random.Random) -> list[dict]:
    now_iso = today.isoformat()
    return [
        {"key": "savings1", "holding_type": "savings_account", "nickname": "Axis Savings",
         "institution": "Axis Bank", "is_asset": True,
         "metadata": {"last4": "4821", "account_number": "918010012344821", "ifsc_code": "UTIB0001234"},
         "valuations": {now_iso: "341500"}},
        {"key": "savings2", "holding_type": "savings_account", "nickname": "HDFC Savings",
         "institution": "HDFC Bank", "is_asset": True,
         "metadata": {"last4": "2087", "account_number": "50100029872087", "ifsc_code": "HDFC0000328"},
         "valuations": {now_iso: "94200"}},
        {"key": "card1", "holding_type": "credit_card", "nickname": "HDFC Millennia CC",
         "institution": "HDFC Bank", "is_asset": False,
         "metadata": {"last4": "7733", "credit_limit": 200000, "statement_day": 18, "due_days_after_statement": 18},
         "valuations": {now_iso: "18420"}},
        {"key": "card2", "holding_type": "credit_card", "nickname": "Axis Neo CC",
         "institution": "Axis Bank", "is_asset": False,
         "metadata": {"last4": "5184", "credit_limit": 100000, "statement_day": 12, "due_days_after_statement": 18},
         "valuations": {now_iso: "2210"}},
        {"key": "fd1", "holding_type": "fd", "nickname": "Axis Bank FD",
         "institution": "Axis Bank", "is_asset": True,
         "metadata": {"last4": "5567", "account_number": "FD0099885567", "principal_amount": 200000,
                      "interest_rate": 7.1, "start_date": "2025-01-15", "maturity_date": "2027-01-15",
                      "invested_value": 200000},
         "valuations": {now_iso: "215600"}},
        {"key": "fd2", "holding_type": "fd", "nickname": "HDFC Bank FD",
         "institution": "HDFC Bank", "is_asset": True,
         "metadata": {"last4": "2261", "account_number": "50300742122261", "principal_amount": 150000,
                      "interest_rate": 6.8, "start_date": "2025-06-01", "maturity_date": "2027-06-01",
                      "invested_value": 150000},
         "valuations": {now_iso: "158100"}},
        {"key": "wallet", "holding_type": "wallet", "nickname": "Amazon Pay Balance",
         "institution": "Amazon Pay", "is_asset": True, "metadata": {},
         "valuations": {now_iso: "1240"}},
        {"key": "other", "holding_type": "other", "nickname": "Misc Asset",
         "institution": None, "is_asset": True, "metadata": {},
         "valuations": {now_iso: "50000"}},
        {"key": "equity", "holding_type": "stock", "nickname": "Zerodha Equity",
         "institution": "Zerodha", "is_asset": True,
         "metadata": {"subtype": "Stocks", "broker": "Zerodha", "trading_symbol": "INFY",
                      "invested_value": 150000, "quantity": 200, "average_price": 750},
         "valuations": _valuation_walk(150000, 0.012, 0.035, months, today, rng)},
        {"key": "mf", "holding_type": "mutual_fund", "nickname": "Groww MF",
         "institution": "Groww", "is_asset": True,
         "metadata": {"subtype": "Mutual Fund", "broker": "Groww", "trading_symbol": "Parag Parikh Flexi Cap",
                      "invested_value": 240000, "quantity": 3754.32, "average_price": 63.93},
         "valuations": _valuation_walk(225000, 0.013, 0.02, months, today, rng)},
        {"key": "etf", "holding_type": "etf", "nickname": "Nippon Nifty 50 ETF",
         "institution": "Nippon India", "is_asset": True,
         "metadata": {"subtype": "ETF", "broker": "Zerodha", "trading_symbol": "NIFTYBEES",
                      "invested_value": 80000, "quantity": 350, "average_price": 228.57},
         "valuations": _valuation_walk(80000, 0.011, 0.025, months, today, rng)},
        {"key": "us_stock", "holding_type": "us_stock", "nickname": "Vested US Stocks",
         "institution": "Vested", "is_asset": True, "currency": "INR",
         "metadata": {"subtype": "US Stocks", "broker": "Vested", "trading_symbol": "AAPL",
                      "invested_value": 100000, "quantity": 6.2, "average_price": 16129},
         "valuations": _valuation_walk(100000, 0.014, 0.03, months, today, rng)},
        {"key": "nps", "holding_type": "nps", "nickname": "NPS Tier 1",
         "institution": "HDFC Pension", "is_asset": True,
         "metadata": {"subtype": "NPS", "account_number": "110034567890", "invested_value": 120000},
         "valuations": _valuation_walk(120000, 0.008, 0.008, months, today, rng)},
        {"key": "epf", "holding_type": "epf", "nickname": "EPF",
         "institution": "EPFO", "is_asset": True,
         "metadata": {"subtype": "EPF", "invested_value": 300000},
         "valuations": _valuation_walk(300000, 0.006, 0.002, months, today, rng)},
        {"key": "gold", "holding_type": "gold", "nickname": "Digital Gold",
         "institution": None, "is_asset": True,
         "metadata": {"subtype": "Gold", "quantity_grams": 25, "purity": "24K", "form": "Digital",
                      "invested_value": 150000},
         "valuations": _valuation_walk(150000, 0.009, 0.015, months, today, rng)},
        {"key": "ppf", "holding_type": "ppf", "nickname": "SBI PPF",
         "institution": "State Bank of India", "is_asset": True,
         "metadata": {"subtype": "PPF", "account_number": "1234567890123", "opening_date": "2018-04-05",
                      "invested_value": 200000},
         "valuations": _valuation_walk(200000, 0.006, 0.001, months, today, rng)},
    ]


def _recurring_specs(today: date) -> list[dict]:
    def back(days: int) -> date:
        return today - timedelta(days=days)

    def fwd(days: int) -> date:
        return today + timedelta(days=days)

    now = datetime.now(timezone.utc)
    return [
        {"merchant_key": "rent_landlord", "merchant_label": "Landlord - Priya Nair", "kind": "UPI",
         "cadence": "monthly", "confidence": "medium", "status": "active", "typical_amount": "25200",
         "amount_varies": True, "occurrences": 12, "months_seen": 12, "median_gap_days": 30,
         "first_seen": back(365), "last_seen": back(3), "next_expected": fwd(27),
         "suggested_category": "Rent", "llm_verdict": "recurring", "llm_reason": "LLM: recurring",
         "last_detected_at": now},
        {"merchant_key": "netflix", "merchant_label": "Netflix", "kind": "CARD", "cadence": "monthly",
         "confidence": "high", "status": "confirmed", "typical_amount": "649", "amount_varies": False,
         "occurrences": 12, "months_seen": 12, "median_gap_days": 30, "first_seen": back(365),
         "last_seen": back(12), "next_expected": fwd(18), "suggested_category": None,
         "llm_verdict": None, "llm_reason": None, "last_detected_at": now},
        {"merchant_key": "spotify", "merchant_label": "Spotify", "kind": "CARD", "cadence": "monthly",
         "confidence": "high", "status": "confirmed", "typical_amount": "119", "amount_varies": False,
         "occurrences": 12, "months_seen": 12, "median_gap_days": 30, "first_seen": back(365),
         "last_seen": back(15), "next_expected": fwd(15), "suggested_category": None,
         "llm_verdict": None, "llm_reason": None, "last_detected_at": now},
        {"merchant_key": "groww_sip", "merchant_label": "Groww SIP", "kind": "MANDATE", "cadence": "monthly",
         "confidence": "high", "status": "confirmed", "typical_amount": "15000", "amount_varies": False,
         "occurrences": 12, "months_seen": 12, "median_gap_days": 30, "first_seen": back(365),
         "last_seen": back(5), "next_expected": fwd(25), "suggested_category": "Investments",
         "llm_verdict": None, "llm_reason": None, "last_detected_at": now},
        {"merchant_key": "zerodha_sip", "merchant_label": "Zerodha SIP", "kind": "MANDATE", "cadence": "monthly",
         "confidence": "high", "status": "confirmed", "typical_amount": "10000", "amount_varies": False,
         "occurrences": 12, "months_seen": 12, "median_gap_days": 30, "first_seen": back(365),
         "last_seen": back(5), "next_expected": fwd(25), "suggested_category": "Investments",
         "llm_verdict": None, "llm_reason": None, "last_detected_at": now},
        {"merchant_key": "emi_bajaj", "merchant_label": "Bajaj Finserv", "kind": "MANDATE",
         "cadence": "monthly", "confidence": "medium", "status": "active", "typical_amount": "3300",
         "amount_varies": False, "occurrences": 12, "months_seen": 12, "median_gap_days": 30,
         "first_seen": back(365), "last_seen": back(7), "next_expected": fwd(23),
         "suggested_category": "EMI", "llm_verdict": None, "llm_reason": None, "last_detected_at": now},
        {"merchant_key": "swiggy_upi", "merchant_label": "Swiggy", "kind": "UPI", "cadence": "irregular",
         "confidence": "uncertain", "status": "candidate", "typical_amount": "420", "amount_varies": True,
         "occurrences": 9, "months_seen": 6, "median_gap_days": 14, "first_seen": back(180),
         "last_seen": back(6), "next_expected": fwd(6), "suggested_category": None,
         "llm_verdict": None, "llm_reason": None, "last_detected_at": now},
        {"merchant_key": "bpcl_fuel", "merchant_label": "BPCL Petrol Pump", "kind": "UPI", "cadence": "monthly",
         "confidence": "uncertain", "status": "candidate", "typical_amount": "1850", "amount_varies": False,
         "occurrences": 6, "months_seen": 6, "median_gap_days": 30, "first_seen": back(180),
         "last_seen": back(20), "next_expected": fwd(10), "suggested_category": None,
         "llm_verdict": None, "llm_reason": None, "last_detected_at": now},
        {"merchant_key": "friend_split_upi", "merchant_label": "Anjali Mehta", "kind": "UPI",
         "cadence": "irregular", "confidence": "uncertain", "status": "candidate", "typical_amount": "250",
         "amount_varies": True, "occurrences": 5, "months_seen": 4, "median_gap_days": 18,
         "first_seen": back(150), "last_seen": back(9), "next_expected": fwd(9),
         "suggested_category": None, "llm_verdict": None, "llm_reason": None, "last_detected_at": now},
        {"merchant_key": "salary", "merchant_label": "Salary", "direction": "income", "kind": "OTHER",
         "cadence": "monthly", "confidence": "high", "status": "confirmed", "typical_amount": "120000",
         "amount_varies": False, "occurrences": 12, "months_seen": 12, "median_gap_days": 30,
         "first_seen": back(365), "last_seen": back(2), "next_expected": fwd(28),
         "suggested_category": "Salary", "llm_verdict": None, "llm_reason": None,
         "last_detected_at": now},
    ]


def _bill_specs(today: date, h: dict[str, uuid.UUID]) -> list[dict]:
    def back(days: int) -> date:
        return today - timedelta(days=days)

    def fwd(days: int) -> date:
        return today + timedelta(days=days)

    def paid(days_ago: int) -> datetime:
        return datetime.now(timezone.utc) - timedelta(days=days_ago)

    return [
        {"kind": "cc_statement", "category": "credit_card", "biller": "HDFC Bank ••7733",
         "account_id": h["card1"], "amount_due": "15680", "min_due": "790", "due_date": back(35),
         "status": "paid", "source": "manual", "paid_at": paid(33)},
        {"kind": "cc_statement", "category": "credit_card", "biller": "Axis Bank ••5184",
         "account_id": h["card2"], "amount_due": "2210", "min_due": "150", "due_date": back(4),
         "status": "open", "source": "manual"},
        {"kind": "utility", "category": "electricity", "biller": "BESCOM", "account_id": None,
         "amount_due": "1850", "min_due": None, "due_date": back(20), "status": "paid",
         "source": "manual", "paid_at": paid(18)},
        {"kind": "utility", "category": "electricity", "biller": "BESCOM", "account_id": None,
         "amount_due": "1990", "min_due": None, "due_date": fwd(3), "status": "open", "source": "manual"},
        {"kind": "utility", "category": "wifi", "biller": "ACT Fibernet", "account_id": None,
         "amount_due": "1099", "min_due": None, "due_date": back(1), "status": "dismissed", "source": "manual"},
        {"kind": "utility", "category": "mobile", "biller": "Airtel Postpaid", "account_id": None,
         "amount_due": "549", "min_due": None, "due_date": back(25), "status": "paid",
         "source": "manual", "paid_at": paid(24)},
        {"kind": "subscription", "category": "subscription", "biller": "Netflix", "account_id": None,
         "amount_due": "649", "min_due": None, "due_date": fwd(2), "status": "open", "source": "recurring"},
        {"kind": "subscription", "category": "subscription", "biller": "Landlord - Priya Nair",
         "account_id": None, "amount_due": "25200", "min_due": None, "due_date": fwd(1),
         "status": "dismissed", "source": "recurring"},
        {"kind": "cc_statement", "category": "credit_card", "biller": "HDFC Bank ••7733",
         "account_id": h["card1"], "amount_due": "4200", "min_due": "210", "due_date": fwd(16),
         "status": "open", "source": "manual"},
    ]


# FK-safe delete order (children before parents) — mirrors
# scripts/seed_dummy_user.py's delete(), plus recurring_series.
_DELETE_SQL = [
    "DELETE FROM transaction_splits WHERE transaction_id IN (SELECT id FROM transactions WHERE person_id = :pid)",
    "UPDATE bills SET paid_txn_id = NULL WHERE person_id = :pid",
    "DELETE FROM holding_flows WHERE holding_id IN (SELECT id FROM holdings WHERE person_id = :pid)",
    "DELETE FROM holding_valuations WHERE holding_id IN (SELECT id FROM holdings WHERE person_id = :pid)",
    "DELETE FROM bills WHERE person_id = :pid",
    "DELETE FROM recurring_series WHERE person_id = :pid",
    "DELETE FROM transactions WHERE person_id = :pid",
    "DELETE FROM holdings WHERE person_id = :pid",
]


async def _get_or_create_demo_person(session: AsyncSession) -> uuid.UUID:
    if _PH is None:
        raise RuntimeError("argon2-cffi not installed — cannot seed the demo account")

    row = (
        await session.execute(text("SELECT id FROM persons WHERE email = :e"), {"e": DEMO_EMAIL})
    ).fetchone()
    if row:
        return row.id

    person_id = uuid.uuid4()
    session.add(
        Person(
            id=person_id, name=DEMO_NAME, email=DEMO_EMAIL,
            password_hash=_PH.hash(DEMO_PASSWORD), role="user", is_active=True,
            is_demo=True, sms_ingest_token=_new_token(),
        )
    )
    await session.flush()
    return person_id


async def _wipe_demo_data(session: AsyncSession, person_id: uuid.UUID) -> None:
    pid = str(person_id)
    for sql in _DELETE_SQL:
        await session.execute(text(sql), {"pid": pid})


async def _upsert_holding(session: AsyncSession, person_id: uuid.UUID, spec: dict) -> uuid.UUID:
    h = Holding(
        id=uuid.uuid4(), person_id=person_id, holding_type=spec["holding_type"],
        nickname=spec["nickname"], institution=spec["institution"],
        currency=spec.get("currency", "INR"), is_asset=spec["is_asset"],
        is_active=True, metadata_=spec.get("metadata") or {},
    )
    session.add(h)
    await session.flush()
    for as_of, val in spec["valuations"].items():
        session.add(
            HoldingValuation(
                id=uuid.uuid4(), holding_id=h.id,
                as_of_date=date.fromisoformat(as_of), value=D(val), source="manual",
            )
        )
    return h.id


async def _insert_txn(
    session: AsyncSession, person_id: uuid.UUID, account_id: uuid.UUID, *,
    txn_date: date, amount: Decimal, description_raw: str, merchant_clean: str,
    category: str | None, subcategory: str | None, used_hashes: set[str], rng: random.Random,
    source: str = "statement", confidence: str = "confirmed",
    is_pending: bool = False, needs_review: bool = False,
) -> uuid.UUID:
    txn_type = resolve_txn_type(category, TxnType.standard)
    row_hash = compute_source_row_hash(account_id, txn_date, amount, description_raw)
    while row_hash in used_hashes:
        amount += D(rng.choice([1, -1]))
        row_hash = compute_source_row_hash(account_id, txn_date, amount, description_raw)
    used_hashes.add(row_hash)

    res = await session.execute(
        pg_insert(Transaction.__table__)
        .values(
            id=uuid.uuid4(), account_id=account_id, person_id=person_id,
            txn_date=txn_date, amount=amount, txn_type=txn_type,
            description_raw=description_raw, merchant_clean=merchant_clean,
            category=category, subcategory=subcategory,
            source_row_hash=row_hash, is_pending=is_pending, source=source,
            confidence=confidence, observation_count=1, needs_review=needs_review,
        )
        .returning(Transaction.id)
    )
    return res.fetchone().id


async def _seed_month_transactions(
    session: AsyncSession, person_id: uuid.UUID, h: dict[str, uuid.UUID],
    year: int, month: int, month_end: date, idx: int,
    rng: random.Random, used_hashes: set[str],
) -> None:
    for spec in _MONTHLY_ANCHORS:
        if spec["day"] > month_end.day:
            continue
        txn_date = date(year, month, spec["day"])
        lo, hi = spec["amount"]
        amt = rng.randint(lo, hi)
        if spec["category"] == "Rent" and idx >= _RENT_REVISION_IDX:
            amt += 1200
        if spec["category"] == "Salary" and idx == _SALARY_BONUS_IDX:
            amt += 40000
        amount = D(amt if spec["credit"] else -amt)
        txn_id = await _insert_txn(
            session, person_id, h[spec["account"]], txn_date=txn_date, amount=amount,
            description_raw=spec["desc"], merchant_clean=spec["merchant"],
            category=spec["category"], subcategory=spec["subcategory"],
            used_hashes=used_hashes, rng=rng,
        )
        if "holding" in spec:
            session.add(
                HoldingFlow(
                    id=uuid.uuid4(), holding_id=h[spec["holding"]],
                    flow_date=txn_date, amount=abs(amount),
                    flow_type="contribution", linked_transaction_id=txn_id,
                )
            )

    for spec in _VARIABLE_CATEGORIES:
        lo_n, hi_n = spec["count"]
        for _ in range(rng.randint(lo_n, hi_n)):
            day = rng.randint(1, month_end.day)
            merchant = rng.choice(spec["merchants"])
            lo, hi = spec["amount"]
            amt = rng.randint(lo, hi)
            await _insert_txn(
                session, person_id, h[spec["account"]], txn_date=date(year, month, day),
                amount=D(amt if spec["credit"] else -amt), description_raw=_desc(merchant, spec["credit"]),
                merchant_clean=merchant, category=spec["category"], subcategory=spec["subcategory"],
                used_hashes=used_hashes, rng=rng,
            )

    for spec in _SPARSE_CATEGORIES:
        if rng.random() >= spec["prob"]:
            continue
        day = rng.randint(1, month_end.day)
        merchant = rng.choice(spec["merchants"])
        lo, hi = spec["amount"]
        amt = rng.randint(lo, hi)
        await _insert_txn(
            session, person_id, h[spec["account"]], txn_date=date(year, month, day),
            amount=D(amt if spec["credit"] else -amt), description_raw=_desc(merchant, spec["credit"]),
            merchant_clean=merchant, category=spec["category"], subcategory=spec["subcategory"],
            used_hashes=used_hashes, rng=rng,
        )

    if idx == _LENDING_OUT_IDX:
        day = min(14, month_end.day)
        await _insert_txn(
            session, person_id, h["savings1"], txn_date=date(year, month, day), amount=D(-6000),
            description_raw="UPI RAHUL VERMA LOAN", merchant_clean="Rahul Verma",
            category="Lending", subcategory=None, needs_review=True,
            used_hashes=used_hashes, rng=rng,
        )
    if idx == _LENDING_RETURN_IDX:
        day = min(9, month_end.day)
        await _insert_txn(
            session, person_id, h["savings1"], txn_date=date(year, month, day), amount=D(6000),
            description_raw="UPI RAHUL VERMA RETURN", merchant_clean="Rahul Verma",
            category="Lending", subcategory=None, needs_review=True,
            used_hashes=used_hashes, rng=rng,
        )
    if idx == _TRANSFER_IDX:
        day = min(19, month_end.day)
        await _insert_txn(
            session, person_id, h["savings1"], txn_date=date(year, month, day), amount=D(-20000),
            description_raw="NEFT OWN ACCOUNT TRANSFER HDFC SAVINGS", merchant_clean="Own Account Transfer",
            category="Transfer", subcategory=None,
            used_hashes=used_hashes, rng=rng,
        )


async def _seed_pending_sms(
    session: AsyncSession, person_id: uuid.UUID, h: dict[str, uuid.UUID],
    today: date, rng: random.Random, used_hashes: set[str],
) -> None:
    for days_ago, merchant, category, (lo, hi) in _PENDING_SMS:
        amt = rng.randint(lo, hi)
        txn_date = today - timedelta(days=days_ago)
        desc = f"UPI/P2M/{merchant.upper()} debited INR {amt}.00 from a/c."
        await _insert_txn(
            session, person_id, h["card1"], txn_date=txn_date, amount=D(-amt),
            description_raw=desc, merchant_clean=merchant, category=category, subcategory=None,
            source="sms", confidence="confirmed", is_pending=False,
            used_hashes=used_hashes, rng=rng,
        )


async def _seed_bills(session: AsyncSession, person_id: uuid.UUID, h: dict[str, uuid.UUID], today: date) -> None:
    for spec in _bill_specs(today, h):
        session.add(
            Bill(
                id=uuid.uuid4(), person_id=person_id, kind=spec["kind"], category=spec["category"],
                biller=spec["biller"], account_id=spec["account_id"], amount_due=D(spec["amount_due"]),
                min_due=D(spec["min_due"]) if spec.get("min_due") else None, due_date=spec["due_date"],
                statement_period=spec.get("statement_period"), status=spec["status"], source=spec["source"],
                paid_at=spec.get("paid_at"),
            )
        )


async def _seed_recurring(session: AsyncSession, person_id: uuid.UUID, today: date) -> None:
    for spec in _recurring_specs(today):
        session.add(
            RecurringSeries(
                id=uuid.uuid4(), person_id=person_id,
                merchant_key=spec["merchant_key"], merchant_label=spec["merchant_label"],
                direction=spec.get("direction", "expense"),
                kind=spec["kind"], cadence=spec["cadence"], confidence=spec["confidence"],
                status=spec["status"], typical_amount=D(spec["typical_amount"]),
                amount_varies=spec["amount_varies"], occurrences=spec["occurrences"],
                months_seen=spec["months_seen"], median_gap_days=spec["median_gap_days"],
                first_seen=spec["first_seen"], last_seen=spec["last_seen"],
                next_expected=spec["next_expected"], suggested_category=spec["suggested_category"],
                llm_verdict=spec["llm_verdict"], llm_reason=spec["llm_reason"],
                last_detected_at=spec["last_detected_at"],
            )
        )


async def reset_demo_account(session: AsyncSession) -> uuid.UUID:
    """Wipe and reseed the demo person's data. Also creates the person on first run."""
    person_id = await _get_or_create_demo_person(session)
    await _wipe_demo_data(session, person_id)

    today = date.today()
    rng = random.Random(_SEED)
    months = _last_n_months(today, 12)

    h: dict[str, uuid.UUID] = {}
    for spec in _holdings_specs(today, months, rng):
        h[spec["key"]] = await _upsert_holding(session, person_id, spec)

    used_hashes: set[str] = set()
    for idx, (year, month) in enumerate(months):
        month_end = _month_end(year, month, today)
        await _seed_month_transactions(session, person_id, h, year, month, month_end, idx, rng, used_hashes)

    await _seed_pending_sms(session, person_id, h, today, rng, used_hashes)
    await _seed_bills(session, person_id, h, today)
    await _seed_recurring(session, person_id, today)

    await session.commit()
    return person_id


async def run_demo_reset_job() -> None:
    """APScheduler entry point — nightly wipe + reseed of the demo account."""
    from api.core.database import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        try:
            person_id = await reset_demo_account(db)
            logger.info("demo_reset: reseeded demo person %s", person_id)
        except Exception:
            logger.exception("demo_reset: failed (non-fatal)")
