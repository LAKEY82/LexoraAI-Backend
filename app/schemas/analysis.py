
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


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

    analysis_type: Literal[
        "full",
        "understanding",
        "clauses",
        "risks",
        "negotiation",
        "obligations"
    ] = "full"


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

    result: dict | None = None
    error: str | None = None

    created_at: datetime
    completed_at: datetime | None = None
