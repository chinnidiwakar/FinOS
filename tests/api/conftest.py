"""
DB-backed fixtures for API/integration tests.
Requires a running Postgres at TEST_DATABASE_URL.
Mark tests that use these fixtures with @pytest.mark.db.
"""

import os

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from api.core.database import Base, get_db
from api.main import app

# ingest_events has no ORM model (api/routes/v1/ingest.py writes it via raw SQL
# — see api/services/ingest_log.py), so it's invisible to Base.metadata and
# must be created separately for tests that exercise real ingest routes.
_INGEST_EVENTS_DDL = """
    CREATE TABLE IF NOT EXISTS ingest_events (
        id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        channel      TEXT NOT NULL,
        person_id    UUID REFERENCES persons(id),
        status       TEXT NOT NULL,
        sender       TEXT,
        subject      TEXT,
        raw_body     TEXT,
        bank         TEXT,
        last4        TEXT,
        amount       NUMERIC(14, 2),
        direction    TEXT,
        txn_ref      TEXT,
        error        TEXT,
        txn_id       UUID REFERENCES transactions(id),
        external_id  TEXT,
        received_at  TIMESTAMPTZ,
        processed_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
"""

# connector_settings has no ORM model either (api/repos/connector_settings.py
# is raw SQL) — same reasoning as ingest_events above.
_CONNECTOR_SETTINGS_DDL = """
    CREATE TABLE IF NOT EXISTS connector_settings (
        id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        person_id   UUID NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
        connector   TEXT NOT NULL,
        key         TEXT NOT NULL,
        value       TEXT NOT NULL,
        created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (person_id, connector, key)
    )
"""

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://finos:devpass@localhost:5432/finos_test",
)

# NullPool: never reuse a connection across the per-test event loop. Without this,
# asyncpg raises "another operation is in progress" when function-scoped tests
# recreate the loop but the pool hands back a connection bound to the old loop.
_engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
_TestingSession = async_sessionmaker(_engine, expire_on_commit=False)


@pytest_asyncio.fixture
async def create_tables():
    # Function-scoped: fresh schema per test → clean isolation, matches the
    # function-scoped event loop (pytest-asyncio).
    async with _engine.begin() as conn:
        await conn.execute(text("DROP TABLE IF EXISTS ingest_events"))
        await conn.execute(text("DROP TABLE IF EXISTS connector_settings"))
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pgcrypto"))
        await conn.execute(text(_INGEST_EVENTS_DDL))
        await conn.execute(text(_CONNECTOR_SETTINGS_DDL))
    yield
    async with _engine.begin() as conn:
        await conn.execute(text("DROP TABLE IF EXISTS ingest_events"))
        await conn.execute(text("DROP TABLE IF EXISTS connector_settings"))
        await conn.run_sync(Base.metadata.drop_all)


@pytest_asyncio.fixture
async def db_session(create_tables) -> AsyncSession:
    async with _TestingSession() as session:
        yield session


@pytest_asyncio.fixture
async def client(db_session: AsyncSession) -> AsyncClient:
    app.dependency_overrides[get_db] = lambda: db_session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()
