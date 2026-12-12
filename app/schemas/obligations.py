
# app/schemas/obligations.py

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


ObligationType = Literal[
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

DeadlineType = Literal[
    "fixed_date",
    "relative",
    "not_specified",
]

ObligationFrequency = Literal[
    "one_time",
    "recurring",
    "ongoing",
    "conditional",
]

ObligationStatus = Literal[
    "pending",
    "completed",
    "overdue",
    "waived",
]

EvidenceStatus = Literal[
    "verified",
    "normalized_match",
    "not_found",
    "invalid_location",
    "ambiguous",
]


class ObligationBaseModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ObligationExtractionItem(ObligationBaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=5, max_length=2000)

    responsible_party: str = Field(min_length=1, max_length=200)

    obligation_type: ObligationType

    trigger_event: str | None = Field(
        default=None,
        max_length=500,
    )

    deadline_type: DeadlineType

    deadline_expression: str | None = Field(
        default=None,
        max_length=500,
    )

    deadline_date: date | None = None

    frequency: ObligationFrequency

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

    @model_validator(mode="after")
    def validate_deadline_consistency(self):
        if self.deadline_type == "fixed_date":
            if self.deadline_date is None:
                raise ValueError(
                    "A fixed-date deadline requires deadline_date."
                )

        elif self.deadline_type == "relative":
            if self.deadline_date is not None:
                raise ValueError(
                    "A relative deadline cannot contain deadline_date."
                )

            if not self.deadline_expression:
                raise ValueError(
                    "A relative deadline requires deadline_expression."
                )

        elif self.deadline_type == "not_specified":
            if self.deadline_date is not None:
                raise ValueError(
                    "An unspecified deadline cannot contain deadline_date."
                )

        return self


class ObligationExtractionResult(ObligationBaseModel):
    obligations: list[ObligationExtractionItem] = Field(
        default_factory=list,
        max_length=500,
    )


class ObligationEvidenceVerification(ObligationBaseModel):
    status: EvidenceStatus

    matched_chunk_indexes: list[int] = Field(default_factory=list)

    matched_source_locations: list[str] = Field(default_factory=list)

    matched_page_numbers: list[int] = Field(default_factory=list)

    message: str | None = None


class ContractObligation(ObligationExtractionItem):
    obligation_id: str
    contract_id: str
    analysis_id: str
    extraction_id: str
    user_id: str

    status: ObligationStatus = "pending"

    verification: ObligationEvidenceVerification

    created_at: datetime
    updated_at: datetime


class ObligationStatusUpdate(ObligationBaseModel):
    status: ObligationStatus


class ObligationsResponse(ObligationBaseModel):
    contract_id: str
    analysis_id: str

    total_obligations: int = Field(ge=0)

    obligations: list[ContractObligation] = Field(
        default_factory=list,
    )


class ObligationListResponse(ObligationBaseModel):
    total: int = Field(ge=0)
    skip: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)

    obligations: list[ContractObligation] = Field(
        default_factory=list,
    )
