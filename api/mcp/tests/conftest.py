"""
Fixtures for api/mcp/tests/ — deliberately independent of tests/api/conftest.py,
which imports api.main (FastAPI) and therefore can't be reused from this
mcp-SDK-only venv (see docs/ctx/mcp.md on why api/mcp/.venv is isolated).
"""

import os

import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

import api.models  # noqa: F401 — registers all model metadata on Base
from api.core.database import Base

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://finos:devpass@localhost:5432/finos_test",
)

_engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
_TestingSession = async_sessionmaker(_engine, expire_on_commit=False)


@pytest_asyncio.fixture
async def create_tables():
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest_asyncio.fixture(autouse=True)
async def db_session(create_tables, monkeypatch):
    # oauth_provider.py binds `AsyncSessionLocal` at module import time
    # (`from api.core.database import AsyncSessionLocal`), so patching
    # api.core.database's attribute alone wouldn't reach it — tools.py's
    # equivalent import is function-local and doesn't need this. Point both
    # at the same test engine so a test's db_session fixture and a
    # provider/tools call under test see the same rows.
    monkeypatch.setattr("api.core.database.AsyncSessionLocal", _TestingSession)
    monkeypatch.setattr("api.mcp.oauth_provider.AsyncSessionLocal", _TestingSession)
    async with _TestingSession() as session:
        yield session


@pytest_asyncio.fixture(autouse=True)
async def _clear_redis():
    import api.core.redis as redis_module

    redis_module._client = None
    redis = await redis_module.get_redis()
    yield
    async for key in redis.scan_iter("finos:mcp_oauth_*"):
        await redis.delete(key)
    await redis_module.close_redis()
