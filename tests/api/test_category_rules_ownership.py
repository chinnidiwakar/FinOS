"""
Regression coverage: a person may edit/delete the global seed catalog or
their own personal rules, but never another person's personal/learned rule.

This became a real risk the moment category_rules gained person_id
(migration 0022) — /v1/categories/rules' PATCH/DELETE handlers previously
had no ownership check at all because every rule used to be global.
"""

import uuid

import pytest

from api.core.deps import get_person_id
from api.main import app
from api.models.persons import Person
from api.models.transactions import CategoryRule


@pytest.fixture
async def two_people_and_a_rule(db_session):
    owner = Person(id=uuid.uuid4(), name="Owner")
    other = Person(id=uuid.uuid4(), name="Other")
    db_session.add_all([owner, other])
    rule = CategoryRule(
        id=uuid.uuid4(), person_id=owner.id, pattern="owner's merchant",
        pattern_type="contains", category="Shopping", priority=100,
        is_active=True, source="user",
    )
    db_session.add(rule)
    await db_session.commit()
    return owner, other, rule


@pytest.mark.asyncio
async def test_other_person_cannot_patch_someone_elses_rule(client, two_people_and_a_rule):
    owner, other, rule = two_people_and_a_rule
    app.dependency_overrides[get_person_id] = lambda: other.id
    try:
        resp = await client.patch(f"/v1/categories/rules/{rule.id}", json={"is_active": False})
        assert resp.status_code == 404
    finally:
        app.dependency_overrides.pop(get_person_id, None)


@pytest.mark.asyncio
async def test_other_person_cannot_delete_someone_elses_rule(client, two_people_and_a_rule):
    owner, other, rule = two_people_and_a_rule
    app.dependency_overrides[get_person_id] = lambda: other.id
    try:
        resp = await client.delete(f"/v1/categories/rules/{rule.id}")
        assert resp.status_code == 404
    finally:
        app.dependency_overrides.pop(get_person_id, None)


@pytest.mark.asyncio
async def test_owner_can_patch_their_own_rule(client, two_people_and_a_rule):
    owner, other, rule = two_people_and_a_rule
    app.dependency_overrides[get_person_id] = lambda: owner.id
    try:
        resp = await client.patch(f"/v1/categories/rules/{rule.id}", json={"is_active": False})
        assert resp.status_code == 200
        assert resp.json()["is_active"] is False
    finally:
        app.dependency_overrides.pop(get_person_id, None)
