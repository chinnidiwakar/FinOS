"""Transfer auto-matching: suggestions, rejection memory and confirm/link behaviour."""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from api.models.holdings import Holding
from api.models.persons import Person
from api.models.transactions import Transaction, TxnType
from api.routes.v1.transactions import unlink_transfer
from api.routes.v1.transfer_matches import (
    confirm_transfer_match_route,
    list_transfer_matches,
    reject_transfer_match_route,
)
from api.schemas.transactions import UnlinkTransferRequest
from api.schemas.transfer_matches import (
    ConfirmTransferMatchRequest,
    RejectTransferMatchRequest,
)
from api.services.transfer_matching import (
    amount_tolerance,
    score_pair,
)


def test_amount_tolerance_and_small_diffs():
    assert amount_tolerance(Decimal("100"), Decimal("100")) == Decimal("1")
    assert amount_tolerance(Decimal("-5000"), Decimal("5000")) == Decimal("25.00")
    assert abs(Decimal("5000.40") - Decimal("5000")) <= amount_tolerance(Decimal("5000"), Decimal("5000.40"))


def test_score_pair_requires_exact_or_corroborated_tolerance():
    person_id = uuid.uuid4()
    savings_id = uuid.uuid4()
    card_id = uuid.uuid4()
    accounts = {
        savings_id: Holding(id=savings_id, person_id=person_id, holding_type="savings_account",
                            nickname="Axis Savings", institution="Axis", currency="INR",
                            is_asset=True, metadata_={"last4": "4821"}),
        card_id: Holding(id=card_id, person_id=person_id, holding_type="credit_card",
                         nickname="Regalia", institution="HDFC", currency="INR",
                         is_asset=False, metadata_={"last4": "6520"}),
    }

    def txn(account_id, amount, desc, *, day=5, ref=None, ttype=TxnType.standard):
        return Transaction(
            id=uuid.uuid4(), account_id=account_id, person_id=person_id,
            txn_date=date(2026, 12, day), amount=Decimal(amount),
            description_raw=desc, txn_type=ttype, source="statement",
            source_row_hash=str(uuid.uuid4()), txn_ref=ref,
            nature=None, counterparty_id=None, is_pending=False,
            transfer_pair_id=None, category=None, user_category=None,
            merchant_clean=None,
        )

    # Exact amount, no other signals → medium suggestion.
    debit = txn(savings_id, "-5000", "CRED CC PAYMENT")
    credit = txn(card_id, "5000", "Payment received", day=6)
    scored = score_pair(debit, credit, accounts)
    assert scored is not None
    assert scored[0] == "medium"
    assert scored[1].startswith("Exact amount")
    assert scored[2] == Decimal("0.00")
    assert scored[3] == 1

    # Same ref → high confidence.
    debit_ref = txn(savings_id, "-777", "UPI/P2A/1", ref="UPI-ABC")
    credit_ref = txn(card_id, "777", "UPI/P2A/1", ref="UPI-ABC")
    assert score_pair(debit_ref, credit_ref, accounts)[0] == "high"

    # Conflicting refs → dropped.
    assert score_pair(txn(savings_id, "-777", "x", ref="UPI-A"),
                      txn(card_id, "777", "x", ref="UPI-B"), accounts) is None

    # Amount tolerance with shared merchant token → medium.
    tol_debit = txn(savings_id, "-1200", "Moonlight Cafe outing")
    tol_credit = txn(card_id, "1200.40", "Moonlight settlement")
    tol_scored = score_pair(tol_debit, tol_credit, accounts)
    assert tol_scored is not None and tol_scored[0] == "medium"
    assert "Matching merchant text" in tol_scored[1]

    # Tolerance-only pairing with no corroborating signal is too weak.
    assert score_pair(txn(savings_id, "-100", "ATM Withdrawal"),
                      txn(card_id, "100.50", "Cash deposit"), accounts) is None

    # Same account never pairs.
    assert score_pair(debit, txn(savings_id, "5000", "Payment received"), accounts) is None

    # Window: > 7 days apart → dropped.
    assert score_pair(debit, txn(card_id, "5000", "Payment received", day=20), accounts) is None


def _txn(person, holding, **kw):
    base = dict(
        id=uuid.uuid4(), account_id=holding.id, person_id=person.id,
        txn_date=date(2027, 1, 4), amount=Decimal("-5000.00"),
        description_raw="CRED CC PAYMENT", txn_type=TxnType.standard,
        source="statement", source_row_hash=str(uuid.uuid4()),
    )
    base.update(kw)
    return Transaction(**base)


async def _person_accounts(db_session):
    person = Person(id=uuid.uuid4(), name="Transfer Tester")
    db_session.add(person)
    savings = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Axis Savings", institution="Axis", currency="INR",
        is_asset=True, metadata_={"last4": "4821"},
    )
    card = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="credit_card",
        nickname="Regalia Gold", institution="HDFC Bank", currency="INR",
        is_asset=False, metadata_={"last4": "6520"},
    )
    db_session.add_all([savings, card])
    await db_session.commit()
    return person, savings, card


async def test_suggest_reject_and_confirm_transfer_match(db_session):
    person, savings, card = await _person_accounts(db_session)
    debit = _txn(person, savings, amount=Decimal("-5000"), description_raw="CRED CC PAYMENT")
    credit = _txn(
        person, card, amount=Decimal("5000"), txn_date=date(2027, 1, 5),
        description_raw="Payment received",
    )
    db_session.add_all([debit, credit])
    await db_session.commit()

    matches = await list_transfer_matches(db_session, person.id)
    assert len(matches) == 1
    match = matches[0]
    assert match.debit.id == debit.id and match.credit.id == credit.id
    assert match.confidence == "medium"
    assert match.suggested_kind == "cc_payment"
    assert match.debit.account_label == "Axis Savings ••4821"
    assert match.credit.account_label == "Regalia Gold ••6520"

    # Reject → suggestion disappears (memory).
    responded = await reject_transfer_match_route(
        RejectTransferMatchRequest(txn_a_id=debit.id, txn_b_id=credit.id),
        db_session, person.id,
    )
    assert responded == {"ok": True}
    assert await list_transfer_matches(db_session, person.id) == []

    # Confirming still works (user changed their mind) and applies the kind.
    confirmed = await confirm_transfer_match_route(
        ConfirmTransferMatchRequest(debit_id=debit.id, credit_id=credit.id, kind="cc_payment"),
        db_session, person.id,
    )
    assert confirmed.ok and confirmed.transfer_pair_id is not None
    await db_session.refresh(debit)
    await db_session.refresh(credit)
    assert debit.transfer_pair_id == credit.transfer_pair_id == confirmed.transfer_pair_id
    assert debit.txn_type == TxnType.cc_payment
    assert credit.txn_type == TxnType.cc_payment
    assert debit.user_category == "Credit Card Payment"
    assert credit.user_category == "Credit Card Payment"
    assert debit.needs_review is False and credit.needs_review is False

    # Paired rows are no longer suggested.
    assert await list_transfer_matches(db_session, person.id) == []

    # Unlink clears the pair while the kind's category keeps the txn_type.
    await unlink_transfer(UnlinkTransferRequest(txn_id=debit.id), db_session, person.id)
    await db_session.refresh(debit)
    await db_session.refresh(credit)
    assert debit.transfer_pair_id is None and credit.transfer_pair_id is None
    assert debit.txn_type == TxnType.cc_payment


async def test_confirm_assigns_funds_movement_and_validates_direction(db_session):
    person, savings, card = await _person_accounts(db_session)
    debit = _txn(person, savings, amount=Decimal("-2500"), description_raw="SELF TRANSFER")
    credit = _txn(
        person, card, amount=Decimal("2500"), txn_date=date(2027, 1, 4),
        description_raw="SELF TRANSFER",
    )
    db_session.add_all([debit, credit])
    await db_session.commit()

    import pytest
    from fastapi import HTTPException

    # Swapped legs (debit/credit roles reversed) are rejected.
    with pytest.raises(HTTPException) as exc:
        await confirm_transfer_match_route(
            ConfirmTransferMatchRequest(debit_id=credit.id, credit_id=debit.id),
            db_session, person.id,
        )
    assert exc.value.status_code == 422

    # By default confirm uses the suggested kind inferred from the accounts
    # (credit-card leg → cc_payment unless overridden).
    confirmed = await confirm_transfer_match_route(
        ConfirmTransferMatchRequest(debit_id=debit.id, credit_id=credit.id, kind="funds_movement"),
        db_session, person.id,
    )
    await db_session.refresh(debit)
    await db_session.refresh(credit)
    assert debit.transfer_pair_id == confirmed.transfer_pair_id
    assert debit.txn_type == TxnType.transfer
    assert debit.user_category == "Transfer"
    rows = (await db_session.execute(select(Transaction))).scalars().all()
    assert len(rows) == 2
