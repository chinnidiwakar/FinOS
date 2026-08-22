"""
Regression guard: /v1/categories/rules must require authentication.

Found during the 2026-07-08 deep audit — these four handlers took no
PersonID dependency, and since the Next.js /api/* rewrite bypasses
middleware.ts's session check, the endpoints were reachable and writable
by anyone on the internet. Rules are global (no person_id column yet), so
an unauthenticated write could poison categorization for every user.
"""

import pytest


@pytest.mark.db
@pytest.mark.asyncio
async def test_get_rules_requires_auth(client):
    resp = await client.get("/v1/categories/rules")
    assert resp.status_code == 401


@pytest.mark.db
@pytest.mark.asyncio
async def test_post_rule_requires_auth(client):
    resp = await client.post(
        "/v1/categories/rules",
        json={
            "pattern": "", "pattern_type": "contains", "category": "Transfer",
            "subcategory": None, "merchant_clean": None, "priority": 999,
            "is_active": True,
        },
    )
    assert resp.status_code == 401


@pytest.mark.db
@pytest.mark.asyncio
async def test_patch_rule_requires_auth(client):
    resp = await client.patch(
        "/v1/categories/rules/00000000-0000-0000-0000-000000000000",
        json={"is_active": False},
    )
    assert resp.status_code == 401


@pytest.mark.db
@pytest.mark.asyncio
async def test_delete_rule_requires_auth(client):
    resp = await client.delete(
        "/v1/categories/rules/00000000-0000-0000-0000-000000000000",
    )
    assert resp.status_code == 401
