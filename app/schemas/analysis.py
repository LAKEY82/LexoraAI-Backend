
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.analysis_results import (
    AnalysisResult,
)


# --------------------------------------------------
# 1. Company context supplied by the user
# --------------------------------------------------

class CompanyContext(BaseModel):
    company_name: str = Field(
        min_length=2,
        max_length=150
    )

    represented_party_name: str = Field(
        min_length=2,
        max_length=200,
        description=(
            "The exact party in the contract that "
            "the user's company represents."
        )
    )

    business_context: str = Field(
        min_length=10,
        max_length=2000,
        description=(
            "Brief description of the company's "
            "business and priorities."
        )
    )

class AnalysisProgress(BaseModel):
    current_stage: Literal[
        "queued",
        "contract_verification",
        "batch_understanding",
        "cross_batch_conflict_detection",
        "understanding_synthesis",
        "evidence_validation",
        "risk_scoring",
        "obligations_extraction",
        "lifecycle_extraction",
        "completed",
        "failed",
    ] = "queued"

    stage_label: str = "Waiting to start"

    completed_stages: int = Field(default=0, ge=0)
    total_stages: int = Field(default=8, ge=1)

    percentage: int = Field(default=0, ge=0, le=100)

    failed_stage: str | None = None

# --------------------------------------------------
# 2. Analysis request
# --------------------------------------------------

class AnalysisRequest(BaseModel):
    company_context: CompanyContext

    analysis_type: Literal["full"] = "full"


# --------------------------------------------------
# 3. Analysis status response
# --------------------------------------------------

class AnalysisResponse(BaseModel):
    analysis_id: str
    contract_id: str

    status: Literal[
        "queued",
        "processing",
        "completed",
        "failed"
    ]

    message: str
    created_at: datetime

    progress: AnalysisProgress = Field(
        default_factory=AnalysisProgress
    )


# --------------------------------------------------
# 4. Analysis retrieval response
# --------------------------------------------------

class AnalysisResultResponse(BaseModel):
    analysis_id: str
    contract_id: str

    status: Literal[
        "queued",
        "processing",
        "completed",
        "failed"
    ]

    result: AnalysisResult | None = None
    error: str | None = None

    created_at: datetime
    completed_at: datetime | None = None

    progress: AnalysisProgress = Field(
        default_factory=AnalysisProgress
    )

    # Report tabs the user has opened. None for reports made before
    # tab badges existed: those never show badges.
    seen_tabs: list[str] | None = None

# --------------------------------------------------
# Report list across all of a user's contracts
# --------------------------------------------------


class AnalysisReportItem(BaseModel):
    analysis_id: str
    contract_id: str
    contract_filename: str | None = None

    status: Literal[
        "queued",
        "processing",
        "completed",
        "failed"
    ]

    created_at: datetime
    completed_at: datetime | None = None
    progress: AnalysisProgress = Field(default_factory=AnalysisProgress)

    company_name: str | None = None
    represented_party_name: str | None = None

    overall_risk_level: str | None = None
    highest_risk_score: float | None = None
    total_risks: int | None = None
    total_conflicts: int | None = None
    total_obligations: int | None = None


class AnalysisReportList(BaseModel):
    total: int
    skip: int
    limit: int
    reports: list[AnalysisReportItem]
