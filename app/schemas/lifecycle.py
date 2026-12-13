
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


LifecycleEvidenceStatus = Literal[
    "verified",
    "normalized_match",
    "not_found",
    "invalid_location",
    "ambiguous",
]

LifecycleDateType = Literal[
    "explicit",
    "contractual_expression",
    "not_specified",
]

RenewalType = Literal[
    "automatic",
    "manual",
    "conditional",
    "no_renewal",
    "not_specified",
]

TerminationType = Literal[
    "for_convenience",
    "for_cause",
    "for_breach",
    "for_insolvency",
    "mutual_agreement",
    "immediate",
    "other",
]


class LifecycleBaseModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LifecycleEvidence(LifecycleBaseModel):
    source_quote: str = Field(
        min_length=5,
        max_length=5000,
    )

    source_location: str = Field(
        min_length=1,
        max_length=200,
    )


class LifecycleDateFact(LifecycleEvidence):
    date_type: LifecycleDateType

    date_value: date | None = None

    date_expression: str | None = Field(
        default=None,
        max_length=500,
    )

    @model_validator(mode="after")
    def validate_date_fact(self):
        if self.date_type == "explicit":
            if self.date_value is None:
                raise ValueError(
                    "Explicit dates require date_value."
                )

        elif self.date_type == "contractual_expression":
            if not self.date_expression:
                raise ValueError(
                    "Contractual expressions require date_expression."
                )

            if self.date_value is not None:
                raise ValueError(
                    "Contractual expressions cannot contain "
                    "a calculated date_value."
                )

        elif self.date_type == "not_specified":
            if self.date_value is not None:
                raise ValueError(
                    "Unspecified dates cannot contain date_value."
                )

            if self.date_expression is not None:
                raise ValueError(
                    "Unspecified dates cannot contain date_expression."
                )

        return self


class ContractTerm(LifecycleEvidence):
    duration_expression: str = Field(
        min_length=1,
        max_length=500,
    )

    duration_days: int | None = Field(
        default=None,
        ge=1,
    )

    duration_months: int | None = Field(
        default=None,
        ge=1,
    )

    duration_years: int | None = Field(
        default=None,
        ge=1,
    )


class RenewalTerms(LifecycleEvidence):
    renewal_type: RenewalType

    renewal_period: str | None = Field(
        default=None,
        max_length=500,
    )

    renewal_notice_period: str | None = Field(
        default=None,
        max_length=500,
    )

    notice_method: str | None = Field(
        default=None,
        max_length=500,
    )

    renewal_conditions: list[str] = Field(
        default_factory=list,
        max_length=30,
    )


class TerminationRight(LifecycleEvidence):
    responsible_party: str = Field(
        min_length=1,
        max_length=200,
    )

    termination_type: TerminationType

    trigger_event: str | None = Field(
        default=None,
        max_length=1000,
    )

    notice_period: str | None = Field(
        default=None,
        max_length=500,
    )

    cure_period: str | None = Field(
        default=None,
        max_length=500,
    )

    conditions: list[str] = Field(
        default_factory=list,
        max_length=30,
    )


class ContractLifecycleExtractionResult(LifecycleBaseModel):
    effective_date: LifecycleDateFact | None = None

    commencement_date: LifecycleDateFact | None = None

    initial_term: ContractTerm | None = None

    expiry_date: LifecycleDateFact | None = None

    renewal: RenewalTerms | None = None

    termination_rights: list[TerminationRight] = Field(
        default_factory=list,
        max_length=100,
    )

    extension_options: list[ContractTerm] = Field(
        default_factory=list,
        max_length=30,
    )
