from datetime import date
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel


class IndexPoint(BaseModel):
    date: date
    index: float
    value: Decimal


class RiskMetrics(BaseModel):
    volatility_pct: float | None = None
    sharpe: float | None = None
    sortino: float | None = None
    max_drawdown_pct: float | None = None
    peak_date: date | None = None
    trough_date: date | None = None
    observations: int = 0


class HoldingXirr(BaseModel):
    holding_id: UUID
    nickname: str
    xirr_pct: float | None = None
    basis: str | None = None  # gold_lots | nps_reported
    reason: str | None = None


class CoverageInfo(BaseModel):
    snapshot_from: date | None = None
    snapshot_to: date | None = None
    snapshot_count: int = 0
    notes: list[str] = []


class PerformanceRead(BaseModel):
    period: str
    start_date: date | None = None
    end_date: date | None = None
    twr_pct: float | None = None
    index_series: list[IndexPoint] = []
    risk: RiskMetrics = RiskMetrics()
    xirr: list[HoldingXirr] = []
    coverage: CoverageInfo = CoverageInfo()


class XrayCheck(BaseModel):
    id: str
    title: str
    status: str  # ok | warn | risk
    value: str
    detail: str


class XrayRead(BaseModel):
    checks: list[XrayCheck] = []


class AllocationBucket(BaseModel):
    bucket: str
    label: str
    current_value: Decimal
    current_pct: float
    target_pct: float | None = None
    drift_pp: float | None = None
    status: str  # on_track | over | under | no_target


class RebalanceAction(BaseModel):
    bucket: str
    action: str  # buy | sell | hold
    amount_inr: Decimal


class AllocationRead(BaseModel):
    total_value: Decimal
    buckets: list[AllocationBucket] = []
    rebalance_plan: list[RebalanceAction] = []
    targets_set: bool = False


class TargetInput(BaseModel):
    bucket: str
    target_pct: float | None = None


class TargetsUpdate(BaseModel):
    targets: list[TargetInput] = []
