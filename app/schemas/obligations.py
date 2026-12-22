
# app/schemas/obligations.py

import re
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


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

    @field_validator("deadline_date", mode="before")
    @classmethod
    def accept_written_dates(cls, value):
        """
        The AI sometimes copies "1 January 2027" from the contract
        instead of 2027-01-01. Only dates with a written month are
        converted: 01/02/2027 is ambiguous and stays invalid.
        """
        if not isinstance(value, str):
            return value

        text = re.sub(r"(?<=\d)(st|nd|rd|th)\b", "", value, flags=re.I)
        text = " ".join(text.replace(",", " ").split())

        for pattern in ("%d %B %Y", "%d %b %Y", "%B %d %Y", "%b %d %Y"):
            try:
                return datetime.strptime(text, pattern).date()
            except ValueError:
                continue

        return value

    @model_validator(mode="before")
    @classmethod
    def repair_dateless_fixed_deadline(cls, data):
        """
        A "fixed_date" without a date is usually a recurring or relative
        deadline ("by the 5th of each month"). Rejecting it would fail the
        whole batch, and with it the analysis, over one item, so it is
        reclassified from what the AI did state. No date is invented.
        """
        if not isinstance(data, dict):
            return data

        if data.get("deadline_type") == "fixed_date" and not data.get(
            "deadline_date"
        ):
            data = {
                **data,
                "deadline_date": None,
                "deadline_type": (
                    "relative"
                    if data.get("deadline_expression")
                    else "not_specified"
                ),
            }

        return data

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
