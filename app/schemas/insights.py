from datetime import date

from pydantic import BaseModel, Field

from app.schemas.analysis import AnalysisReportItem
from app.schemas.analysis_results import RiskRegisterEntry
from app.schemas.obligations import ContractObligation


class DeadlineItem(ContractObligation):
    contract_filename: str | None = None
    days_remaining: int | None = None
    is_overdue: bool = False


class DeadlineCounts(BaseModel):
    overdue: int = 0
    next_7: int = 0
    next_30: int = 0
    next_90: int = 0
    later: int = 0
    all: int = 0
    relative: int = 0


class DeadlineList(BaseModel):
    today: date
    total: int = Field(ge=0)
    skip: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    counts: DeadlineCounts
    deadlines: list[DeadlineItem]


class DashboardContracts(BaseModel):
    total: int
    analysed: int
    not_analysed: int
    needs_attention: int


class DashboardAnalyses(BaseModel):
    total: int
    completed: int
    in_progress: int
    failed: int


class RiskyContract(BaseModel):
    contract_id: str
    contract_filename: str | None = None
    analysis_id: str
    overall_risk_level: str
    highest_risk_score: float | None = None
    total_risks: int


class DashboardRisk(BaseModel):
    distribution: dict[str, int]
    total_risks: int
    total_conflicts: int
    riskiest_contracts: list[RiskyContract]


class DashboardObligations(BaseModel):
    total: int
    by_status: dict[str, int]
    by_type: dict[str, int]
    overdue: int
    due_next_7: int
    due_next_30: int
    relative_deadlines: int


class DeadlineWeek(BaseModel):
    """Open dated deadlines falling between start and end, inclusive."""

    start: date
    end: date
    count: int = Field(ge=0)


class Dashboard(BaseModel):
    today: date
    contracts: DashboardContracts
    analyses: DashboardAnalyses
    risk: DashboardRisk
    obligations: DashboardObligations
    deadline_weeks: list[DeadlineWeek] = []
    upcoming_deadlines: list[DeadlineItem]
    recent_reports: list[AnalysisReportItem]


class NamedCount(BaseModel):
    name: str
    count: int = Field(ge=0)


class ContractGroup(BaseModel):
    """How many listed items one contract has, across every page."""

    contract_id: str
    analysis_id: str
    contract_filename: str | None = None
    count: int = Field(ge=0)


class RiskItem(RiskRegisterEntry):
    analysis_id: str
    contract_id: str
    contract_filename: str | None = None


class RiskLevelCounts(BaseModel):
    all: int = 0
    critical: int = 0
    high: int = 0
    moderate: int = 0
    low: int = 0


class RiskList(BaseModel):
    total: int = Field(ge=0)
    skip: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    counts: RiskLevelCounts
    categories: list[NamedCount]
    contracts: list[ContractGroup] = Field(default_factory=list)
    risks: list[RiskItem]


class ObligationStatusCounts(BaseModel):
    open: int = 0
    pending: int = 0
    overdue: int = 0
    completed: int = 0
    waived: int = 0
    all: int = 0


class ObligationOverview(BaseModel):
    today: date
    total: int = Field(ge=0)
    skip: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    counts: ObligationStatusCounts
    types: list[NamedCount]
    contracts: list[ContractGroup] = Field(default_factory=list)
    obligations: list[DeadlineItem]
