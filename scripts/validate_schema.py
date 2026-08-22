"""
Schema validation script.

Checks that the local Postgres DB matches the expected FinOS schema:
  - All required tables exist with the correct columns (name, type, nullable)
  - Required constraints and unique indexes are present
  - All analytical views exist
  - The txn_type enum has the correct values
  - Alembic migration head matches the latest migration on disk

Usage:
    python scripts/validate_schema.py [--db-url postgresql://...]

DATABASE_URL env var is used if --db-url is not provided.
Default: postgresql://finos:finos@localhost:5432/finos
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

import asyncpg

DEFAULT_DB = "postgresql://finos:finos@localhost:5432/finos"


@dataclass
class Result:
    passed: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)

    def ok(self, msg: str) -> None:
        self.passed.append(msg)
        print(f"  OK    {msg}")

    def fail(self, msg: str) -> None:
        self.failed.append(msg)
        print(f"  FAIL  {msg}")

    def check(self, condition: bool, ok_msg: str, fail_msg: str) -> None:
        if condition:
            self.ok(ok_msg)
        else:
            self.fail(fail_msg)


# ── Expected schema ────────────────────────────────────────────────────────────

# table → {column: (pg_data_type_fragment, nullable)}
# pg_data_type_fragment is matched with startswith() on information_schema udt/data_type.
EXPECTED_TABLES: dict[str, dict[str, tuple[str, bool]]] = {
    "persons": {
        "id":            ("uuid", False),
        "name":          ("text", False),
        "email":         ("text", True),
        "password_hash": ("text", True),
        "role":          ("text", False),          # NOT NULL DEFAULT 'user' (migration 0003)
        "created_at":    ("timestamp", False),
        "updated_at":    ("timestamp", False),
    },
    "holdings": {
        "id":           ("uuid", False),
        "person_id":    ("uuid", False),
        "holding_type": ("text", False),
        "nickname":     ("text", False),
        "institution":  ("text", True),
        "currency":     ("character", False),
        "is_asset":     ("bool", False),
        "is_active":    ("bool", False),
        "metadata":     ("jsonb", False),
        "created_at":   ("timestamp", False),
        "updated_at":   ("timestamp", False),
    },
    "holding_valuations": {
        "id":          ("uuid", False),
        "holding_id":  ("uuid", False),
        "as_of_date":  ("date", False),
        "value":       ("numeric", False),
        "quantity":    ("numeric", True),
        "unit_price":  ("numeric", True),
        "source":      ("text", False),
        "raw_payload": ("jsonb", True),
        "created_at":  ("timestamp", False),
    },
    "holding_flows": {
        "id":                    ("uuid", False),
        "holding_id":            ("uuid", False),
        "flow_date":             ("date", False),
        "amount":                ("numeric", False),
        "flow_type":             ("text", False),
        "linked_transaction_id": ("uuid", True),
        "notes":                 ("text", True),
        "created_at":            ("timestamp", False),
    },
    "merchants": {
        "id":                  ("uuid", False),
        "canonical_name":      ("text", False),
        "default_category":    ("text", True),
        "default_subcategory": ("text", True),
        "aliases":             ("array", False),
        "logo_url":            ("text", True),
        "created_at":          ("timestamp", False),
        "updated_at":          ("timestamp", False),
    },
    "category_rules": {
        "id":             ("uuid", False),
        "pattern":        ("text", False),
        "pattern_type":   ("text", False),
        "merchant_clean": ("text", True),
        "category":       ("text", False),
        "subcategory":    ("text", True),
        "priority":       ("int", False),
        "is_active":      ("bool", False),
        "created_at":     ("timestamp", False),
    },
    "transactions": {
        "id":                ("uuid", False),
        "account_id":        ("uuid", False),
        "person_id":         ("uuid", False),
        "txn_date":          ("date", False),
        "amount":            ("numeric", False),
        "txn_type":          ("txn_type", False),   # enum — matched against udt_name
        "description_raw":   ("text", False),
        "merchant_clean":    ("text", True),
        "merchant_id":       ("uuid", True),
        "category":          ("text", True),
        "user_category":     ("text", True),
        "subcategory":       ("text", True),
        "user_subcategory":  ("text", True),
        "notes":             ("text", True),
        "source_row_hash":   ("text", False),
        "is_pending":        ("bool", False),
        "source":            ("text", False),
        "txn_ref":           ("text", True),
        "confidence":        ("text", False),
        "observation_count": ("int", False),
        "created_at":        ("timestamp", False),
        "updated_at":        ("timestamp", False),
    },
    "transaction_splits": {
        "id":             ("uuid", False),
        "transaction_id": ("uuid", False),
        "amount":         ("numeric", False),
        "category":       ("text", False),
        "subcategory":    ("text", True),
        "notes":          ("text", True),
        "created_at":     ("timestamp", False),
    },
    "audit_events": {
        "id":          ("uuid", False),
        "event_type":  ("text", False),
        "entity_type": ("text", False),
        "entity_id":   ("uuid", True),
        "person_id":   ("uuid", True),
        "actor":       ("text", False),
        "payload":     ("jsonb", False),
        "created_at":  ("timestamp", False),
    },
}

EXPECTED_VIEWS = [
    "v_transactions_flat",
    "v_monthly_summary",
    "v_merchant_yearly",
    "v_net_worth_daily",
    "v_recurring_detected",
]

EXPECTED_TXN_TYPE_VALUES = {
    "standard", "transfer", "cc_payment", "loan_payment", "refund", "investment"
}

EXPECTED_UNIQUE: list[tuple[str, tuple[str, ...]]] = [
    ("transactions",       ("source_row_hash",)),
    ("merchants",          ("canonical_name",)),
    ("holding_valuations", ("holding_id", "as_of_date")),
    ("persons",            ("email",)),
]

EXPECTED_INDEXES = [
    ("transactions", "person_id"),
    ("transactions", "account_id"),
    ("transactions", "txn_type"),
    ("transactions", "category"),
    ("transactions", "account_id"),         # matcher index includes account_id, txn_date, amount
    ("holdings",     "person_id"),
    ("category_rules", "priority"),
    ("audit_events", "person_id"),
]

def _expected_migration_head() -> str:
    """
    Read the real head revision straight from the migrations/ directory on
    disk via Alembic's own ScriptDirectory, instead of a hand-maintained
    constant — a hardcoded "0005" here silently went nineteen migrations
    stale (real head: 0019) since nothing kept it in sync, which is exactly
    why this check was never wired into CI.
    """
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    root = Path(__file__).resolve().parent.parent
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    return ScriptDirectory.from_config(config).get_current_head()


# ── Checks ─────────────────────────────────────────────────────────────────────

async def check_tables(conn, r: Result) -> None:
    rows = await conn.fetch("""
        SELECT table_name FROM information_schema.tables
        WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
    """)
    existing = {row["table_name"] for row in rows}
    for tbl in EXPECTED_TABLES:
        r.check(tbl in existing, f"table '{tbl}' exists", f"MISSING table '{tbl}'")


async def check_columns(conn, r: Result) -> None:
    rows = await conn.fetch("""
        SELECT table_name, column_name,
               data_type, udt_name,
               is_nullable
        FROM information_schema.columns
        WHERE table_schema = 'public'
        ORDER BY table_name, ordinal_position
    """)
    actual: dict[str, dict[str, tuple[str, bool]]] = {}
    for row in rows:
        tbl = row["table_name"]
        col = row["column_name"]
        # Use udt_name for user-defined types (enums), data_type otherwise
        dtype = row["udt_name"] if row["data_type"] == "USER-DEFINED" else row["data_type"]
        nullable = row["is_nullable"] == "YES"
        actual.setdefault(tbl, {})[col] = (dtype.lower(), nullable)

    for tbl, cols in EXPECTED_TABLES.items():
        if tbl not in actual:
            continue
        for col, (expected_type, expected_nullable) in cols.items():
            if col not in actual[tbl]:
                r.fail(f"{tbl}.{col}: MISSING column")
                continue
            actual_type, actual_nullable = actual[tbl][col]
            type_ok = actual_type.startswith(expected_type.lower())
            if not type_ok:
                r.fail(f"{tbl}.{col}: type mismatch — got '{actual_type}', want '{expected_type}*'")
            else:
                r.ok(f"{tbl}.{col}: OK ({actual_type}{'?' if actual_nullable else ''})")
            if actual_nullable != expected_nullable:
                r.fail(
                    f"{tbl}.{col}: nullable mismatch — "
                    f"got nullable={actual_nullable}, want {expected_nullable}"
                )


async def check_views(conn, r: Result) -> None:
    rows = await conn.fetch("""
        SELECT table_name FROM information_schema.views WHERE table_schema = 'public'
    """)
    existing = {row["table_name"] for row in rows}
    for v in EXPECTED_VIEWS:
        r.check(v in existing, f"view '{v}' exists", f"MISSING view '{v}'")


async def check_enum(conn, r: Result) -> None:
    rows = await conn.fetch("""
        SELECT e.enumlabel FROM pg_enum e
        JOIN pg_type t ON t.oid = e.enumtypid
        WHERE t.typname = 'txn_type'
    """)
    values = {row["enumlabel"] for row in rows}
    missing = EXPECTED_TXN_TYPE_VALUES - values
    extra = values - EXPECTED_TXN_TYPE_VALUES
    if not missing and not extra:
        r.ok(f"txn_type enum: correct values {sorted(values)}")
    if missing:
        r.fail(f"txn_type enum: MISSING values {sorted(missing)}")
    if extra:
        r.fail(f"txn_type enum: UNEXPECTED values {sorted(extra)}")


async def check_unique_constraints(conn, r: Result) -> None:
    rows = await conn.fetch("""
        SELECT tc.table_name,
               array_agg(kcu.column_name ORDER BY kcu.ordinal_position) AS cols
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
          ON tc.constraint_name = kcu.constraint_name AND tc.table_schema = kcu.table_schema
        WHERE tc.constraint_type IN ('UNIQUE', 'PRIMARY KEY')
          AND tc.table_schema = 'public'
        GROUP BY tc.table_name, tc.constraint_name
    """)
    actual: set[tuple[str, frozenset]] = set()
    for row in rows:
        actual.add((row["table_name"], frozenset(row["cols"])))

    for tbl, cols in EXPECTED_UNIQUE:
        key = (tbl, frozenset(cols))
        r.check(
            key in actual,
            f"unique on {tbl}({', '.join(cols)}): OK",
            f"MISSING unique constraint on {tbl}({', '.join(cols)})",
        )


async def check_indexes(conn, r: Result) -> None:
    rows = await conn.fetch("""
        SELECT tablename, indexdef FROM pg_indexes WHERE schemaname = 'public'
    """)
    idx_defs: dict[str, list[str]] = {}
    for row in rows:
        idx_defs.setdefault(row["tablename"], []).append(row["indexdef"].lower())

    for tbl, col_sig in EXPECTED_INDEXES:
        defs = idx_defs.get(tbl, [])
        found = any(col_sig.lower() in d for d in defs)
        r.check(
            found,
            f"index on {tbl} covering '{col_sig}': OK",
            f"MISSING index on {tbl} covering '{col_sig}'",
        )


async def check_category_rule_constraint(conn, r: Result) -> None:
    rows = await conn.fetch("""
        SELECT cc.check_clause
        FROM information_schema.check_constraints cc
        JOIN information_schema.constraint_column_usage ccu
          ON cc.constraint_name = ccu.constraint_name
        WHERE ccu.table_name = 'category_rules' AND ccu.column_name = 'pattern_type'
    """)
    found = any("regex" in row["check_clause"] for row in rows)
    r.check(
        found,
        "category_rules.pattern_type CHECK constraint present",
        "MISSING CHECK constraint on category_rules.pattern_type",
    )


async def check_fk_integrity(conn, r: Result) -> None:
    rows = await conn.fetch("""
        SELECT tc.table_name, kcu.column_name, ccu.table_name AS foreign_table_name
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
          ON tc.constraint_name = kcu.constraint_name
        JOIN information_schema.constraint_column_usage ccu
          ON tc.constraint_name = ccu.constraint_name
        WHERE tc.constraint_type = 'FOREIGN KEY' AND tc.table_schema = 'public'
    """)
    fks = {(row["table_name"], row["column_name"]): row["foreign_table_name"] for row in rows}
    expected_fks = [
        ("transactions",       "account_id",        "holdings"),
        ("transactions",       "person_id",          "persons"),
        ("holdings",           "person_id",          "persons"),
        ("holding_valuations", "holding_id",         "holdings"),
        ("holding_flows",      "holding_id",         "holdings"),
        ("transaction_splits", "transaction_id",     "transactions"),
    ]
    for tbl, col, ref_tbl in expected_fks:
        r.check(
            fks.get((tbl, col)) == ref_tbl,
            f"FK {tbl}.{col} → {ref_tbl}: OK",
            f"MISSING FK {tbl}.{col} → {ref_tbl}",
        )


async def check_alembic_version(conn, r: Result) -> None:
    expected = _expected_migration_head()
    try:
        row = await conn.fetchrow("SELECT version_num FROM alembic_version")
        if row is None:
            r.fail("alembic_version table is empty — no migrations applied")
            return
        version = row["version_num"]
        r.check(
            version == expected,
            f"alembic version: {version} (matches migrations/ head {expected})",
            f"alembic version MISMATCH: DB is at '{version}', migrations/ head is '{expected}' — run 'make migrate'",
        )
    except asyncpg.exceptions.UndefinedTableError:
        r.fail("alembic_version table does not exist — run 'make migrate'")


# ── Runner ─────────────────────────────────────────────────────────────────────

async def run(db_url: str) -> Result:
    # asyncpg uses postgresql:// not postgresql+asyncpg://
    url = db_url.replace("+asyncpg", "")
    conn = await asyncpg.connect(url)
    r = Result()

    print("\n── Tables ─────────────────────────────────────────────────────")
    await check_tables(conn, r)
    print("\n── Columns ────────────────────────────────────────────────────")
    await check_columns(conn, r)
    print("\n── Views ──────────────────────────────────────────────────────")
    await check_views(conn, r)
    print("\n── Enum ───────────────────────────────────────────────────────")
    await check_enum(conn, r)
    print("\n── Unique Constraints ─────────────────────────────────────────")
    await check_unique_constraints(conn, r)
    print("\n── Indexes ────────────────────────────────────────────────────")
    await check_indexes(conn, r)
    print("\n── CHECK Constraints ──────────────────────────────────────────")
    await check_category_rule_constraint(conn, r)
    print("\n── Foreign Keys ───────────────────────────────────────────────")
    await check_fk_integrity(conn, r)
    print("\n── Migration Version ──────────────────────────────────────────")
    await check_alembic_version(conn, r)

    await conn.close()
    return r


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate FinOS database schema")
    parser.add_argument("--db-url", default=os.getenv("DATABASE_URL", DEFAULT_DB))
    args = parser.parse_args()

    print(f"Connecting to: {args.db_url.split('@')[-1]}")
    try:
        r = asyncio.run(run(args.db_url))
    except (OSError, asyncpg.exceptions.PostgresConnectionError) as e:
        print(f"\nERROR: Cannot connect — {e}", file=sys.stderr)
        print("Is the DB running? Try: make up  or  make dev-db", file=sys.stderr)
        return 2

    print("\n══ Results ════════════════════════════════════════════════════")
    for msg in r.failed:
        print(f"  FAIL  {msg}")
    print(f"\n  {len(r.passed)} passed, {len(r.failed)} failed")

    if r.failed:
        print("\nSchema validation FAILED — fix issues before deploying.", file=sys.stderr)
        return 1
    print("\nSchema validation PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
