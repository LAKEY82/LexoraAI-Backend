
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ObligationBaseModel(BaseModel):
    """Base model that rejects unexpected AI or API fields."""

    model_config = ConfigDict(extra="forbid")


class ObligationExtractionItem(ObligationBaseModel):
    """
    One contractual obligation extracted from the original document.

    The AI supplies contractual wording and evidence.
    It must not invent calculated calendar deadlines.
    """

    title: str = Field(min_length=3, max_length=200)

    description: str = Field(min_length=5, max_length=2000)

    responsible_party: str = Field(min_length=1, max_length=200)

    obligation_type: Literal[
        "payment",
        "service_delivery",
        "delivery",
        "reporting",
        "confidentiality",
        "data_protection",
        "security",
        "maintenance",
        "cooperation",
        "approval",
        "insurance",
        "compliance",
        "intellectual_property",
        "termination",
        "renewal",
        "other",
    ]

    trigger_event: str | None = Field(
        default=None,
        max_length=500,
    )

    deadline_type: Literal[
        "fixed_date",
        "relative",
        "not_specified",
    ]

    # Preserve the deadline exactly as expressed in the contract.
    # Examples: "within 30 calendar days of receipt",
    # "on or before 1 January 2027".
    deadline_expression: str | None = Field(
        default=None,
        max_length=500,
    )

    # Only populate when the contract states an identifiable
    # absolute calendar date. Never calculate this from a relative term.
    deadline_date: date | None = None

    frequency: Literal[
        "one_time",
        "recurring",
        "ongoing",
        "conditional",
    ]

    frequency_details: str | None = Field(
        default=None,
        max_length=500,
    )

    source_quote: str = Field(
        min_length=5,
        max_length=5000,
    )

    source_location: str = Field(
        min_length=1,
        max_length=200,
    )


class ObligationExtractionResult(ObligationBaseModel):
    """Structured output expected from the AI extraction service."""

    obligations: list[ObligationExtractionItem] = Field(
        default_factory=list,
        max_length=500,
    )


class ObligationEvidenceVerification(ObligationBaseModel):
    """Backend-generated verification of an obligation's evidence."""

    status: Literal[
        "verified",
        "normalized_match",
        "not_found",
        "invalid_location",
        "ambiguous",
    ]

    matched_chunk_indexes: list[int] = Field(
        default_factory=list,
    )

    matched_source_locations: list[str] = Field(
        default_factory=list,
    )

    matched_page_numbers: list[int] = Field(
        default_factory=list,
    )

    message: str | None = None


class ContractObligation(ObligationExtractionItem):
    """
    Persisted obligation linked to its contract and analysis.

    IDs, lifecycle status, and verification results are assigned
    by the backend, never by the AI.
    """

    obligation_id: str

    contract_id: str

    analysis_id: str

    extraction_id: str

    user_id: str

    status: Literal[
        "pending",
        "completed",
        "overdue",
        "waived",
    ] = "pending"

    verification: ObligationEvidenceVerification

    created_at: datetime

    updated_at: datetime


class ObligationsResponse(ObligationBaseModel):
    """API response containing obligations for one analysis."""

    contract_id: str

    analysis_id: str

    total_obligations: int = Field(ge=0)

    obligations: list[ContractObligation] = Field(
        default_factory=list,
    )
