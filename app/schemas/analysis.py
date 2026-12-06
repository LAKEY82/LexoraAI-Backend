
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field
from app.schemas.analysis_results import AnalysisResult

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
        description="The exact party in the contract that the user's company represents."
    )

    business_context: str = Field(
        min_length=10,
        max_length=2000,
        description="Brief description of the company's business and priorities."
    )


# --------------------------------------------------
# 2. Analysis request
# --------------------------------------------------

class AnalysisRequest(BaseModel):
    company_context: CompanyContext

    # Only the full pipeline is implemented. Add other types
    # here once the orchestration service supports them.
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


# --------------------------------------------------
# 4. Completed analysis result
# --------------------------------------------------

class ProcessingMetadata(BaseModel):
    total_batches: int
    successful_batches: int
    total_source_chunks: int
    total_source_blocks: int


class AnalysisResult(BaseModel):
    """
    The result saved by run_contract_analysis when an
    analysis completes.
    """

    contract_id: str
    extraction_id: str
    analysis_type: Literal["full"] = "full"

    understanding: dict
    evidence_validation: dict | None = None
    risk_summary: dict

    processing_metadata: ProcessingMetadata | None = None


# --------------------------------------------------
# 5. Analysis retrieval response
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

