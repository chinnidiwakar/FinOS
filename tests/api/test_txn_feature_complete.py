"""Sure-parity transaction APIs that were previously partial on FinOS."""

from __future__ import annotations

import hashlib
import uuid
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException

from api.models.holdings import Holding
from api.models.persons import Person
from api.models.transactions import CategoryRule, Transaction, TxnType
from api.routes.v1.transactions import get_transactions
from api.services.categorization import apply_rules_to_txn, rule_covers

pytestmark = pytest.mark.asyncio


def _hash(*parts) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()


async def _person_accounts(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    savings = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Savings", institution="HDFC", currency="INR",
        is_asset=True, metadata_={"account_number": "1111"},
    )
    card = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="credit_card",
        nickname="Card", institution="HDFC", currency="INR",
        is_asset=False, metadata_={"last4": "2222"},
    )
    db_session.add_all([savings, card])
    await db_session.commit()
    return person, savings, card


def _txn(*, account, person, txn_date, amount, desc, merchant=None, txn_type=TxnType.standard, source="statement"):
    return Transaction(
        id=uuid.uuid4(),
        account_id=account.id,
        person_id=person.id,
        txn_date=txn_date,
        amount=Decimal(amount),
        txn_type=txn_type,
        description_raw=desc,
        merchant_clean=merchant,
        source_row_hash=_hash(account.id, txn_date, amount, desc, uuid.uuid4()),
        source=source,
        confidence="confirmed",
        is_pending=False,
    )


async def test_ledger_filters_type_amount_merchant_and_search_fields(db_session):
    person, savings, _card = await _person_accounts(db_session)
    db_session.add_all([
        _txn(account=savings, person=person, txn_date=date(2026, 12, 1), amount="-250.00",
             desc="UPI SWIGGY BANGALORE", merchant="Swiggy"),
        _txn(account=savings, person=person, txn_date=date(2026, 12, 2), amount="-80.00",
             desc="UPI CHAI POINT", merchant="Chai Point"),
        _txn(account=savings, person=person, txn_date=date(2026, 12, 3), amount="-1200.00",
             desc="NEFT RENT", merchant="Landlord", txn_type=TxnType.transfer),
        _txn(account=savings, person=person, txn_date=date(2026, 12, 4), amount="50000.00",
             desc="SALARY CREDIT", merchant="Employer"),
    ])
    await db_session.commit()

    by_type = await get_transactions(
        db=db_session, person_id=person.id, txn_type="transfer",
        page=1, page_size=50,
    )
    assert by_type.total == 1
    assert by_type.items[0].description_raw == "NEFT RENT"

    by_amount = await get_transactions(
        db=db_session, person_id=person.id,
        amount_min=Decimal("100"), amount_max=Decimal("300"),
        page=1, page_size=50,
    )
    assert {t.description_raw for t in by_amount.items} == {"UPI SWIGGY BANGALORE"}

    by_merchant = await get_transactions(
        db=db_session, person_id=person.id, merchant="swig",
        page=1, page_size=50,
    )
    assert by_merchant.total == 1

    by_search = await get_transactions(
        db=db_session, person_id=person.id, search="Chai Point",
        page=1, page_size=50,
    )
    assert by_search.total == 1
    assert by_search.items[0].merchant_clean == "Chai Point"


async def test_bulk_update_and_manual_delete(db_session):
    from api.routes.v1.transactions import bulk_delete_transactions, bulk_update_transactions
    from api.schemas.transactions import BulkDeleteRequest, BulkUpdateRequest

    person, savings, _card = await _person_accounts(db_session)
    a = _txn(account=savings, person=person, txn_date=date(2026, 12, 1), amount="-10.00", desc="A")
    b = _txn(account=savings, person=person, txn_date=date(2026, 12, 2), amount="-20.00", desc="B")
    manual = _txn(
        account=savings, person=person, txn_date=date(2026, 12, 3), amount="-30.00",
        desc="Manual cash", source="manual",
    )
    db_session.add_all([a, b, manual])
    await db_session.commit()

    updated = await bulk_update_transactions(
        BulkUpdateRequest(ids=[a.id, b.id], user_category="Groceries", notes="weekly"),
        db_session, person.id,
    )
    assert updated["updated"] == 2
    await db_session.refresh(a)
    await db_session.refresh(b)
    assert a.user_category == "Groceries"
    assert b.notes == "weekly"

    deleted = await bulk_delete_transactions(
        BulkDeleteRequest(ids=[manual.id]), db_session, person.id,
    )
    assert deleted["deleted"] == 1

    with pytest.raises(HTTPException) as exc:
        await bulk_delete_transactions(BulkDeleteRequest(ids=[a.id]), db_session, person.id)
    assert exc.value.status_code == 400


async def test_link_existing_transfers(db_session):
    from api.routes.v1.transactions import link_transfer
    from api.schemas.transactions import LinkTransferRequest

    person, savings, card = await _person_accounts(db_session)
    debit = _txn(account=savings, person=person, txn_date=date(2026, 12, 5), amount="-5000.00", desc="Card payment")
    credit = _txn(account=card, person=person, txn_date=date(2026, 12, 5), amount="5000.00", desc="Payment received")
    db_session.add_all([debit, credit])
    await db_session.commit()

    debit.txn_ref = "UPI123"
    credit.txn_ref = "UPI123"
    await db_session.commit()

    from api.routes.v1.transactions import transfer_candidates, unlink_transfer
    from api.schemas.transactions import UnlinkTransferRequest

    candidates = await transfer_candidates(debit.id, db_session, person.id)
    assert any(c.id == credit.id for c in candidates)

    linked = await link_transfer(
        LinkTransferRequest(txn_id=debit.id, counter_txn_id=credit.id),
        db_session, person.id,
    )
    assert linked.txn_type == TxnType.transfer
    await db_session.refresh(credit)
    await db_session.refresh(debit)
    assert credit.txn_type == TxnType.transfer
    assert debit.transfer_pair_id == credit.transfer_pair_id
    assert debit.transfer_pair_id is not None
    assert debit.txn_ref == "UPI123"
    assert credit.txn_ref == "UPI123"

    unlinked = await unlink_transfer(UnlinkTransferRequest(txn_id=debit.id), db_session, person.id)
    assert unlinked.transfer_pair_id is None
    await db_session.refresh(credit)
    assert credit.transfer_pair_id is None


async def test_custom_categories_and_merchants_and_tag_rename(db_session):
    from api.routes.v1.categories import create_custom_category, list_custom_categories
    from api.routes.v1.merchants import create_merchant, list_merchants
    from api.routes.v1.tags import TagCreate, TagUpdate, create_tag, update_tag
    from api.schemas.categories import CustomCategoryCreate
    from api.schemas.merchants import MerchantCreate

    person, _savings, _card = await _person_accounts(db_session)

    created = await create_custom_category(CustomCategoryCreate(name="Pet Care"), db_session, person.id)
    assert created.name == "Pet Care"
    listed = await list_custom_categories(db_session, person.id)
    assert any(c.name == "Pet Care" for c in listed)

    merchant = await create_merchant(
        MerchantCreate(canonical_name="Blue Tokai", default_category="Food & Dining", aliases=["BLUE TOKAI"]),
        db_session, person.id,
    )
    merchants = await list_merchants(db_session, person.id)
    assert any(m.canonical_name == "Blue Tokai" for m in merchants)
    assert merchant.default_category == "Food & Dining"
    assert merchant.person_id == person.id

    other = Person(id=uuid.uuid4(), name="Other")
    db_session.add(other)
    await db_session.commit()
    other_merchants = await list_merchants(db_session, other.id)
    assert all(m.canonical_name != "Blue Tokai" for m in other_merchants)

    from api.routes.v1.categories import rename_custom_category
    from api.schemas.categories import CustomCategoryUpdate
    renamed = await rename_custom_category(
        created.id, CustomCategoryUpdate(name="Pets"), db_session, person.id,
    )
    assert renamed.name == "Pets"

    tag = await create_tag(TagCreate(name="trip", color="blue"), db_session, person.id)
    renamed = await update_tag(tag.id, TagUpdate(name="goa", color="teal"), db_session, person.id)
    assert renamed.name == "goa"
    assert renamed.color == "teal"


async def test_amount_rules_match_and_apply_on_create_window(db_session):
    from api.services.categorization import apply_rules

    person, savings, _card = await _person_accounts(db_session)
    small = _txn(account=savings, person=person, txn_date=date(2026, 11, 1), amount="-40.00", desc="UPI SNACK")
    large = _txn(account=savings, person=person, txn_date=date(2026, 12, 1), amount="-400.00", desc="UPI SNACK")
    db_session.add_all([small, large])
    await db_session.commit()

    rule = CategoryRule(
        id=uuid.uuid4(), person_id=person.id, source="user",
        pattern="snack", pattern_type="contains", category="Food & Dining",
        amount_min=Decimal("100"), amount_max=Decimal("500"),
        priority=10, is_active=True,
    )
    assert rule_covers(rule, "UPI SNACK", Decimal("-400.00")) is True
    assert rule_covers(rule, "UPI SNACK", Decimal("-40.00")) is False

    db_session.add(rule)
    await db_session.commit()
    updated = await apply_rules(db_session, person.id, from_date=date(2026, 12, 1), to_date=date(2026, 12, 31))
    assert updated >= 1
    await db_session.refresh(large)
    await db_session.refresh(small)
    assert large.category == "Food & Dining"
    assert small.category is None

    unmatched = _txn(account=savings, person=person, txn_date=date(2026, 12, 10), amount="-150.00", desc="UPI SNACK stall")
    db_session.add(unmatched)
    await db_session.commit()
    await apply_rules_to_txn(db_session, unmatched.id, person.id)
    await db_session.refresh(unmatched)
    assert unmatched.category == "Food & Dining"


async def test_csv_import_preview_parse_and_commit(db_session):
    from api.services.csv_import import commit_import, parse_import, preview_csv

    person, savings, _card = await _person_accounts(db_session)
    csv_text = (
        "Date,Narration,Amount\n"
        "01/12/2026,SWIGGY ORDER,-321.50\n"
        "02/12/2026,SALARY,80000\n"
    )
    preview = preview_csv(csv_text)
    assert preview["suggested_mapping"]["date"] == "Date"
    assert preview["suggested_mapping"]["description"] == "Narration"
    assert preview["suggested_mapping"]["amount"] == "Amount"
    assert preview["date_format"] == "DD/MM/YYYY"

    with pytest.raises(ValueError):
        parse_import(csv_text, mapping={"date": "Date"}, date_format="DD/MM/YYYY")

    parsed = parse_import(
        csv_text,
        mapping=preview["suggested_mapping"],
        date_format=preview["date_format"],
        amount_mode="signed",
    )
    assert len(parsed["rows"]) == 2
    parsed["rows"][0]["description"] = "Swiggy dinner"

    result = await commit_import(
        db_session, person.id, savings.id, parsed["rows"],
    )
    assert result["inserted"] == 2
    listed = await get_transactions(db=db_session, person_id=person.id, page=1, page_size=50)
    descs = {t.description_raw for t in listed.items}
    assert "Swiggy dinner" in descs
