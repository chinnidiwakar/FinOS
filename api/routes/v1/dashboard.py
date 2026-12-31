from sqlalchemy import and_, case, func, select, text

from api.core.deps import DB, PersonID
from api.models.holdings import Holding
from api.models.transactions import Transaction, TxnType
from decimal import Decimal

from api.models.sure_advanced import Loan
from api.repos.holdings import ACCOUNT_TYPES, get_latest_valuations, holding_to_read
from api.schemas.dashboard import DashboardSummary, MonthlySpend
from api.schemas.spend import total_spend_from_raw_nets
from api.schemas.transactions import TransactionRead
from api.services.counterparty import total_balances
from api.services.fx import latest_rates_to_inr
from api.services.net_worth import inr_value_for_holding, unlinked_loan_liability
from fastapi import APIRouter

router = APIRouter()

# Spend analytics only (monthly_spend below) excludes these — they're not "spend".
# recent_transactions / total_transactions are a raw activity feed (same
# philosophy as the /v1/transactions ledger, which shows every type) and must
# NOT apply this filter, or a same-day CC bill payment becomes invisible there.
_EXCLUDED_FROM_SPEND = [TxnType.transfer, TxnType.cc_payment, TxnType.investment]

# Exception to the above: a positive cc_payment is the card-side "payment
# received" acknowledgment, not a real transaction on its own — the matching
# debit on the paying account already shows the real money movement. See
# api/routes/v1/transactions.py::_HIDE_CC_PAYMENT_ACK (same rule, kept local
# here since dashboard.py doesn't import from transactions.py).
_HIDE_CC_PAYMENT_ACK = and_(Transaction.txn_type == TxnType.cc_payment, Transaction.amount > 0)


@router.get("/summary", response_model=DashboardSummary)
async def get_summary(db: DB, person_id: PersonID):
    # Monthly cash flow — last 12 months. Spend uses the same net-per-category
    # convention as /v1/spend (positive refunds netted into their effective
    # category, clamped at 0, total = sum of category totals) so the two pages
    # always agree. Income = positive amounts on non-excluded, non-refund types.
    month_expr = func.to_char(Transaction.txn_date, "YYYY-MM")
    eff_cat = func.coalesce(Transaction.user_category, Transaction.category)

    month_rows = await db.execute(
        select(month_expr.label("month"))
        .where(Transaction.person_id == person_id)
        .where(Transaction.txn_type.notin_(_EXCLUDED_FROM_SPEND))
        .where(Transaction.nature.is_(None))
        .group_by(month_expr)
        .order_by(text("month DESC"))
        .limit(12)
    )
    months = [r.month for r in month_rows.all()]

    monthly_spend: list[MonthlySpend] = []
    if months:
        rows_q = await db.execute(
            select(
                month_expr.label("month"),
                eff_cat.label("category"),
                func.coalesce(
                    func.sum(case((Transaction.amount < 0, Transaction.amount), else_=0)), 0
                ).label("neg"),
                func.coalesce(
                    func.sum(case((
                        and_(Transaction.amount > 0, Transaction.txn_type == TxnType.refund),
                        Transaction.amount,
                    ), else_=0)),
                    0,
                ).label("refunds"),
                func.coalesce(
                    func.sum(case((
                        and_(Transaction.amount > 0, Transaction.txn_type != TxnType.refund),
                        Transaction.amount,
                    ), else_=0)),
                    0,
                ).label("income"),
                # txn_count keeps its historical meaning: number of spend rows.
                func.count().filter(Transaction.amount < 0).label("txn_count"),
            )
            .where(Transaction.person_id == person_id)
            .where(Transaction.txn_type.notin_(_EXCLUDED_FROM_SPEND))
            .where(Transaction.nature.is_(None))
            .where(month_expr.in_(months))
            .group_by(month_expr, eff_cat)
        )
        per_month: dict[str, dict] = {}
        for r in rows_q.all():
            bucket = per_month.setdefault(
                r.month, {"raw_nets": [], "income": Decimal(0), "txn_count": 0}
            )
            bucket["raw_nets"].append(
                Decimal(str(r.neg or 0)) + Decimal(str(r.refunds or 0))
            )
            bucket["income"] += Decimal(str(r.income or 0))
            bucket["txn_count"] += int(r.txn_count or 0)
        for month in sorted(per_month):
            bucket = per_month[month]
            monthly_spend.append(MonthlySpend(
                month=month,
                total=total_spend_from_raw_nets(bucket["raw_nets"]),
                income=bucket["income"],
                txn_count=bucket["txn_count"],
            ))

    # Recent transactions — raw activity feed, every type (mirrors the ledger),
    # except the cc_payment "received" acknowledgment leg (see _HIDE_CC_PAYMENT_ACK).
    # Tiebreak by created_at since same-day transactions otherwise sort arbitrarily.
    recent_q = await db.execute(
        select(Transaction)
        .where(Transaction.person_id == person_id)
        .where(~_HIDE_CC_PAYMENT_ACK)
        .order_by(Transaction.txn_date.desc(), Transaction.created_at.desc())
        .limit(10)
    )
    recent = list(recent_q.scalars())

    # Total count — "Total imported", every type, same exception as above.
    count_q = await db.execute(
        select(func.count())
        .select_from(Transaction)
        .where(Transaction.person_id == person_id)
        .where(~_HIDE_CC_PAYMENT_ACK)
    )
    total = count_q.scalar_one()

    # Accounts with latest balances — exclude investment holdings (stocks, MFs)
    holdings_q = await db.execute(
        select(Holding).where(
            Holding.person_id == person_id,
            Holding.is_active,
            Holding.holding_type.in_(ACCOUNT_TYPES),
        )
    )
    accounts = list(holdings_q.scalars())
    snapshots = await get_latest_valuations(db, [h.id for h in accounts])
    rates = await latest_rates_to_inr(db)

    account_reads = []
    fx_missing = False
    for h in accounts:
        snap = snapshots.get(h.id)
        inr = None
        missing = False
        if snap is not None:
            inr, missing = inr_value_for_holding(h, snap.value, rates)
            fx_missing = fx_missing or missing
        account_reads.append(holding_to_read(h, snap, current_balance_inr=inr, fx_missing=missing))

    # True net worth — every active holding (bank accounts AND all investment
    # types), not just `accounts` above. Mirrors the asset/liability logic in
    # GET /v1/investments/net-worth-history so the two never drift apart.
    all_holdings_q = await db.execute(
        select(Holding).where(Holding.person_id == person_id, Holding.is_active)
    )
    all_holdings = list(all_holdings_q.scalars())
    all_snapshots = await get_latest_valuations(db, [h.id for h in all_holdings])

    total_assets = Decimal(0)
    total_liabilities = Decimal(0)
    total_investments = Decimal(0)
    net_worth_as_of = None
    net_worth_synced_at = None
    for h in all_holdings:
        snap = all_snapshots.get(h.id)
        if snap is None:
            continue
        # The composite is only as current as its stalest included component.
        # Using the newest date makes a freshly priced stock hide a month-old
        # bank balance behind an apparently current portfolio timestamp.
        if net_worth_as_of is None or snap.as_of_date < net_worth_as_of:
            net_worth_as_of = snap.as_of_date
        if net_worth_synced_at is None or snap.synced_at < net_worth_synced_at:
            net_worth_synced_at = snap.synced_at
        inr, missing = inr_value_for_holding(h, snap.value, rates)
        fx_missing = fx_missing or missing
        if h.is_asset:
            total_assets += inr
            if h.holding_type not in ACCOUNT_TYPES:
                total_investments += inr
        else:
            total_liabilities += inr

    loans = list((await db.execute(select(Loan).where(Loan.person_id == person_id))).scalars())
    loan_liabilities = unlinked_loan_liability(loans)
    total_liabilities += loan_liabilities

    # "Not my money": money I'm holding for others / owed by others adjusts the
    # gross valuation-based net worth so it doesn't wobble when someone else's
    # money is parked in my accounts. Derived, not stored — see services/counterparty.py.
    # Use all known transactions (not net_worth_as_of) because the gross figure is a
    # mix of each holding's *latest* valuation; cutting the adjustment at the stalest
    # date would under/over-count it.
    counterparty_receivable, counterparty_payable = await total_balances(db, person_id)
    net_worth_gross = total_assets - total_liabilities

    return DashboardSummary(
        monthly_spend=monthly_spend,
        recent_transactions=[TransactionRead.model_validate(t) for t in recent],
        total_transactions=total,
        accounts=account_reads,
        net_worth=net_worth_gross,
        net_worth_gross=net_worth_gross,
        net_worth_own=net_worth_gross - counterparty_payable + counterparty_receivable,
        counterparty_receivable=counterparty_receivable,
        counterparty_payable=counterparty_payable,
        total_investments=total_investments,
        net_worth_as_of=str(net_worth_as_of) if net_worth_as_of else None,
        net_worth_synced_at=net_worth_synced_at.isoformat() if net_worth_synced_at else None,
        fx_missing=fx_missing,
        unlinked_loan_liabilities=loan_liabilities,
    )
