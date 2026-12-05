"""Derived "not my money" balances.

Everything here is computed by SUM over transactions.nature — there is no stored
balance to drift. Two consumers rely on it:

  * GET /v1/counterparties           — per-person owed/held balances
  * dashboard + net-worth-history    — adjusted ("your own") net worth

Side mapping (see api/models/transactions.py::MoneyNature):
  receivable (lending, reimbursement):  owed_to_you = Σ(-amount)
  payable    (custody, borrowing, pass_through): held_by_you = Σ(+amount)
"""

from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.counterparties import Counterparty
from api.models.transactions import (
    PAYABLE_NATURES,
    RECEIVABLE_NATURES,
    Transaction,
)

_RECEIVABLE = [n.value for n in RECEIVABLE_NATURES]
_PAYABLE = [n.value for n in PAYABLE_NATURES]


async def per_counterparty_balances(
    db: AsyncSession, person_id: UUID, as_of: date | None = None
) -> list[dict]:
    """Every counterparty for this person with derived balances + activity."""
    txn_filters = [Transaction.counterparty_id == Counterparty.id, Transaction.person_id == person_id]
    if as_of is not None:
        txn_filters.append(Transaction.txn_date <= as_of)

    owed = func.coalesce(
        func.sum(
            case(
                (Transaction.nature.in_(_RECEIVABLE), -Transaction.amount),
                else_=0,
            )
        ),
        0,
    )
    held = func.coalesce(
        func.sum(
            case(
                (Transaction.nature.in_(_PAYABLE), Transaction.amount),
                else_=0,
            )
        ),
        0,
    )

    q = (
        select(
            Counterparty.id,
            Counterparty.name,
            Counterparty.relationship,
            owed.label("owed_to_you"),
            held.label("held_by_you"),
            func.count(Transaction.id).label("txn_count"),
            func.max(Transaction.txn_date).label("last_txn_date"),
        )
        .select_from(Counterparty)
        .outerjoin(Transaction, and_(*txn_filters))
        .where(Counterparty.person_id == person_id)
        .group_by(Counterparty.id, Counterparty.name, Counterparty.relationship)
        .order_by(func.lower(Counterparty.name))
    )

    result = []
    for r in (await db.execute(q)).all():
        result.append({
            "id": r.id,
            "name": r.name,
            "relationship": r.relationship,
            "owed_to_you": Decimal(str(r.owed_to_you or 0)),
            "held_by_you": Decimal(str(r.held_by_you or 0)),
            "txn_count": int(r.txn_count or 0),
            "last_txn_date": r.last_txn_date,
        })
    return result


async def total_balances(db: AsyncSession, person_id: UUID, as_of: date | None = None) -> tuple[Decimal, Decimal]:
    """(total_receivable, total_payable) across all counterparties."""
    filters = [Transaction.person_id == person_id, Transaction.nature.isnot(None)]
    if as_of is not None:
        filters.append(Transaction.txn_date <= as_of)

    receivable = func.coalesce(
        func.sum(case((Transaction.nature.in_(_RECEIVABLE), -Transaction.amount), else_=0)),
        0,
    )
    payable = func.coalesce(
        func.sum(case((Transaction.nature.in_(_PAYABLE), Transaction.amount), else_=0)),
        0,
    )
    row = (await db.execute(select(receivable, payable).where(*filters))).one()
    return Decimal(str(row[0] or 0)), Decimal(str(row[1] or 0))


async def find_or_create_counterparty(
    db: AsyncSession, person_id: UUID, *, counterparty_id: UUID | None = None, name: str | None = None
) -> Counterparty | None:
    """Resolve a counterparty by id (must be owned by this person) or by name
    (case-insensitive; created when absent). Returns None when neither is given."""
    if counterparty_id is not None:
        cp = (
            await db.execute(
                select(Counterparty).where(
                    Counterparty.id == counterparty_id, Counterparty.person_id == person_id
                )
            )
        ).scalar_one_or_none()
        if cp is None:
            raise ValueError("Counterparty not found")
        return cp

    if name is None:
        return None
    name = name.strip()
    if not name:
        raise ValueError("counterparty name must not be blank")

    cp = (
        await db.execute(
            select(Counterparty).where(
                Counterparty.person_id == person_id,
                func.lower(Counterparty.name) == name.lower(),
            )
        )
    ).scalar_one_or_none()
    if cp is not None:
        return cp

    cp = Counterparty(person_id=person_id, name=name)
    db.add(cp)
    await db.flush()
    return cp
