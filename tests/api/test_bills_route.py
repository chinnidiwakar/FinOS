"""
Regression guard: PATCH /v1/bills/{id} (mark paid / dismiss) and POST /v1/bills
(create, including the conflict-update path) must actually succeed through the
real HTTP route, not just at the repo-function layer.

Found live (2026-07-26) while manually verifying the /bills page in a browser:
every real click of "Paid" or "Dismiss" 500'd. Root cause: `bills.updated_at`
has `onupdate=func.now()`, so the UPDATE these routes just committed marks it
expired; `_to_read()` then reads `bill.updated_at` as a plain sync attribute
access, which crashes with `MissingGreenlet` outside an explicit async
`db.refresh()` — no existing test caught this because every other bills test
calls `mark_paid`/`dismiss`/`upsert_bill` directly, never through the actual
route, so `_to_read()` was never exercised post-commit in a real request.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from api.core.deps import get_person_id
from api.main import app
from api.models.holdings import Holding
from api.models.persons import Person
from api.repos.bills import upsert_bill

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def person(db_session):
    p = Person(id=uuid.uuid4(), name="Test")
    db_session.add(p)
    await db_session.commit()
    app.dependency_overrides[get_person_id] = lambda: p.id
    yield p
    app.dependency_overrides.pop(get_person_id, None)


async def test_patch_mark_paid_succeeds_through_the_real_route(client, db_session, person):
    bill = await upsert_bill(
        db_session, person_id=person.id, kind="utility", biller="BESCOM",
        due_date=date(2026, 8, 1), amount_due=Decimal("1499.00"), source="manual",
    )
    resp = await client.patch(f"/v1/bills/{bill.id}", json={"status": "paid"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "paid"
    assert body["paid_via"] == "manual"


async def test_patch_dismiss_succeeds_through_the_real_route(client, db_session, person):
    bill = await upsert_bill(
        db_session, person_id=person.id, kind="utility", biller="BESCOM",
        due_date=date(2026, 8, 1), amount_due=Decimal("1499.00"), source="manual",
    )
    resp = await client.patch(f"/v1/bills/{bill.id}", json={"status": "dismissed"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "dismissed"


async def test_patch_reopen_paid_bill_succeeds_through_the_real_route(client, db_session, person):
    bill = await upsert_bill(
        db_session, person_id=person.id, kind="utility", biller="BESCOM",
        due_date=date(2026, 8, 1), amount_due=Decimal("1499.00"), source="manual",
    )
    paid = await client.patch(f"/v1/bills/{bill.id}", json={"status": "paid"})
    assert paid.status_code == 200
    assert paid.json()["status"] == "paid"

    reopened = await client.patch(f"/v1/bills/{bill.id}", json={"status": "open"})
    assert reopened.status_code == 200
    body = reopened.json()
    assert body["status"] == "open"
    assert body["paid_at"] is None
    assert body["paid_txn_id"] is None
    assert body["paid_via"] is None


async def test_post_create_bill_succeeds_through_the_real_route(client, person):
    resp = await client.post(
        "/v1/bills",
        json={
            "kind": "utility", "category": "electricity", "biller": "BESCOM",
            "amount_due": "1499.00", "due_date": "2026-08-01",
        },
    )
    assert resp.status_code == 201
    assert resp.json()["category"] == "electricity"


async def test_post_create_bill_conflict_update_path_succeeds(client, person):
    """upsert_bill's conflict branch (same person/kind/biller/due_date) is an
    UPDATE, not an INSERT — the same onupdate-expiry hazard applies there."""
    payload = {
        "kind": "utility", "category": "electricity", "biller": "BESCOM",
        "amount_due": "1499.00", "due_date": "2026-08-01",
    }
    first = await client.post("/v1/bills", json=payload)
    assert first.status_code == 201

    payload["amount_due"] = "1600.00"
    second = await client.post("/v1/bills", json=payload)
    assert second.status_code == 201
    assert second.json()["amount_due"] == "1600.0000"
    assert second.json()["id"] == first.json()["id"]


async def test_holding_account_id_included_bill_settles_via_bank_transaction_label(client, db_session, person):
    """Sanity check that a bill created with an account_id still round-trips
    cleanly through the same routes (account_id touches a FK column, another
    plausible spot for the same class of bug)."""
    holding = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="credit_card",
        nickname="Axis Neo", institution="Axis", currency="INR",
        is_asset=False, metadata_={"last4": "1234"},
    )
    db_session.add(holding)
    await db_session.commit()

    resp = await client.post(
        "/v1/bills",
        json={
            "kind": "cc_statement", "category": "credit_card", "biller": "Axis Neo",
            "amount_due": "500.00", "due_date": "2026-08-01", "account_id": str(holding.id),
        },
    )
    assert resp.status_code == 201
    bill_id = resp.json()["id"]

    patched = await client.patch(f"/v1/bills/{bill_id}", json={"status": "paid"})
    assert patched.status_code == 200
    assert patched.json()["paid_via"] == "manual"
