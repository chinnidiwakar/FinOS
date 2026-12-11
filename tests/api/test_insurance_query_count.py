"""
Query-count regression guard for the Insurance dashboard / policy list.

The first cut of the Insurance module built each policy read with two extra
queries (provenance + members). With the page loading both the dashboard and the
policy list, that was ~4 queries per policy on every visit — the page got slower
with every policy added. These tests fail if that N+1 comes back.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import event

from api.models.insurance import (
    InsurancePolicy,
    PolicyDataSource,
    PolicyInsuredMember,
)
from api.models.persons import Person
from api.services import insurance as service
from api.services.insurance_verification import get_verification_summary


class _Counter:
    def __init__(self, engine):
        self.n = 0
        self._engine = engine
        event.listen(engine.sync_engine, "before_cursor_execute", self._on)

    def _on(self, *args, **kwargs):
        self.n += 1

    def reset(self):
        self.n = 0

    def detach(self):
        event.remove(self._engine.sync_engine, "before_cursor_execute", self._on)


async def _seed(db_session, n_policies: int):
    person = Person(id=uuid.uuid4(), name="Perf")
    db_session.add(person)
    await db_session.flush()

    for i in range(n_policies):
        p = InsurancePolicy(
            id=uuid.uuid4(), person_id=person.id, provider=f"Insurer {i}",
            policy_name=f"Policy {i}",
            policy_category="health" if i % 2 == 0 else "life",
            policy_type="family_floater", policy_owner="Self",
            premium_amount=Decimal("12000"), premium_frequency="yearly",
            next_premium_date=date.today() + timedelta(days=20),
            policy_status="active", sum_assured=Decimal("1000000"),
        )
        db_session.add(p)
        await db_session.flush()
        db_session.add_all([
            PolicyInsuredMember(
                id=uuid.uuid4(), policy_id=p.id, person_name=f"Member {i}-{k}",
                relationship="self" if k == 0 else "spouse",
            )
            for k in range(2)
        ])
        db_session.add_all([
            PolicyDataSource(
                id=uuid.uuid4(), policy_id=p.id, field_name=f,
                source_type="manual_entry", verification_status="unverified",
                confidence_score=Decimal("0.3"), extracted_value="x",
            )
            for f in ("policy_status", "sum_assured", "premium_amount")
        ])
    await db_session.commit()
    return person


@pytest.mark.asyncio
async def test_dashboard_query_count_is_constant_in_policy_count(db_session):
    person = await _seed(db_session, 15)
    counter = _Counter(db_session.bind)
    try:
        counter.reset()
        dash = await service.build_dashboard(db_session, person.id)
    finally:
        counter.detach()

    assert dash.total_policies == 15
    # 15 policies x 2 distinctly-named members -> 30 unique (name, relationship).
    assert dash.covered_members_count == 30
    # Constant set of batch queries; the N+1 version needed 30+.
    assert counter.n <= 12, f"dashboard issued {counter.n} queries for 15 policies"


@pytest.mark.asyncio
async def test_policy_list_query_count_is_constant(db_session):
    from api.repos import insurance as repo

    person = await _seed(db_session, 15)
    policies = await repo.list_policies(db_session, person.id, limit=500)

    counter = _Counter(db_session.bind)
    try:
        counter.reset()
        reads = await service.to_policy_reads(db_session, policies)
    finally:
        counter.detach()

    assert len(reads) == 15
    assert all(r.member_count == 2 for r in reads)
    assert counter.n <= 6, f"policy list issued {counter.n} queries for 15 policies"


@pytest.mark.asyncio
async def test_verification_summary_query_count_is_constant(db_session):
    person = await _seed(db_session, 15)

    counter = _Counter(db_session.bind)
    try:
        counter.reset()
        summary = await get_verification_summary(db_session, person.id)
    finally:
        counter.detach()

    assert summary.total_policies == 15
    assert counter.n <= 8, f"verification summary issued {counter.n} queries"


@pytest.mark.asyncio
async def test_batch_reads_match_single_policy_read(db_session):
    """The batched path must produce exactly what the per-policy path did."""
    from api.repos import insurance as repo

    person = await _seed(db_session, 4)
    policies = await repo.list_policies(db_session, person.id, limit=500)

    batched = await service.to_policy_reads(db_session, policies)
    singles = [await service.to_policy_read(db_session, p) for p in policies]

    assert [r.model_dump() for r in batched] == [r.model_dump() for r in singles]
