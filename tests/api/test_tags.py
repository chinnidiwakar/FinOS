"""Tags: accurate counts, color validation, and tags on TransactionRead."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException

from api.models.holdings import Holding
from api.models.persons import Person
from api.models.planning import TransactionTag
from api.models.transactions import Transaction, TxnType
from api.routes.v1 import transactions as txn_routes
from api.routes.v1.tags import (
    TagCreate,
    TagUpdate,
    create_tag,
    delete_tag,
    get_transaction_tags,
    list_tags,
    normalize_tag_color,
    set_transaction_tags,
    SetTransactionTagsRequest,
    update_tag,
)

pytestmark = pytest.mark.asyncio


async def _person_txns(db_session):
    person = Person(id=uuid.uuid4(), name="Tag User")
    db_session.add(person)
    savings = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Savings", institution="HDFC Bank", currency="INR",
        is_asset=True, metadata_={"account_number": "1234"},
    )
    db_session.add(savings)
    await db_session.commit()
    txns = []
    for i in range(2):
        t = Transaction(
            id=uuid.uuid4(), person_id=person.id, account_id=savings.id,
            txn_date=date(2026, 12, 1 + i), amount=Decimal("-100.00"),
            txn_type=TxnType.standard, description_raw=f"TXN {i}",
            source="manual", source_row_hash=str(uuid.uuid4()),
        )
        db_session.add(t)
        txns.append(t)
    await db_session.commit()
    return person, txns


def test_normalize_tag_color_accepts_hex_and_tokens():
    assert normalize_tag_color("#3B82F6") == "#3b82f6"
    assert normalize_tag_color("3b82f6") == "#3b82f6"
    assert normalize_tag_color("blue") == "blue"
    assert normalize_tag_color("  ") is None
    assert normalize_tag_color(None) is None


def test_normalize_tag_color_rejects_bad_values():
    with pytest.raises(HTTPException) as exc:
        normalize_tag_color("javascript:alert(1)")
    assert exc.value.status_code == 422
    with pytest.raises(HTTPException):
        normalize_tag_color("#12345")  # not 6 hex digits


async def test_create_tag_normalizes_color_and_rejects_bad(db_session):
    person = Person(id=uuid.uuid4(), name="Color User")
    db_session.add(person)
    await db_session.commit()
    tag = await create_tag(TagCreate(name="#Trip", color="#3B82F6"), db_session, person.id)
    assert tag.name == "Trip"
    assert tag.color == "#3b82f6"
    with pytest.raises(HTTPException) as exc:
        await create_tag(TagCreate(name="bad", color="not a color!"), db_session, person.id)
    assert exc.value.status_code == 422


async def test_tag_counts_populated_on_all_tag_endpoints(db_session):
    person, txns = await _person_txns(db_session)
    tag = await create_tag(TagCreate(name="travel", color="#22c55e"), db_session, person.id)
    other = await create_tag(TagCreate(name="work"), db_session, person.id)

    await set_transaction_tags(
        txns[0].id, SetTransactionTagsRequest(tag_ids=[tag.id, other.id]), db_session, person.id,
    )
    assigned = await set_transaction_tags(
        txns[1].id, SetTransactionTagsRequest(tag_ids=[tag.id]), db_session, person.id,
    )
    assert {t.name for t in assigned} == {"travel"}
    assert assigned[0].txn_count == 2  # travel is on both txns

    listed = await list_tags(db_session, person.id)
    by_name = {t.name: t for t in listed}
    assert by_name["travel"].txn_count == 2
    assert by_name["work"].txn_count == 1

    renamed = await update_tag(tag.id, TagUpdate(color="#ef4444"), db_session, person.id)
    assert renamed.color == "#ef4444"
    assert renamed.txn_count == 2

    per_txn = await get_transaction_tags(txns[0].id, db_session, person.id)
    assert {t.name: t.txn_count for t in per_txn} == {"travel": 2, "work": 1}


async def test_update_tag_can_clear_color_with_explicit_null(db_session):
    person = Person(id=uuid.uuid4(), name="Clear User")
    db_session.add(person)
    await db_session.commit()
    tag = await create_tag(TagCreate(name="x", color="blue"), db_session, person.id)
    cleared = await update_tag(tag.id, TagUpdate(color=None), db_session, person.id)
    assert cleared.color is None


async def test_transaction_read_includes_tags_and_delete_removes_links(db_session):
    person, txns = await _person_txns(db_session)
    tag = await create_tag(TagCreate(name="food", color="orange"), db_session, person.id)
    await set_transaction_tags(
        txns[0].id, SetTransactionTagsRequest(tag_ids=[tag.id]), db_session, person.id,
    )
    reads = await txn_routes._txn_reads(db_session, txns)
    first = next(r for r in reads if r.id == txns[0].id)
    second = next(r for r in reads if r.id == txns[1].id)
    assert [t.name for t in first.tags] == ["food"]
    assert [t.name for t in second.tags] == []
    assert first.tags[0].color == "orange"

    await delete_tag(tag.id, db_session, person.id)
    rows = (await db_session.execute(
        TransactionTag.__table__.select().where(TransactionTag.tag_id == tag.id)
    )).all()
    assert rows == []
