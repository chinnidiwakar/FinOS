#!/usr/bin/env python3
"""
Seed a self-contained DUMMY user with rich, fake financial data so the whole
app (dashboard / spend / bills / connections) populates for demos & QA.

Creates, all scoped to one person:
  • a login-able person (argon2 password, role=user, SMS ingest token)
  • holdings: 1 savings + 1 credit card + 2 investment accounts (MF, stocks)
  • holding_valuations: a 4-month value trend for the investment accounts
  • holding_flows: SIP contributions linked to the investment txns
  • transactions: ~3 months of salary, rent, groceries, dining, shopping,
    fuel, utilities, OTT, SIPs and a credit-card payment (correct signs +
    txn_type so spend/income analytics line up)
  • bills: one upcoming CC statement + one utility

Idempotent — keyed off the person's email. Re-running updates valuations and
re-inserts only missing transactions (source_row_hash conflict = skip).

Sign convention (matches api/routes/v1/spend.py): outflow < 0, inflow > 0.

Usage:
    mise exec -- python scripts/seed_dummy_user.py            # create / refresh
    mise exec -- python scripts/seed_dummy_user.py --email demo@finos.test
    mise exec -- python scripts/seed_dummy_user.py --delete   # full cascade remove

Requires DATABASE_URL (mise loads it from .env locally).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from api.models.bills import Bill
from api.models.holdings import Holding, HoldingFlow, HoldingValuation
from api.models.persons import Person
from api.models.transactions import Transaction, TxnType
from api.repos.persons import _new_token
from api.repos.transactions import compute_source_row_hash
from api.schemas.transactions import resolve_txn_type

try:
    from argon2 import PasswordHasher

    _PH = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)
except ImportError:  # pragma: no cover
    _PH = None

DEFAULT_EMAIL = "dummy@finos.test"
DEFAULT_PASSWORD = "dummy1234"
DEFAULT_NAME = "Dummy User"

D = Decimal


# ── transaction recipe ────────────────────────────────────────────────────────
# (day, amount, description_raw, merchant_clean, category, subcategory, on_card)
# amount: negative = outflow, positive = inflow. on_card → posts to the CC,
# everything else to the savings account.
_MONTHLY: list[tuple[int, str, str, str, str, str | None, bool]] = [
    (1,  "120000", "ACH CR SALARY ACME TECHNOLOGIES",        "Acme Technologies", "Salary",             None,           False),
    (2,  "-25000", "NEFT DR RENT LANDLORD",                  "Landlord",          "Rent",               None,           False),
    (3,  "-15000", "ACH-DR-Groww SIP MUTUAL FUND",           "Groww",             "Investments",        "Mutual Fund",  False),
    (3,  "-10000", "ACH-DR-ZERODHA SIP EQUITY",              "Zerodha",           "Investments",        "Stocks",       False),
    (5,  "-3200",  "UPI BIGBASKET GROCERIES",                "BigBasket",         "Groceries",          None,           True),
    (8,  "-1450",  "UPI SWIGGY ORDER",                       "Swiggy",            "Food & Dining",      None,           True),
    (10, "-2100",  "UPI BPCL FUEL",                          "BPCL",              "Fuel",               None,           True),
    (12, "-649",   "NETFLIX SUBSCRIPTION",                   "Netflix",           "Entertainment",      "OTT",          True),
    (14, "-4500",  "AMAZON ORDER ELECTRONICS",               "Amazon",            "Shopping",           None,           True),
    (16, "-1499",  "BESCOM ELECTRICITY BILL",                "BESCOM",            "Utilities",          "Electricity",  False),
    (18, "-2750",  "UPI DMART GROCERIES",                    "DMart",             "Groceries",          None,           True),
    (20, "-980",   "UPI DOMINOS PIZZA",                      "Dominos",           "Food & Dining",      None,           True),
    (22, "-350",   "DMRC METRO RECHARGE",                    "DMRC",              "Transport",          None,           True),
    (25, "-18000", "BPPY CC PAYMENT HDFC CARD",              "HDFC Card",         "Credit Card Payment", None,          False),
]

# investment account valuation trend (as_of_date → value). Grows ~ contributions + gains.
_MF_VALUES = {"2026-03-31": "210000", "2026-04-30": "228000", "2026-05-31": "251000", "2026-06-18": "268500"}
_EQ_VALUES = {"2026-03-31": "145000", "2026-04-30": "152000", "2026-05-31": "168000", "2026-06-18": "176200"}
_MONTHS = [(2026, 4), (2026, 5), (2026, 6)]
_NOW = "2026-06-18"  # as-of date for single-point holding balances

# One spec per supported holding type — covers the full taxonomy in
# api/repos/holdings.py (ACCOUNT_TYPES ∪ INVESTMENT_TYPES). `key` lets the
# transaction/flow seeding below reference the savings account, the card, and
# the two SIP investment accounts. `is_asset` is False only for the credit card.
# Investment types carry invested_value/units/avg price in metadata (the
# Investments page reads cost basis from there, not from flows); current value
# always comes from the latest valuation. US stocks are stored INR-denominated
# since there is no FX layer — mixing currencies would corrupt net-worth sums.
_HOLDINGS: list[dict] = [
    # ── Accounts (statements / balances / transactions) ──
    {"key": "savings", "holding_type": "savings_account", "nickname": "Axis Savings",
     "institution": "Axis Bank", "is_asset": True,
     "metadata": {"last4": "4821", "account_number": "918010012344821", "ifsc_code": "UTIB0001234"},
     "valuations": {_NOW: "385000"}},
    {"key": "current", "holding_type": "current_account", "nickname": "Axis Current",
     "institution": "Axis Bank", "is_asset": True,
     "metadata": {"last4": "9012", "account_number": "918020045679012", "ifsc_code": "UTIB0001234"},
     "valuations": {_NOW: "120000"}},
    {"key": "card", "holding_type": "credit_card", "nickname": "HDFC Millennia CC",
     "institution": "HDFC Bank", "is_asset": False,
     "metadata": {"last4": "7733", "credit_limit": 200000, "statement_day": 18, "due_days_after_statement": 18},
     "valuations": {_NOW: "21340"}},
    {"key": "fd", "holding_type": "fd", "nickname": "Axis Bank FD",
     "institution": "Axis Bank", "is_asset": True,
     "metadata": {"last4": "5567", "account_number": "FD0099885567", "principal_amount": 200000,
                  "interest_rate": 7.1, "start_date": "2025-01-15", "maturity_date": "2027-01-15",
                  "invested_value": 200000},
     "valuations": {_NOW: "215000"}},
    {"key": "other", "holding_type": "other", "nickname": "Misc Asset",
     "institution": None, "is_asset": True, "metadata": {},
     "valuations": {_NOW: "50000"}},

    # ── Investments (no statements; cost basis in metadata) ──
    {"key": "equity", "holding_type": "stock", "nickname": "Zerodha Equity",
     "institution": "Zerodha", "is_asset": True,
     "metadata": {"subtype": "Stocks", "broker": "Zerodha", "trading_symbol": "INFY",
                  "invested_value": 150000, "quantity": 200, "average_price": 750},
     "valuations": _EQ_VALUES},
    {"key": "mf", "holding_type": "mutual_fund", "nickname": "Groww MF",
     "institution": "Groww", "is_asset": True,
     "metadata": {"subtype": "Mutual Fund", "broker": "Groww", "trading_symbol": "Parag Parikh Flexi Cap",
                  "invested_value": 240000, "quantity": 3754.32, "average_price": 63.93},
     "valuations": _MF_VALUES},
    {"key": "etf", "holding_type": "etf", "nickname": "Nippon Nifty 50 ETF",
     "institution": "Nippon India", "is_asset": True,
     "metadata": {"subtype": "ETF", "broker": "Zerodha", "trading_symbol": "NIFTYBEES",
                  "invested_value": 80000, "quantity": 350, "average_price": 228.57},
     "valuations": {"2026-03-31": "84000", _NOW: "92500"}},
    {"key": "us_stock", "holding_type": "us_stock", "nickname": "Vested US Stocks",
     "institution": "Vested", "is_asset": True, "currency": "INR",
     "metadata": {"subtype": "US Stocks", "broker": "Vested", "trading_symbol": "AAPL",
                  "invested_value": 100000, "quantity": 6.2, "average_price": 16129},
     "valuations": {"2026-03-31": "104000", _NOW: "118000"}},
    {"key": "nps", "holding_type": "nps", "nickname": "NPS Tier 1",
     "institution": "HDFC Pension", "is_asset": True,
     "metadata": {"subtype": "NPS", "account_number": "110034567890", "invested_value": 120000},
     "valuations": {"2026-03-31": "129000", _NOW: "138000"}},
    {"key": "epf", "holding_type": "epf", "nickname": "EPF",
     "institution": "EPFO", "is_asset": True,
     "metadata": {"subtype": "EPF", "invested_value": 300000},
     "valuations": {"2026-03-31": "305000", _NOW: "320000"}},
    {"key": "gold", "holding_type": "gold", "nickname": "Digital Gold",
     "institution": None, "is_asset": True,
     "metadata": {"subtype": "Gold", "quantity_grams": 25, "purity": "24K", "form": "Digital",
                  "invested_value": 150000},
     "valuations": {"2026-03-31": "162000", _NOW: "175000"}},
    {"key": "ppf", "holding_type": "ppf", "nickname": "SBI PPF",
     "institution": "State Bank of India", "is_asset": True,
     "metadata": {"subtype": "PPF", "account_number": "1234567890123", "opening_date": "2018-04-05",
                  "invested_value": 200000},
     "valuations": {"2026-03-31": "238000", _NOW: "245000"}},
]


async def _upsert_holding(
    session: AsyncSession, person_id: uuid.UUID, *, holding_type: str,
    nickname: str, institution: str | None, is_asset: bool,
    metadata: dict | None = None, currency: str = "INR",
) -> uuid.UUID:
    row = (
        await session.execute(
            text(
                "SELECT id FROM holdings WHERE person_id = :pid AND nickname = :nick"
            ),
            {"pid": str(person_id), "nick": nickname},
        )
    ).fetchone()
    if row:
        # Refresh metadata so re-runs repair holdings seeded before this field existed.
        if metadata:
            await session.execute(
                text("UPDATE holdings SET metadata = CAST(:m AS jsonb) WHERE id = :id"),
                {"m": json.dumps(metadata), "id": str(row.id)},
            )
        return row.id
    h = Holding(
        id=uuid.uuid4(), person_id=person_id, holding_type=holding_type,
        nickname=nickname, institution=institution, currency=currency,
        is_asset=is_asset, is_active=True, metadata_=metadata or {},
    )
    session.add(h)
    await session.flush()
    return h.id


async def _upsert_valuations(session: AsyncSession, holding_id: uuid.UUID, values: dict[str, str]) -> None:
    for as_of, val in values.items():
        await session.execute(
            pg_insert(HoldingValuation.__table__)
            .values(
                id=uuid.uuid4(), holding_id=holding_id,
                as_of_date=date.fromisoformat(as_of), value=D(val), source="manual",
            )
            .on_conflict_do_update(
                constraint="holding_valuations_holding_id_as_of_date_key",
                set_={"value": D(val)},
            )
        )


async def _insert_txn(
    session: AsyncSession, person_id: uuid.UUID, account_id: uuid.UUID, *,
    txn_date: date, amount: Decimal, description_raw: str, merchant_clean: str,
    category: str, subcategory: str | None,
) -> uuid.UUID | None:
    txn_type = resolve_txn_type(category, TxnType.standard)
    row_hash = compute_source_row_hash(account_id, txn_date, amount, description_raw)
    res = await session.execute(
        pg_insert(Transaction.__table__)
        .values(
            id=uuid.uuid4(), account_id=account_id, person_id=person_id,
            txn_date=txn_date, amount=amount, txn_type=txn_type,
            description_raw=description_raw, merchant_clean=merchant_clean,
            category=category, subcategory=subcategory,
            source_row_hash=row_hash, is_pending=False, source="statement",
            confidence="confirmed", observation_count=1, needs_review=False,
        )
        .on_conflict_do_nothing(index_elements=["source_row_hash"])
        .returning(Transaction.id)
    )
    r = res.fetchone()
    return r.id if r else None


async def seed(session: AsyncSession, email: str, password: str, name: str) -> None:
    if _PH is None:
        sys.exit("argon2-cffi not installed — run inside the project venv (mise exec -- ...)")

    existing = (
        await session.execute(text("SELECT id FROM persons WHERE email = :e"), {"e": email})
    ).fetchone()
    if existing:
        person_id = existing.id
        print(f"Person already exists → refreshing data ({email}, {person_id})")
    else:
        person_id = uuid.uuid4()
        session.add(
            Person(
                id=person_id, name=name, email=email,
                password_hash=_PH.hash(password), role="user", is_active=True,
                sms_ingest_token=_new_token(),
            )
        )
        await session.flush()
        print(f"Created person {name} <{email}> ({person_id})")

    # Create every supported holding type, capturing ids by key for the
    # transaction/flow seeding below.
    h: dict[str, uuid.UUID] = {}
    for spec in _HOLDINGS:
        hid = await _upsert_holding(
            session, person_id, holding_type=spec["holding_type"],
            nickname=spec["nickname"], institution=spec["institution"],
            is_asset=spec["is_asset"], metadata=spec.get("metadata"),
            currency=spec.get("currency", "INR"),
        )
        h[spec["key"]] = hid
        await _upsert_valuations(session, hid, spec["valuations"])
    print(f"Seeded {len(_HOLDINGS)} holdings across {len({s['holding_type'] for s in _HOLDINGS})} instrument types")

    savings, card, mf, equity = h["savings"], h["card"], h["mf"], h["equity"]

    inserted = 0
    for year, month in _MONTHS:
        for day, amt, desc, merch, cat, sub, on_card in _MONTHLY:
            account = card if on_card else savings
            txn_id = await _insert_txn(
                session, person_id, account, txn_date=date(year, month, day),
                amount=D(amt), description_raw=desc, merchant_clean=merch,
                category=cat, subcategory=sub,
            )
            if txn_id is None:
                continue
            inserted += 1
            # SIP debits → a matching contribution flow on the investment holding
            if cat == "Investments":
                holding = mf if sub == "Mutual Fund" else equity
                session.add(
                    HoldingFlow(
                        id=uuid.uuid4(), holding_id=holding,
                        flow_date=date(year, month, day), amount=abs(D(amt)),
                        flow_type="contribution", linked_transaction_id=txn_id,
                    )
                )
    print(f"Inserted {inserted} new transactions (existing ones skipped)")

    # ── bills: one upcoming CC statement + one utility ──
    for biller, kind, amount, min_due, due, period, acct in [
        ("HDFC Millennia CC", "cc_statement", "21340", "2140", date(2026, 7, 5), "Jun 2026", card),
        ("BESCOM", "utility", "1499", None, date(2026, 6, 28), None, None),
    ]:
        exists = (
            await session.execute(
                text(
                    "SELECT 1 FROM bills WHERE person_id = :pid AND biller = :b AND due_date = :d"
                ),
                {"pid": str(person_id), "b": biller, "d": due},
            )
        ).fetchone()
        if exists:
            continue
        session.add(
            Bill(
                id=uuid.uuid4(), person_id=person_id, kind=kind, biller=biller,
                account_id=acct, amount_due=D(amount),
                min_due=D(min_due) if min_due else None, due_date=due,
                statement_period=period, status="open", source="manual",
            )
        )

    await session.commit()

    token = (
        await session.execute(
            text("SELECT sms_ingest_token FROM persons WHERE id = :pid"),
            {"pid": str(person_id)},
        )
    ).scalar()
    print("\n✓ Done.")
    print(f"  Login:  {email} / {password}")
    print(f"  Person: {person_id}")
    print(f"  SMS ingest token: {token}")


async def delete(session: AsyncSession, email: str) -> None:
    row = (
        await session.execute(text("SELECT id, name FROM persons WHERE email = :e"), {"e": email})
    ).fetchone()
    if not row:
        sys.exit(f"No person with email {email}")
    pid = str(row.id)
    print(f"Deleting {row.name} <{email}> ({pid}) and all dependent rows…")
    # FK-safe order: children before parents.
    for sql in [
        "DELETE FROM transaction_splits WHERE transaction_id IN (SELECT id FROM transactions WHERE person_id = :pid)",
        "UPDATE bills SET paid_txn_id = NULL WHERE person_id = :pid",
        "DELETE FROM holding_flows WHERE holding_id IN (SELECT id FROM holdings WHERE person_id = :pid)",
        "DELETE FROM holding_valuations WHERE holding_id IN (SELECT id FROM holdings WHERE person_id = :pid)",
        "DELETE FROM bills WHERE person_id = :pid",
        "DELETE FROM transactions WHERE person_id = :pid",
        "DELETE FROM holdings WHERE person_id = :pid",
        "DELETE FROM persons WHERE id = :pid",
    ]:
        res = await session.execute(text(sql), {"pid": pid})
        print(f"  {res.rowcount:>5}  {sql.split(' WHERE')[0].replace('DELETE FROM ', '').replace('UPDATE ', 'update ')}")
    await session.commit()
    print("✓ Removed.")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--email", default=DEFAULT_EMAIL)
    ap.add_argument("--password", default=DEFAULT_PASSWORD)
    ap.add_argument("--name", default=DEFAULT_NAME)
    ap.add_argument("--delete", action="store_true", help="Remove the dummy user + all data")
    args = ap.parse_args()

    db_url = os.environ.get("DATABASE_URL", "")
    if not db_url:
        sys.exit("DATABASE_URL not set. Run via: mise exec -- python scripts/seed_dummy_user.py")

    engine = create_async_engine(db_url, echo=False)
    Session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with Session() as session:
        if args.delete:
            await delete(session, args.email)
        else:
            await seed(session, args.email, args.password, args.name)
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
