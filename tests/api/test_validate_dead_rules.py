"""
Regression coverage for scripts/validate_data.py::check_dead_category_rules
(2026-07-11) — the check that would have caught the real prod bug this
session found: a stray space in "MANOJ KUMAR YAD AV" made a real rule
match zero transactions for months, with no error or signal anywhere.
hit_count is bumped by the rule engine itself (api/services/categorization.py)
on every real match, so this check reflects actual matching behavior rather
than a re-implemented approximation of it.

Uses a raw asyncpg connection (matching the script's own connection type)
against the same schema the db_session fixture creates (create_tables),
rather than the SQLAlchemy ORM session used elsewhere in this test suite.
"""

import os
import uuid

import asyncpg
import pytest
import pytest_asyncio

from scripts.validate_data import Result, check_dead_category_rules

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://finos:devpass@localhost:5432/finos_test",
).replace("+asyncpg", "")


@pytest_asyncio.fixture
async def raw_conn(create_tables):
    c = await asyncpg.connect(TEST_DATABASE_URL)
    yield c
    await c.close()


@pytest.mark.asyncio
async def test_flags_a_long_lived_rule_with_zero_hits(raw_conn):
    await raw_conn.execute(
        """
        INSERT INTO category_rules (id, pattern, pattern_type, category, priority, is_active, source, hit_count, created_at)
        VALUES ($1, 'MANOJ KUMAR YAD AV', 'contains', 'Groceries', 50, true, 'seed', 0, now() - interval '30 days')
        """,
        uuid.uuid4(),
    )
    r = Result()
    await check_dead_category_rules(raw_conn, r)
    assert r.errors == []
    assert any("MANOJ KUMAR YAD AV" in w for w in r.warnings)


@pytest.mark.asyncio
async def test_does_not_flag_a_rule_with_hits(raw_conn):
    await raw_conn.execute(
        """
        INSERT INTO category_rules (id, pattern, pattern_type, category, priority, is_active, source, hit_count, created_at)
        VALUES ($1, 'SWIGGY', 'contains', 'Food & Dining', 100, true, 'seed', 42, now() - interval '30 days')
        """,
        uuid.uuid4(),
    )
    r = Result()
    await check_dead_category_rules(raw_conn, r)
    assert not any("SWIGGY" in w for w in r.warnings)


@pytest.mark.asyncio
async def test_does_not_flag_a_brand_new_rule_yet(raw_conn):
    """A rule created moments ago hasn't had a chance to be exercised by the
    nightly categorization sweep yet — must not be flagged prematurely."""
    await raw_conn.execute(
        """
        INSERT INTO category_rules (id, pattern, pattern_type, category, priority, is_active, source, hit_count, created_at)
        VALUES ($1, 'BRAND NEW MERCHANT', 'contains', 'Shopping', 100, true, 'user', 0, now())
        """,
        uuid.uuid4(),
    )
    r = Result()
    await check_dead_category_rules(raw_conn, r)
    assert not any("BRAND NEW MERCHANT" in w for w in r.warnings)
