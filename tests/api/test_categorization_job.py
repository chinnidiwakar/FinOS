"""
Regression guard: run_categorization_job must isolate per-person failures.

Found during the 2026-07-08 deep audit — the nightly loop had no try/except,
so one person's DB error (e.g. a bad regex rule raising, or a transient
commit failure) aborted categorization for every person after them in the
same run. The bills job already had this isolation; categorization didn't.
"""

import uuid

import pytest

from api.models.persons import Person
import api.core.database as database_module
import api.services.categorization as categorization_module
from api.services.categorization import run_categorization_job


@pytest.mark.asyncio
async def test_one_person_failure_does_not_abort_the_rest(db_session, monkeypatch):
    p1 = Person(id=uuid.uuid4(), name="Fails")
    p2 = Person(id=uuid.uuid4(), name="Succeeds")
    db_session.add_all([p1, p2])
    await db_session.commit()
    # Capture plain ids up front: the fix under test calls session.rollback()
    # on failure, which expires every ORM object in the session (including
    # these), so any *later* synchronous attribute access (p1.id) — in this
    # test's own code, not just in production — would itself raise
    # MissingGreenlet trying to lazy-load on an AsyncSession.
    p1_id, p2_id = p1.id, p2.id

    class _CtxMgr:
        async def __aenter__(self):
            return db_session

        async def __aexit__(self, *a):
            return False

    calls = []

    async def fake_run_categorization(session, person_id, use_llm=True):
        calls.append(person_id)
        if person_id == p1_id:
            raise RuntimeError("boom")
        return {"rules_applied": 0, "llm_applied": 0, "total_updated": 0, "llm_skipped_reason": None}

    # monkeypatch.setattr swaps in the plain function/object directly (no Mock
    # wrapping) — avoids interaction issues between unittest.mock's AsyncMock
    # and SQLAlchemy's greenlet-based async session machinery.
    monkeypatch.setattr(database_module, "AsyncSessionLocal", lambda: _CtxMgr())
    monkeypatch.setattr(categorization_module, "run_categorization", fake_run_categorization)

    await run_categorization_job()

    # Both persons must have been attempted — p1's failure must not have
    # short-circuited the loop before p2 was reached.
    assert p1_id in calls
    assert p2_id in calls
