#!/usr/bin/env python3
"""
Seed category rules for standard Indian personal finance.
Usage: PYTHONPATH=. .venv/bin/python scripts/seed_categories.py

Safe to re-run — skips rules that already exist (matched by pattern + pattern_type).
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select
from api.core.database import AsyncSessionLocal
from api.models.transactions import CategoryRule
import uuid

# (pattern, pattern_type, category, subcategory, priority)
RULES = [
    # ── Investments ───────────────────────────────────────────────────────────
    ("ACH-DR-Groww",          "contains", "Investments", "Mutual Fund",    110),
    ("ACH-DR-ZERODHA",        "contains", "Investments", "Stocks",         110),
    ("Groww",                  "contains", "Investments", "Mutual Fund",    100),
    ("Zerodha",                "contains", "Investments", "Stocks",         100),
    ("KITE",                   "contains", "Investments", "Stocks",          90),
    ("COIN",                   "contains", "Investments", "Mutual Fund",     90),
    ("MUTUAL FUND",            "contains", "Investments", "Mutual Fund",     90),
    ("SIP",                    "contains", "Investments", "Mutual Fund",     85),
    ("INDMONEY",               "contains", "Investments", None,              90),
    ("INDmoney",               "contains", "Investments", None,              90),

    # ── Salary ────────────────────────────────────────────────────────────────
    ("SALARY",                 "contains", "Salary",      None,             110),
    ("PAYROLL",                "contains", "Salary",      None,             110),
    ("SAL CREDIT",             "contains", "Salary",      None,             105),
    ("ACH CR.*SALARY",         "regex",    "Salary",      None,             105),

    # ── Food & Dining ─────────────────────────────────────────────────────────
    ("SWIGGY",                 "contains", "Food & Dining", None,           100),
    ("ZOMATO",                 "contains", "Food & Dining", None,           100),
    ("DOMINOS",                "contains", "Food & Dining", None,            90),
    ("PIZZA HUT",              "contains", "Food & Dining", None,            90),
    ("MCDONALDS",              "contains", "Food & Dining", None,            90),
    ("BURGER KING",            "contains", "Food & Dining", None,            90),
    ("STARBUCKS",              "contains", "Food & Dining", None,            90),
    ("KFC",                    "contains", "Food & Dining", None,            90),
    ("SUBWAY",                 "contains", "Food & Dining", None,            90),
    ("CAFE COFFEE DAY",        "contains", "Food & Dining", None,            90),
    ("CCD",                    "contains", "Food & Dining", None,            80),
    ("RESTAURANT",             "contains", "Food & Dining", None,            70),

    # ── Groceries ─────────────────────────────────────────────────────────────
    ("BLINKIT",                "contains", "Groceries",   None,             100),
    ("SWIGGY INSTAMART",       "contains", "Groceries",   None,             105),
    ("BIGBASKET",              "contains", "Groceries",   None,             100),
    ("JIOMART",                "contains", "Groceries",   None,             100),
    ("ZEPTO",                  "contains", "Groceries",   None,             100),
    ("DMART",                  "contains", "Groceries",   None,              90),
    ("GROFERS",                "contains", "Groceries",   None,              90),
    ("NATURE.?S BASKET",       "regex",    "Groceries",   None,              90),
    ("RELIANCE FRESH",         "contains", "Groceries",   None,              90),
    ("MORE SUPERMARKET",       "contains", "Groceries",   None,              90),

    # ── Transport ─────────────────────────────────────────────────────────────
    ("UBER",                   "contains", "Transport",   "Cab",            100),
    ("OLA",                    "contains", "Transport",   "Cab",            100),
    ("RAPIDO",                 "contains", "Transport",   "Bike",           100),
    ("DMRC",                   "contains", "Transport",   "Metro",          100),
    ("METRO RAIL",             "contains", "Transport",   "Metro",           95),
    ("AUTO",                   "contains", "Transport",   "Auto",            70),
    ("REDBUS",                 "contains", "Transport",   "Bus",             95),

    # ── Fuel ──────────────────────────────────────────────────────────────────
    ("INDIAN OIL",             "contains", "Fuel",        None,             100),
    ("IOCL",                   "contains", "Fuel",        None,             100),
    ("BHARAT PETROLEUM",       "contains", "Fuel",        None,             100),
    ("BPCL",                   "contains", "Fuel",        None,             100),
    ("HINDUSTAN PETROLEUM",    "contains", "Fuel",        None,             100),
    ("HPCL",                   "contains", "Fuel",        None,             100),
    ("HP PETROL",              "contains", "Fuel",        None,              95),
    ("PETROL PUMP",            "contains", "Fuel",        None,              90),
    ("UPI-.*PETROL",           "regex",    "Fuel",        None,              85),
    ("UPI-Motor Fuels",        "contains", "Fuel",        None,              95),

    # ── Entertainment ─────────────────────────────────────────────────────────
    ("NETFLIX",                "contains", "Entertainment", "OTT",          100),
    ("HOTSTAR",                "contains", "Entertainment", "OTT",          100),
    ("AMAZON PRIME",           "contains", "Entertainment", "OTT",          100),
    ("PRIME VIDEO",            "contains", "Entertainment", "OTT",          100),
    ("SPOTIFY",                "contains", "Entertainment", "Music",        100),
    ("YOUTUBE PREMIUM",        "contains", "Entertainment", "OTT",          100),
    ("SONYLIV",                "contains", "Entertainment", "OTT",           95),
    ("BOOKMYSHOW",             "contains", "Entertainment", "Movies",       100),
    ("PVR",                    "contains", "Entertainment", "Movies",        95),
    ("INOX",                   "contains", "Entertainment", "Movies",        95),
    ("CLAUDE.AI",              "contains", "Entertainment", "Subscription",  90),
    ("ANTHROPIC",              "contains", "Entertainment", "Subscription",  90),

    # ── Shopping ──────────────────────────────────────────────────────────────
    ("AMAZON",                 "contains", "Shopping",    None,             100),
    ("FLIPKART",               "contains", "Shopping",    None,             100),
    ("MYNTRA",                 "contains", "Shopping",    "Clothing",       100),
    ("AJIO",                   "contains", "Shopping",    "Clothing",       100),
    ("MEESHO",                 "contains", "Shopping",    None,             100),
    ("NYKAA",                  "contains", "Shopping",    "Beauty",         100),
    ("PEPPERFRY",              "contains", "Shopping",    "Furniture",      100),
    ("SHOPPERS STOP",          "contains", "Shopping",    "Clothing",        95),
    ("PANTALOONS",             "contains", "Shopping",    "Clothing",        95),
    ("CROMA",                  "contains", "Shopping",    "Electronics",     95),
    ("VIJAY SALES",            "contains", "Shopping",    "Electronics",     95),

    # ── Health ────────────────────────────────────────────────────────────────
    ("APOLLO PHARMACY",        "contains", "Health",      "Pharmacy",       105),
    ("APOLLO",                 "contains", "Health",      "Hospital",       100),
    ("PHARMEASY",              "contains", "Health",      "Pharmacy",       100),
    ("MEDPLUS",                "contains", "Health",      "Pharmacy",       100),
    ("NETMEDS",                "contains", "Health",      "Pharmacy",       100),
    ("TATA MED",               "contains", "Health",      "Pharmacy",        95),
    ("HOSPITAL",               "contains", "Health",      "Hospital",        90),
    ("PHARMACY",               "contains", "Health",      "Pharmacy",        90),
    ("CLINIC",                 "contains", "Health",      "Clinic",          90),
    ("CURE.?FIT",              "regex",    "Health",      "Fitness",         95),
    ("CULT.?FIT",              "regex",    "Health",      "Fitness",         95),
    ("GYM",                    "contains", "Health",      "Fitness",         80),

    # ── Utilities ─────────────────────────────────────────────────────────────
    ("AIRTEL",                 "contains", "Utilities",   "Mobile",         100),
    ("JIO",                    "contains", "Utilities",   "Mobile",         100),
    ("BSNL",                   "contains", "Utilities",   "Mobile",         100),
    ("VI ",                    "contains", "Utilities",   "Mobile",          90),
    ("VODAFONE",               "contains", "Utilities",   "Mobile",          90),
    ("ELECTRICITY",            "contains", "Utilities",   "Electricity",    100),
    ("POWER BILL",             "contains", "Utilities",   "Electricity",    100),
    ("BROADBAND",              "contains", "Utilities",   "Internet",        95),
    ("TATA PLAY",              "contains", "Utilities",   "DTH",             95),
    ("DISH TV",                "contains", "Utilities",   "DTH",             95),
    ("WATER BILL",             "contains", "Utilities",   "Water",           95),
    ("GAS BILL",               "contains", "Utilities",   "Gas",             95),
    ("BBPS",                   "contains", "Utilities",   None,              70),

    # ── Insurance ─────────────────────────────────────────────────────────────
    ("ACH D- MAXLIFE",         "contains", "Insurance",   "Life",           110),
    ("MAXLIFE",                "contains", "Insurance",   "Life",           105),
    ("LIC ",                   "contains", "Insurance",   "Life",           100),
    ("HDFC LIFE",              "contains", "Insurance",   "Life",           100),
    ("ICICI PRU",              "contains", "Insurance",   "Life",           100),
    ("STAR HEALTH",            "contains", "Insurance",   "Health",         100),
    ("NIVA BUPA",              "contains", "Insurance",   "Health",         100),
    ("INSURANCE",              "contains", "Insurance",   None,              80),

    # ── Travel ────────────────────────────────────────────────────────────────
    ("IRCTC",                  "contains", "Travel",      "Train",          100),
    ("MAKEMYTRIP",             "contains", "Travel",      None,             100),
    ("GOIBIBO",                "contains", "Travel",      None,             100),
    ("CLEARTRIP",              "contains", "Travel",      None,             100),
    ("INDIGO",                 "contains", "Travel",      "Flight",          95),
    ("AIR INDIA",              "contains", "Travel",      "Flight",          95),
    ("SPICEJET",               "contains", "Travel",      "Flight",          95),
    ("OYO",                    "contains", "Travel",      "Hotel",           95),
    ("TREEBO",                 "contains", "Travel",      "Hotel",           95),
    ("AIRBNB",                 "contains", "Travel",      "Hotel",           95),

    # ── Education ─────────────────────────────────────────────────────────────
    ("SCHOOL FEE",             "contains", "Education",   "School",         100),
    ("COLLEGE FEE",            "contains", "Education",   "College",        100),
    ("UDEMY",                  "contains", "Education",   "Online",         100),
    ("COURSERA",               "contains", "Education",   "Online",         100),
    ("BYJU",                   "contains", "Education",   "Online",         100),
    ("UNACADEMY",              "contains", "Education",   "Online",         100),

    # ── Dividend Income ───────────────────────────────────────────────────────
    ("ACH-CR-.*-NACH",            "regex",    "Dividend Income", None,           125),
    ("APBS C- CREDIT",            "contains", "Dividend Income", None,           120),

    # ── Banking Fees ──────────────────────────────────────────────────────────
    ("INTEREST CREDIT",        "contains", "Banking Fees", "Interest",      100),
    ("INT.PD",                 "contains", "Banking Fees", "Interest",      100),
    ("INTEREST PAID",          "contains", "Banking Fees", "Interest",      100),
    ("TAX RECOVERY",           "contains", "Banking Fees", "Tax",           100),
    ("QUARTERLY INTEREST",     "contains", "Banking Fees", "Interest",      100),
    ("ANNUAL CHARGES",         "contains", "Banking Fees", "Charges",        90),
    ("SMS CHARGES",            "contains", "Banking Fees", "Charges",        90),

    # ── Credit Card Payment ───────────────────────────────────────────────────
    ("CC PAYMENT",             "contains", "Credit Card Payment", None,     110),
    ("BPPY CC PAYMENT",        "contains", "Credit Card Payment", None,     110),
    ("BBPS Payment Received",  "contains", "Credit Card Payment", None,     110),
    ("CREDIT CARD",            "contains", "Credit Card Payment", None,     100),

    # ── EMI ───────────────────────────────────────────────────────────────────
    # Match a real EMI debit, NOT the statement's "EMI-eligible" badge. HDFC
    # prefixes EMI-eligible *purchases* with a leading "EMI " (e.g.
    # "EMI OLIVAHYDERABAD"), while genuine EMI rows look like "OFFUS EMI,INT
    # NBR:…" or "EMI,PRIN NB:…". The old bare contains-rule tagged every
    # eligible purchase as EMI (and would also match PREMIUM/EMIRATES).
    (r"\b(?:OFFUS|AGGREGATOR)\s+EMI\b"
     r"|\bEMI\b\s*[,:]"
     r"|\bEMI\b\s*[#/-]?\s*\d"
     r"|\bEMI\s+(?:CONVERSION|DEBIT|PRINCIPAL|INTEREST|PROCNG|PROCESSING|FEE|CHARGES|TXN|TRANSACTION)\b",
     "regex", "EMI", None, 100),
    ("LOAN PAYMENT",           "contains", "EMI",         None,              95),
    ("ACH.*LOAN",              "regex",    "EMI",         None,              90),

    # ── Rent ──────────────────────────────────────────────────────────────────
    ("RENT",                   "contains", "Rent",        None,              90),
    ("HOUSE RENT",             "contains", "Rent",        None,             100),
    # Recurring monthly IMPS/P2A payment to landlord, narration ends "/ren" —
    # was previously hidden as a blanket P2A "Transfer" (see 2026-06-25 fix).
    ("SunitaRao",              "contains", "Rent",        None,             100),

    # ── Self-transfer detection ───────────────────────────────────────────────
    # Masked own-account patterns (bank hides account numbers with X's in notifications)
    ("Bank Account XXX",       "contains", "Transfer",    "Self",           125),
    ("UPI-XXXXXXXXXX",         "contains", "Transfer",    "Self",           122),
    ("A/c no. XX",             "contains", "Transfer",    "Self",           118),
    ("Axis Bank A/c XX",       "contains", "Transfer",    "Self",           118),
    # P2A (peer-to-account) self-transfer — recipient is the account holder,
    # name may have variable spacing ("ROHAN  VERMA"). Word-bounded so it
    # doesn't false-match "MOHAN VERMA" (a different person).
    (r"P2A/.*\bROHAN\s+VERMA\b", "regex", "Transfer", "Self",               118),
    # NOTE: bare "UPI/P2A/" / "IMPS/P2A/" patterns are deliberately NOT rules
    # here — P2A means "person to account" and matches payments to ANY named
    # recipient, not just your own accounts. Tagging those as Transfer hid real
    # expenses (rent, repayments) from spend analytics. Self-transfer must be
    # detected by name match (the rule above, IMPS.*ROHANVERMA, ROHAN VERMA-
    # ROHAN VERMA, SELF- below) or the masked-account patterns above, not by
    # the P2A prefix alone.
]


async def seed():
    async with AsyncSessionLocal() as session:
        # Load existing patterns to avoid duplication
        result = await session.execute(select(CategoryRule))
        existing = {(r.pattern.lower(), r.pattern_type) for r in result.scalars()}

        added = 0
        for pattern, ptype, category, subcategory, priority in RULES:
            key = (pattern.lower(), ptype)
            if key in existing:
                continue
            rule = CategoryRule(
                id=uuid.uuid4(),
                pattern=pattern,
                pattern_type=ptype,
                category=category,
                subcategory=subcategory,
                priority=priority,
                is_active=True,
            )
            session.add(rule)
            added += 1

        await session.commit()
        print(f"Seeded {added} rules ({len(RULES) - added} already existed).")


if __name__ == "__main__":
    asyncio.run(seed())
