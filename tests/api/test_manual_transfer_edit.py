"""
Manual transfer create/edit consistency.

Pure helper tests run without a DB. The DB-backed cases at the bottom need
Postgres (TEST_DATABASE_URL); they exercise sibling mirroring, wallet deltas,
hash collision 409 and delete-after-edit.
"""

import hashlib
import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import select

from api.models.holdings import Holding
from api.models.persons import Person
from api.models.transactions import Transaction, TxnType
from api.repos.holdings import get_latest_valuations
from api.routes.v1.transactions import (
    build_transfer_description,
    create_manual_transaction,
    delete_manual_transaction,
    manual_single_hash,
    manual_transfer_leg_hash,
    strip_transfer_description_suffix,
    update_manual_transaction,
)
from api.schemas.transactions import TransactionCreate, TransactionUpdate


# ── pure helpers ──────────────────────────────────────────────────────────────

def test_manual_transfer_leg_hash_is_deterministic_and_account_scoped():
    ref = "manual_xfer:abc"
    a = uuid.uuid4()
    b = uuid.uuid4()
    assert manual_transfer_leg_hash(ref, a) == manual_transfer_leg_hash(ref, a)
    assert manual_transfer_leg_hash(ref, a) != manual_transfer_leg_hash(ref, b)
    assert manual_transfer_leg_hash(ref, a) != manual_transfer_leg_hash("manual_xfer:other", a)
    expected = hashlib.sha256(f"manual_xfer:abc|{a}".encode()).hexdigest()
    assert manual_transfer_leg_hash(ref, a) == expected
    # Accepts the bare uuid portion too (same digest).
    assert manual_transfer_leg_hash("abc", a) == expected


def test_manual_single_hash_matches_create_format_and_strips_description():
    acct = uuid.uuid4()
    d = date(2026, 4, 5)
    amt = Decimal("-123.45")
    expected = hashlib.sha256(f"manual|{acct}|{d}|{amt}|Coffee".encode()).hexdigest()
    assert manual_single_hash(acct, d, amt, "  Coffee  ") == expected
    assert manual_single_hash(acct, d, amt, "Tea") != expected


def test_transfer_description_builder_and_suffix_strip_roundtrip():
    desc = build_transfer_description("Move to savings", "HDFC", "Wallet")
    assert desc == "Move to savings (HDFC → Wallet)"
    assert strip_transfer_description_suffix(desc, "HDFC", "Wallet") == "Move to savings"
    # Unknown suffix leaves the text untouched.
    assert strip_transfer_description_suffix("Move", "A", "B") == "Move"


# ── DB-backed behaviour ───────────────────────────────────────────────────────

@pytest_asyncio.fixture
async def wallets(db_session):
    person = Person(id=uuid.uuid4(), name="Transfer Tester")
    db_session.add(person)
    w1 = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="wallet",
        nickname="Wallet A", currency="INR", is_asset=True, metadata_={},
    )
    w2 = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="wallet",
        nickname="Wallet B", currency="INR", is_asset=True, metadata_={},
    )
    w3 = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="wallet",
        nickname="Wallet C", currency="INR", is_asset=True, metadata_={},
    )
    db_session.add_all([w1, w2, w3])
    await db_session.commit()
    return person, w1, w2, w3


async def _make_transfer(db_session, person, w1, w2, amount="100.00", txn_date=date(2026, 4, 5)):
    txn = await create_manual_transaction(
        TransactionCreate(
            account_id=w1.id,
            counter_account_id=w2.id,
            txn_date=txn_date,
            amount=Decimal(amount),
            direction="debit",
            description="Move funds",
            notes="initial",
            merchant="Bank",
        ),
        db_session,
        person.id,
    )
    return txn


@pytest.mark.asyncio
async def test_patch_mirrors_fields_descriptions_and_hashes(db_session, wallets):
    person, w1, w2, _ = wallets
    txn = await _make_transfer(db_session, person, w1, w2)
    legs = (
        await db_session.execute(
            select(Transaction).where(Transaction.person_id == person.id, Transaction.txn_ref == txn.txn_ref)
        )
    ).scalars().all()
    assert len(legs) == 2
    sibling = next(leg for leg in legs if leg.id != txn.id)

    updated = await update_manual_transaction(
        txn.id,
        TransactionUpdate(
            amount=Decimal("250.00"),
            txn_date=date(2026, 4, 7),
            notes="updated note",
            merchant="Bank2",
            description="Rent move",
        ),
        db_session,
        person.id,
    )
    await db_session.refresh(sibling)

    assert updated.amount == Decimal("-250.0000")
    assert sibling.amount == Decimal("250.0000")
    assert sibling.txn_date == date(2026, 4, 7)
    assert sibling.notes == "updated note"
    assert sibling.merchant_clean == "Bank2"
    assert updated.description_raw == "Rent move"
    assert sibling.description_raw == "Rent move (Wallet A → Wallet B)"
    assert updated.txn_type == TxnType.transfer
    assert sibling.txn_type == TxnType.transfer
    assert updated.user_category == "Transfer"
    assert sibling.user_category == "Transfer"
    assert updated.source_row_hash == manual_transfer_leg_hash(txn.txn_ref, w1.id)
    assert sibling.source_row_hash == manual_transfer_leg_hash(txn.txn_ref, w2.id)


@pytest.mark.asyncio
async def test_patch_rejects_sibling_account_type_and_category_changes(db_session, wallets):
    person, w1, w2, w3 = wallets
    txn = await _make_transfer(db_session, person, w1, w2)

    with pytest.raises(HTTPException) as exc:
        await update_manual_transaction(
            txn.id, TransactionUpdate(account_id=w2.id), db_session, person.id
        )
    assert exc.value.status_code == 422

    with pytest.raises(HTTPException) as exc:
        await update_manual_transaction(
            txn.id, TransactionUpdate(txn_type=TxnType.standard), db_session, person.id
        )
    assert exc.value.status_code == 422

    with pytest.raises(HTTPException) as exc:
        await update_manual_transaction(
            txn.id, TransactionUpdate(category="Food & Dining"), db_session, person.id
        )
    assert exc.value.status_code == 422

    # Non-sibling account change is allowed and re-points the wallet deltas.
    updated = await update_manual_transaction(
        txn.id, TransactionUpdate(account_id=w3.id), db_session, person.id
    )
    assert updated.account_id == w3.id


@pytest.mark.asyncio
async def test_patch_wallet_balance_reverses_old_and_applies_new(db_session, wallets):
    person, w1, w2, _ = wallets
    txn = await _make_transfer(db_session, person, w1, w2)

    await update_manual_transaction(
        txn.id,
        TransactionUpdate(amount=Decimal("250.00"), txn_date=date(2026, 4, 8)),
        db_session,
        person.id,
    )

    snaps = await get_latest_valuations(db_session, [w1.id, w2.id])
    assert snaps[w1.id].value == Decimal("-250.0000")
    assert snaps[w2.id].value == Decimal("250.0000")


@pytest.mark.asyncio
async def test_patch_hash_collision_returns_409(db_session, wallets):
    person, w1, w2, w3 = wallets
    txn = await _make_transfer(db_session, person, w1, w2)
    # Simulate an existing transaction already occupying the destination hash.
    db_session.add(Transaction(
        id=uuid.uuid4(), account_id=w3.id, person_id=person.id,
        txn_date=date(2026, 4, 5), amount=Decimal("-1.00"),
        description_raw="collision", txn_type=TxnType.standard,
        source="statement",
        source_row_hash=manual_transfer_leg_hash(txn.txn_ref, w3.id),
    ))
    await db_session.commit()

    with pytest.raises(HTTPException) as exc:
        await update_manual_transaction(
            txn.id, TransactionUpdate(account_id=w3.id), db_session, person.id
        )
    assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_delete_after_edit_removes_both_legs(db_session, wallets):
    person, w1, w2, _ = wallets
    txn = await _make_transfer(db_session, person, w1, w2)
    await update_manual_transaction(
        txn.id,
        TransactionUpdate(amount=Decimal("175.00"), notes="edited"),
        db_session,
        person.id,
    )
    result = await delete_manual_transaction(txn.id, db_session, person.id)
    assert result["deleted"] == 2
    remaining = (
        await db_session.execute(select(Transaction).where(Transaction.person_id == person.id))
    ).scalars().all()
    assert remaining == []
