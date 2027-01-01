from datetime import date
from uuid import uuid4

import pytest
from fastapi import HTTPException

from api.models.transactions import Merchant, TxnType
from api.routes.v1 import merchants, transactions
from api.schemas import merchants as schemas
from api.schemas.transactions import BulkUpdateRequest, TransactionCreate
from tests.api.test_txn_feature_complete import _person_accounts, _txn

pytestmark = pytest.mark.asyncio


def entry(person, account, label):
    return _txn(account=account, person=person, txn_date=date.today(), amount="-10",
                desc="Original payment", merchant=label)


async def test_preview_and_confirm_only_selected_owned_rows(db_session):
    db = db_session
    owner, account, _ = await _person_accounts(db)
    other, second, _ = await _person_accounts(db)
    a, b = entry(owner, account, " Corner  SHOP "), entry(owner, account, "Corner")
    a.txn_ref = "BANK-REF"
    a.user_category = "Travel"
    foreign = entry(other, second, "Corner")
    db.add_all([a, b, foreign, entry(owner, account, "Cornerstone")])
    m = await merchants.create_merchant(schemas.MerchantCreate(
        canonical_name="Corner", aliases=["corner shop"], default_category="Food"), db, owner.id)
    assert a.merchant_id is None and b.merchant_id is None
    preview = await merchants.preview_matches(m.id, db, owner.id)
    assert preview.total == 2 and {t.id for t in preview.items} == {a.id, b.id}
    assert a.merchant_id is None
    with pytest.raises(HTTPException) as exc:
        await merchants.apply_matches(m.id, schemas.MerchantSelection(ids=[a.id, foreign.id]), db, owner.id)
    assert exc.value.status_code == 409 and a.merchant_id is None
    with pytest.raises(HTTPException) as exc:
        await merchants.preview_matches(m.id, db, other.id)
    assert exc.value.status_code == 404
    await merchants.apply_matches(m.id, schemas.MerchantSelection(ids=[a.id]), db, owner.id)
    assert a.merchant_id == m.id and a.merchant_clean == "Corner"
    assert (a.user_category, a.txn_ref, a.description_raw) == ("Travel", "BANK-REF", "Original payment")
    assert b.merchant_id is None and foreign.merchant_id is None
    await merchants.update_merchant(m.id, schemas.MerchantUpdate(canonical_name="Store"), db, owner.id)
    assert a.merchant_clean == "Corner"
    assert (await merchants.preview_matches(m.id, db, owner.id)).total == 2
    b.merchant_clean = "Different"
    await db.commit()
    with pytest.raises(HTTPException) as exc:
        await merchants.apply_matches(m.id, schemas.MerchantSelection(ids=[a.id, b.id]), db, owner.id)
    assert exc.value.status_code == 409 and a.merchant_clean == "Corner"
    await merchants.apply_matches(m.id, schemas.MerchantSelection(ids=[a.id]), db, owner.id)
    assert a.merchant_clean == "Store"
    await merchants.delete_merchant(m.id, db, owner.id)
    await db.refresh(a)
    assert a.merchant_id is None and a.merchant_clean == "Store"


async def test_match_new_private_before_shared_ambiguity_and_bulk(db_session):
    db = db_session
    owner, account, _ = await _person_accounts(db)
    db.add(Merchant(id=uuid4(), canonical_name="Cafe", default_category="Shared"))
    m = await merchants.create_merchant(schemas.MerchantCreate(
        canonical_name="Local", aliases=["Cafe", "Duplicate"], default_category="Food"), db, owner.id)
    await merchants.create_merchant(schemas.MerchantCreate(
        canonical_name="Other", aliases=["Duplicate"]), db, owner.id)
    t = await transactions.create_manual_transaction(TransactionCreate(
        account_id=account.id, txn_date=date.today(), amount=10, description="Cafe"), db, owner.id)
    assert (t.merchant_id, t.merchant_clean, t.category) == (m.id, "Local", "Food")
    await transactions.bulk_update_transactions(BulkUpdateRequest(ids=[t.id], merchant="Duplicate"), db, owner.id)
    assert t.merchant_id is None and t.merchant_clean == "Duplicate"
    await transactions.bulk_update_transactions(BulkUpdateRequest(ids=[t.id], merchant="Local"), db, owner.id)
    assert t.merchant_id == m.id
    await transactions.bulk_update_transactions(BulkUpdateRequest(ids=[t.id], merchant=""), db, owner.id)
    assert t.merchant_id is None and not t.merchant_clean


async def test_match_preserves_classifications_and_explicit_overrides(db_session):
    from api.services.merchant_matching import match_new_transactions

    db = db_session
    owner, account, _ = await _person_accounts(db)
    m = await merchants.create_merchant(schemas.MerchantCreate(
        canonical_name="Cafe", default_category="Food"), db, owner.id)
    rows = [entry(owner, account, "Cafe") for _ in range(5)]
    rows[0].category = "Rule"
    rows[1].nature = "custody"
    rows[2].txn_type = TxnType.transfer
    rows[3].user_category = "Manual"
    rows[4].needs_review = True
    await match_new_transactions(db, owner.id, rows)
    assert all(t.merchant_id == m.id for t in rows)
    assert [t.category for t in rows] == ["Rule", None, None, None, "Food"]
    assert rows[3].user_category == "Manual" and not rows[4].needs_review


async def test_merchant_match_key_follows_clean_or_description(db_session):
    db = db_session
    owner, account, _ = await _person_accounts(db)
    spaced = entry(owner, account, " Corner  SHOP ")
    blank = entry(owner, account, None)
    blank.description_raw = "  UPI   CORNER  "
    db.add_all([spaced, blank])
    await db.commit()
    await db.refresh(spaced)
    await db.refresh(blank)
    assert spaced.merchant_match_key == "corner shop"
    assert blank.merchant_match_key == "upi corner"
    m = await merchants.create_merchant(schemas.MerchantCreate(
        canonical_name="Corner", aliases=["corner shop"]), db, owner.id)
    preview = await merchants.preview_matches(m.id, db, owner.id)
    assert preview.total == 1 and preview.items[0].id == spaced.id
    spaced.merchant_clean = "Different"
    await db.commit()
    await db.refresh(spaced)
    assert spaced.merchant_match_key == "different"
