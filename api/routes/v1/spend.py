import calendar
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import and_, case, func, or_, select

from api.core.deps import DB, PersonID
from api.models.transactions import Transaction, TxnType
from api.schemas.spend import (
    AllocationItem,
    BreakdownRow,
    CashflowSummary,
    CategorySpend,
    RecurringTransaction,
    SpendSummary,
)
from api.schemas.transactions import PaginatedTransactions, resolve_txn_type
from api.services.recurring import normalize_merchant

router = APIRouter()

_EXCLUDED = [TxnType.transfer, TxnType.cc_payment, TxnType.investment]
_INCOME_EXCLUDED = [*_EXCLUDED, TxnType.refund]
_EFFECTIVE_CAT = func.coalesce(Transaction.user_category, Transaction.category)

# A txn "needs review" if the LLM was unsure about its category, OR it has no
# category at all. Used identically by the Review list and the badge count so
# they can never diverge.
_NEEDS_REVIEW = or_(
    Transaction.needs_review.is_(True),
    and_(Transaction.category.is_(None), Transaction.user_category.is_(None)),
)


def _month_bounds(month: str) -> tuple[date, date]:
    # Every month query funnels through here, so validating once keeps bad
    # input a clean 422 instead of an int()/date() ValueError surfacing as a 500.
    try:
        if len(month) != 7 or month[4] != "-":
            raise ValueError
        year, mo = int(month[:4]), int(month[5:7])
        if not (1 <= mo <= 12):
            raise ValueError
        return date(year, mo, 1), date(year, mo, calendar.monthrange(year, mo)[1])
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=422, detail=f"month must be YYYY-MM (got {month!r})"
        )


def _prev_month(month: str) -> str:
    year, mo = int(month[:4]), int(month[5:7])
    if mo == 1:
        return f"{year - 1}-12"
    return f"{year}-{mo - 1:02d}"


def _category_rows(
    rows, total_abs: Decimal, prev_by_cat: dict[str, Decimal]
) -> list[CategorySpend]:
    result = []
    for r in rows:
        amt = abs(r.total)
        cat_name = r.category or "Uncategorized"
        result.append(CategorySpend(
            category=cat_name,
            total=amt,
            txn_count=r.txn_count,
            user_set_count=r.user_set_count,
            pct=float(amt / total_abs * 100) if total_abs else 0.0,
            prev_total=prev_by_cat.get(cat_name, Decimal(0)),
        ))
    return result


@router.get("/summary", response_model=SpendSummary)
async def get_spend_summary(
    db: DB,
    person_id: PersonID,
    month: str = Query(description="YYYY-MM"),
):
    start, end = _month_bounds(month)
    prev_month_str = _prev_month(month)
    prev_start, prev_end = _month_bounds(prev_month_str)

    def _expense_by_cat(date_start, date_end):
        return (
            select(
                _EFFECTIVE_CAT.label("category"),
                func.sum(Transaction.amount).label("total"),
                func.count().label("txn_count"),
                func.sum(case((Transaction.user_category.isnot(None), 1), else_=0)).label("user_set_count"),
            )
            .where(Transaction.person_id == person_id)
            .where(Transaction.txn_type.notin_(_EXCLUDED))
            .where(Transaction.nature.is_(None))
            .where(Transaction.txn_date >= date_start)
            .where(Transaction.txn_date <= date_end)
            .where(Transaction.amount < 0)
            .group_by(_EFFECTIVE_CAT)
            .order_by(func.sum(Transaction.amount))
        )

    def _income_by_cat(date_start, date_end):
        return (
            select(
                _EFFECTIVE_CAT.label("category"),
                func.sum(Transaction.amount).label("total"),
                func.count().label("txn_count"),
                func.sum(case((Transaction.user_category.isnot(None), 1), else_=0)).label("user_set_count"),
            )
            .where(Transaction.person_id == person_id)
            .where(Transaction.txn_type.notin_(_INCOME_EXCLUDED))
            .where(Transaction.nature.is_(None))
            .where(Transaction.txn_date >= date_start)
            .where(Transaction.txn_date <= date_end)
            .where(Transaction.amount > 0)
            .group_by(_EFFECTIVE_CAT)
            .order_by(func.sum(Transaction.amount).desc())
        )

    async def _refund_total(date_start, date_end) -> Decimal:
        q = await db.execute(
            select(func.coalesce(func.sum(Transaction.amount), 0))
            .where(Transaction.person_id == person_id)
            .where(Transaction.txn_type == TxnType.refund)
            .where(Transaction.nature.is_(None))
            .where(Transaction.txn_date >= date_start)
            .where(Transaction.txn_date <= date_end)
            .where(Transaction.amount > 0)
        )
        return Decimal(str(q.scalar_one() or 0))

    # Current month
    expense_q = await db.execute(_expense_by_cat(start, end))
    expense_rows = expense_q.all()
    cur_refunds = await _refund_total(start, end)
    total_spend = max(Decimal(0), abs(sum(r.total for r in expense_rows)) - cur_refunds)

    income_q = await db.execute(_income_by_cat(start, end))
    income_rows = income_q.all()
    total_income = sum(r.total for r in income_rows)

    # Previous month (for deltas)
    prev_expense_q = await db.execute(_expense_by_cat(prev_start, prev_end))
    prev_expense_rows = prev_expense_q.all()
    prev_refunds = await _refund_total(prev_start, prev_end)
    prev_total_spend = max(Decimal(0), abs(sum(r.total for r in prev_expense_rows)) - prev_refunds)
    prev_by_cat: dict[str, Decimal] = {
        (r.category or "Uncategorized"): abs(r.total) for r in prev_expense_rows
    }

    prev_income_q = await db.execute(_income_by_cat(prev_start, prev_end))
    prev_income_rows = prev_income_q.all()
    prev_total_income = sum(r.total for r in prev_income_rows)

    # Daily spend — current month
    daily_q = await db.execute(
        select(
            Transaction.txn_date.label("day"),
            func.sum(func.abs(Transaction.amount)).label("total"),
        )
        .where(Transaction.person_id == person_id)
        .where(Transaction.txn_type.notin_(_EXCLUDED))
        .where(Transaction.nature.is_(None))
        .where(Transaction.txn_date >= start)
        .where(Transaction.txn_date <= end)
        .where(Transaction.amount < 0)
        .group_by(Transaction.txn_date)
        .order_by(Transaction.txn_date)
    )
    from api.schemas.spend import DailySpend
    daily_spend = [DailySpend(day=r.day, total=r.total) for r in daily_q.all()]

    # Daily spend — previous month
    prev_daily_q = await db.execute(
        select(
            Transaction.txn_date.label("day"),
            func.sum(func.abs(Transaction.amount)).label("total"),
        )
        .where(Transaction.person_id == person_id)
        .where(Transaction.txn_type.notin_(_EXCLUDED))
        .where(Transaction.nature.is_(None))
        .where(Transaction.txn_date >= prev_start)
        .where(Transaction.txn_date <= prev_end)
        .where(Transaction.amount < 0)
        .group_by(Transaction.txn_date)
        .order_by(Transaction.txn_date)
    )
    prev_daily_spend = [DailySpend(day=r.day, total=r.total) for r in prev_daily_q.all()]

    # Provisional SMS rows (is_pending=True in current month)
    prov_q = await db.execute(
        select(
            func.count().label("cnt"),
            func.coalesce(func.sum(func.abs(Transaction.amount)), 0).label("spend"),
        )
        .where(Transaction.person_id == person_id)
        .where(Transaction.txn_type.notin_(_EXCLUDED))
        .where(Transaction.nature.is_(None))
        .where(Transaction.txn_date >= start)
        .where(Transaction.txn_date <= end)
        .where(Transaction.amount < 0)
        .where(Transaction.is_pending == True)  # noqa: E712
    )
    prov = prov_q.one()

    # Review counts
    counts_q = await db.execute(
        select(
            func.count().label("total"),
            func.sum(case((
                and_(Transaction.category.is_(None), Transaction.user_category.is_(None)), 1
            ), else_=0)).label("uncategorized"),
            func.sum(case((
                and_(Transaction.category.isnot(None), Transaction.user_category.is_(None)), 1
            ), else_=0)).label("auto_cat"),
            func.sum(case((Transaction.user_category.isnot(None), 1), else_=0)).label("user_cat"),
            func.sum(case((_NEEDS_REVIEW, 1), else_=0)).label("review"),
        )
        .where(Transaction.person_id == person_id)
        .where(Transaction.txn_type.notin_(_EXCLUDED))
        .where(Transaction.nature.is_(None))
        # An unsettled forex alert has no INR value yet; counting it would
        # inflate totals/review counts while contributing 0.
        .where(or_(Transaction.fx_currency.is_(None), Transaction.fx_inr_amount.isnot(None)))
        .where(Transaction.txn_date >= start)
        .where(Transaction.txn_date <= end)
    )
    counts = counts_q.one()

    return SpendSummary(
        month=month,
        total_spend=total_spend,
        total_income=total_income,
        prev_total_spend=prev_total_spend,
        prev_total_income=prev_total_income,
        daily_spend=daily_spend,
        prev_daily_spend=prev_daily_spend,
        provisional_count=prov.cnt or 0,
        provisional_spend=Decimal(str(prov.spend or 0)),
        uncategorized_count=counts.uncategorized or 0,
        auto_cat_count=counts.auto_cat or 0,
        user_cat_count=counts.user_cat or 0,
        review_count=counts.review or 0,
        categories=_category_rows(expense_rows, total_spend, prev_by_cat),
        income_categories=_category_rows(income_rows, total_income, {}),
    )


@router.get("/cashflow", response_model=CashflowSummary)
async def get_cashflow(
    db: DB,
    person_id: PersonID,
    month: str = Query(description="YYYY-MM"),
):
    """All outflows bucketed into expense / investment / transfer / cc_payment.

    Buckets mirror the spend summary exactly: the "Expenses" bucket is everything
    not in EXCLUDED_FROM_SPEND, so it equals SpendSummary.total_spend (no more
    stray "Loan_Payment"/"Refund" rows that didn't add up to the Expenses tab).
    """
    start, end = _month_bounds(month)

    # All outflows grouped by txn_type (no exclusions — that's the point).
    # Counterparty ("not my money") rows are dropped regardless: they are neither
    # my outflow nor income. See Transaction.nature.
    out_q = await db.execute(
        select(
            Transaction.txn_type.label("txn_type"),
            func.sum(func.abs(Transaction.amount)).label("total"),
            func.count().label("txn_count"),
        )
        .where(Transaction.person_id == person_id)
        .where(Transaction.nature.is_(None))
        .where(Transaction.txn_date >= start)
        .where(Transaction.txn_date <= end)
        .where(Transaction.amount < 0)
        .group_by(Transaction.txn_type)
    )
    out_rows = out_q.all()

    # Collapse raw txn_types into the four allocation buckets. Anything not
    # explicitly investment/transfer/cc_payment (standard, loan_payment, refund)
    # is real spend → "expense", matching _EXCLUDED in the summary.
    def _bucket(t: TxnType) -> str:
        if t == TxnType.investment:
            return "investment"
        if t == TxnType.transfer:
            return "transfer"
        if t == TxnType.cc_payment:
            return "cc_payment"
        return "expense"

    agg: dict[str, list] = {}  # key -> [total, txn_count]
    for r in out_rows:
        key = _bucket(r.txn_type)
        slot = agg.setdefault(key, [Decimal(0), 0])
        slot[0] += r.total
        slot[1] += r.txn_count

    # cc_payment settles an already-counted CC balance — exclude from total
    total_out = sum(v[0] for k, v in agg.items() if k != "cc_payment")

    # Income (same definition as SpendSummary — non-excluded inflows)
    in_q = await db.execute(
        select(func.coalesce(func.sum(Transaction.amount), 0).label("total"))
        .where(Transaction.person_id == person_id)
        .where(Transaction.txn_date >= start)
        .where(Transaction.txn_date <= end)
        .where(Transaction.txn_type.notin_(_INCOME_EXCLUDED))
        .where(Transaction.nature.is_(None))
        .where(Transaction.amount > 0)
    )
    total_in = in_q.scalar_one()

    _BUCKET_LABELS = {
        "expense":    "Expenses",
        "investment": "Investments",
        "transfer":   "Transfers",
    }

    real = sorted(
        ((k, v) for k, v in agg.items() if k != "cc_payment"),
        key=lambda kv: kv[1][0], reverse=True,
    )
    items: list[AllocationItem] = [
        AllocationItem(
            type=k,
            label=_BUCKET_LABELS.get(k, k.title()),
            total=v[0],
            pct=float(v[0] / total_out * 100) if total_out else 0.0,
            txn_count=v[1],
            excluded_from_total=False,
        )
        for k, v in real
    ]

    cc = agg.get("cc_payment")
    if cc:
        items.append(AllocationItem(
            type="cc_payment",
            label="CC Bill Payments",
            total=cc[0],
            pct=0.0,
            txn_count=cc[1],
            excluded_from_total=True,
        ))

    note = (
        "CC Bill Payments settle your credit card balance — not counted in the total above "
        "since card transactions already appear in Expenses."
        if cc else None
    )

    return CashflowSummary(
        month=month,
        total_in=total_in,
        total_out=total_out,
        items=items,
        note=note,
    )


@router.get("/breakdown", response_model=list[BreakdownRow])
async def get_breakdown(
    db: DB,
    person_id: PersonID,
    month: str = Query(description="YYYY-MM"),
    group_by: str = Query(description="'merchant' or 'subcategory'"),
    category: str | None = Query(default=None),
    limit: int = Query(default=10, ge=1, le=50),
):
    start, end = _month_bounds(month)

    base = (
        select(Transaction)
        .where(Transaction.person_id == person_id)
        .where(Transaction.txn_type.notin_(_EXCLUDED))
        .where(Transaction.nature.is_(None))
        .where(Transaction.txn_date >= start)
        .where(Transaction.txn_date <= end)
        .where(Transaction.amount < 0)
    )
    if category:
        base = base.where(_EFFECTIVE_CAT == category)

    if group_by == "subcategory":
        eff_sub = func.coalesce(Transaction.user_subcategory, Transaction.subcategory)
        q = await db.execute(
            select(
                func.coalesce(eff_sub, "Other").label("label"),
                func.sum(func.abs(Transaction.amount)).label("total"),
                func.count().label("txn_count"),
            )
            .where(Transaction.person_id == person_id)
            .where(Transaction.txn_type.notin_(_EXCLUDED))
            .where(Transaction.nature.is_(None))
            .where(Transaction.txn_date >= start)
            .where(Transaction.txn_date <= end)
            .where(Transaction.amount < 0)
            .where(_EFFECTIVE_CAT == category if category else True)
            .group_by(func.coalesce(eff_sub, "Other"))
            .order_by(func.sum(func.abs(Transaction.amount)).desc())
            .limit(limit)
        )
        return [BreakdownRow(label=r.label, total=r.total, txn_count=r.txn_count) for r in q.all()]

    # group_by == "merchant": load rows and normalize in Python
    # (SQL regex normalizer can't handle the embedded-newline formats in this dataset)
    rows_q = await db.execute(
        select(Transaction.description_raw, Transaction.amount)
        .where(Transaction.person_id == person_id)
        .where(Transaction.txn_type.notin_(_EXCLUDED))
        .where(Transaction.nature.is_(None))
        .where(Transaction.txn_date >= start)
        .where(Transaction.txn_date <= end)
        .where(Transaction.amount < 0)
        .where(_EFFECTIVE_CAT == category if category else True)
    )
    merchant_totals: dict[str, tuple[Decimal, int]] = {}
    for r in rows_q.all():
        norm = normalize_merchant(r.description_raw)
        key = norm[1] if norm else "Other"
        prev_total, prev_count = merchant_totals.get(key, (Decimal(0), 0))
        merchant_totals[key] = (prev_total + abs(Decimal(str(r.amount))), prev_count + 1)

    sorted_merchants = sorted(merchant_totals.items(), key=lambda x: x[1][0], reverse=True)
    return [
        BreakdownRow(label=k, total=v[0], txn_count=v[1])
        for k, v in sorted_merchants[:limit]
    ]


@router.post("/confirm-all")
async def confirm_all(
    db: DB,
    person_id: PersonID,
    month: str = Query(description="YYYY-MM"),
):
    """
    Copy category → user_category for every auto-categorized transaction in the month.
    Skips transactions that already have user_category set or have no auto-category.
    """
    start, end = _month_bounds(month)
    result = await db.execute(
        select(Transaction)
        .where(Transaction.person_id == person_id)
        .where(Transaction.nature.is_(None))  # "not my money" rows are never auto-confirmed
        .where(Transaction.txn_date >= start)
        .where(Transaction.txn_date <= end)
        .where(Transaction.category.isnot(None))
        .where(Transaction.user_category.is_(None))
    )
    txns = list(result.scalars())
    confirmed = 0
    for txn in txns:
        txn.user_category = txn.category
        txn.needs_review = False  # user has confirmed — clear the flag, same as the per-row PATCH
        txn.txn_type = resolve_txn_type(txn.user_category, txn.txn_type)
        confirmed += 1
    if confirmed:
        await db.commit()
    return {"confirmed": confirmed}


@router.get("/transactions", response_model=PaginatedTransactions)
async def get_spend_transactions(
    db: DB,
    person_id: PersonID,
    month: str = Query(description="YYYY-MM"),
    category: str | None = Query(default=None),
    review: bool = Query(default=False, description="Show uncategorized + auto-categorized"),
    sort: str = Query(default="date", description="'date' or 'amount'"),
    txn_type_filter: str | None = Query(default=None, description="Show a specific txn_type (bypasses exclusion list)"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
):
    start, end = _month_bounds(month)

    if txn_type_filter:
        # Bypass the normal exclusion list — used by cashflow drill-down.
        # Cashflow drill-down is an outflows-only view — its row totals are
        # computed from amount < 0, so the txn list must match (else income
        # rows like bank-interest credits leak into the Expenses breakdown).
        q = (
            select(Transaction)
            .where(Transaction.person_id == person_id)
            .where(Transaction.txn_date >= start)
            .where(Transaction.txn_date <= end)
            .where(Transaction.amount < 0)
        )
        if txn_type_filter == "expense":
            # The "Expenses" bucket is everything that isn't excluded — must
            # match the cashflow bucket (standard + loan_payment + refund).
            q = q.where(Transaction.txn_type.notin_(_EXCLUDED)).where(Transaction.nature.is_(None))
        else:
            try:
                filtered_type = TxnType(txn_type_filter)
            except ValueError:
                # Previously an unknown value silently fell through to "no type
                # filter", returning the whole month's outflows under a drill-down
                # labelled for a type that doesn't exist. Reject it instead.
                raise HTTPException(
                    status_code=422,
                    detail=f"txn_type_filter must be 'expense' or one of {[t.value for t in TxnType]}",
                )
            q = q.where(Transaction.txn_type == filtered_type).where(Transaction.nature.is_(None))
    else:
        q = (
            select(Transaction)
            .where(Transaction.person_id == person_id)
            .where(Transaction.txn_type.notin_(_EXCLUDED))
            .where(Transaction.nature.is_(None))
            .where(Transaction.txn_date >= start)
            .where(Transaction.txn_date <= end)
        )

    if not txn_type_filter:
        if review:
            q = q.where(_NEEDS_REVIEW)
        elif category == "Uncategorized":
            q = q.where(Transaction.category.is_(None)).where(Transaction.user_category.is_(None))
        elif category:
            q = q.where(_EFFECTIVE_CAT == category)

    if sort == "amount":
        q = q.order_by(func.abs(Transaction.amount).desc())
    else:
        q = q.order_by(Transaction.txn_date.desc())

    total_q = await db.execute(select(func.count()).select_from(q.subquery()))
    total = total_q.scalar_one()

    items_q = await db.execute(q.offset((page - 1) * page_size).limit(page_size))
    return PaginatedTransactions(
        items=list(items_q.scalars()),
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/recurring", response_model=list[RecurringTransaction])
async def get_recurring(
    db: DB,
    person_id: PersonID,
):
    """
    Live recurring series (high/medium confidence) for the spend page panel.
    Reads the persisted recurring_series; on a fresh person with no series yet it
    runs a one-off detection (no LLM) so the panel is never empty on first load.
    Uncertain candidates are intentionally excluded here — they live in the
    /v1/recurring review queue.
    """
    from api.models.recurring import LIVE_STATUSES
    from api.repos.recurring import list_series
    from api.services.recurring_sync import sync_recurring_series

    if not await list_series(db, person_id):
        await sync_recurring_series(db, person_id, use_llm=False)

    series = await list_series(db, person_id, statuses=list(LIVE_STATUSES))
    return [
        RecurringTransaction(
            merchant=s.merchant_label,
            kind=s.kind,
            cadence=s.cadence,
            confidence=s.confidence,
            typical_amount=float(s.typical_amount),
            amount_varies=s.amount_varies,
            months_seen=s.months_seen,
            occurrences=s.occurrences,
            last_seen=s.last_seen,
            next_expected=s.next_expected,
        )
        for s in series
    ]
