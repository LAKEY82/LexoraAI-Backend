
import re
from datetime import date, datetime
from typing import Literal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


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

# What a renewal record describes. Price or fee changes that take
# effect at renewal are not renewal provisions and are never stored.
RenewalProvisionCategory = Literal[
    "renewal",
    "renewal_notice",
    "renewal_condition",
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
    # Legacy: these three describe timing, not the kind of right. Kept so
    # older records and AI responses still validate. The prompt no longer
    # offers them; new records use termination_timing.
    "immediate",
    "after_notice",
    "after_cure_period",
    "not_specified",
    "other",
]

# When the termination takes effect, kept apart from why it happens.
TerminationTiming = Literal[
    "immediate",
    "after_notice",
    "after_cure_period",
    "not_specified",
]

LEGACY_TIMING_TYPES = ("immediate", "after_notice", "after_cure_period")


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


# ---------- Periods versus methods ----------

_NUMBER = (
    r"\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|"
    r"twelve|fourteen|fifteen|twenty|thirty|forty[- ]five|sixty|ninety"
)

# "90 days", "14-day", "thirty (30) days", "five Business Days".
DURATION_PATTERN = re.compile(
    rf"\b({_NUMBER})\b(?:\s*\(\d+\))?[\s-]*"
    r"(?:(?:business|calendar|working|consecutive)\s+)?"
    r"(day|week|month|year)s?\b",
    re.IGNORECASE,
)

IMMEDIATE_PATTERN = re.compile(r"\bimmediate(ly)?\b", re.IGNORECASE)


def is_period(value: str | None) -> bool:
    """A period states how long, e.g. "90 days" or "immediate"."""

    return bool(value) and bool(
        DURATION_PATTERN.search(value) or IMMEDIATE_PATTERN.search(value)
    )


def move_methods_out_of_periods(
    data: dict,
    period_fields: tuple[str, ...],
) -> dict:
    """
    Keep communication methods ("written notice", "email") out of
    period fields. A method found there moves to notice_method when
    that is empty; anything that is not a period is dropped.
    """

    if not isinstance(data, dict):
        return data

    data = dict(data)

    for field in period_fields:
        value = data.get(field)

        if not isinstance(value, str) or is_period(value):
            continue

        if not data.get("notice_method"):
            data["notice_method"] = value

        data[field] = None

    return data


# ---------- Evidence ----------

class LifecycleFieldSource(LifecycleEvidence):
    """
    The quote that supports one extracted value, when that value
    is not in the provision's own source_quote.
    """

    field_name: str = Field(min_length=1, max_length=100)

    extracted_value: str = Field(min_length=1, max_length=500)


class LifecycleProvision(LifecycleEvidence):
    field_evidence: list[LifecycleFieldSource] = Field(
        default_factory=list,
        max_length=20,
    )


class LifecycleDateFact(LifecycleProvision):
    date_type: LifecycleDateType

    date_value: date | None = None

    date_expression: str | None = Field(
        default=None,
        max_length=500,
    )

    @field_validator("date_value", mode="before")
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


class ContractTerm(LifecycleProvision):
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


class RenewalTerms(LifecycleProvision):
    provision_category: RenewalProvisionCategory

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

    @model_validator(mode="before")
    @classmethod
    def keep_methods_out_of_periods(cls, data):
        return move_methods_out_of_periods(
            data, ("renewal_period", "renewal_notice_period")
        )


class TerminationRight(LifecycleProvision):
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

    notice_method: str | None = Field(
        default=None,
        max_length=500,
    )

    @model_validator(mode="before")
    @classmethod
    def keep_methods_out_of_periods(cls, data):
        return move_methods_out_of_periods(
            data, ("notice_period", "cure_period")
        )

    @model_validator(mode="before")
    @classmethod
    def copy_legacy_timing(cls, data):
        """
        A timing sent as termination_type (the old way) is copied to
        termination_timing. The type itself is left alone, because the
        real reason (insolvency, breach) can't be guessed from it.
        """

        if not isinstance(data, dict):
            return data

        termination_type = data.get("termination_type")

        if termination_type in LEGACY_TIMING_TYPES and data.get(
            "termination_timing"
        ) in (None, "not_specified"):
            data = {**data, "termination_timing": termination_type}

        return data

    conditions: list[str] = Field(
        default_factory=list,
        max_length=30,
    )

    termination_timing: TerminationTiming = "not_specified"

class LifecycleRecordResponse(LifecycleBaseModel):
    lifecycle_record_id: str
    contract_id: str
    analysis_id: str
    extraction_id: str
    record_type: str
    title: str
    data: dict[str, Any]
    evidence_verification: dict[str, Any]
    # One entry per key value, each checked against its own quote.
    # Empty for records extracted before field checks existed.
    field_evidence: list["LifecycleFieldEvidence"] = Field(
        default_factory=list
    )
    # False when any key value is not supported by its quote; such
    # records must not drive reminders. None on older records.
    fields_verified: bool | None = None
    created_at: datetime
    updated_at: datetime


class LifecycleListResponse(LifecycleBaseModel):
    total: int
    skip: int
    limit: int
    records: list[LifecycleRecordResponse]


class LifecycleExtractionResponse(LifecycleBaseModel):
    contract_id: str
    analysis_id: str
    extraction_id: str
    total_batches: int
    total_extracted: int
    total_records: int
    records: list[LifecycleRecordResponse]

class ContractLifecycleExtractionResult(LifecycleBaseModel):
    effective_dates: list[LifecycleDateFact] = Field(
        default_factory=list,
        max_length=50,
    )

    commencement_dates: list[LifecycleDateFact] = Field(
        default_factory=list,
        max_length=50,
    )

    initial_terms: list[ContractTerm] = Field(
        default_factory=list,
        max_length=50,
    )

    expiry_dates: list[LifecycleDateFact] = Field(
        default_factory=list,
        max_length=50,
    )

    renewal_terms: list[RenewalTerms] = Field(default_factory=list,max_length=100,)

    termination_rights: list[TerminationRight] = Field(
        default_factory=list,
        max_length=100,
    )

    extension_options: list[ContractTerm] = Field(
        default_factory=list,
        max_length=30,
    )

class LifecycleFieldEvidence(LifecycleBaseModel):
    field_name: str
    extracted_value: str
    source_quote: str
    source_location: str
    verification_status: Literal[
        "verified",
        "normalized_match",
        "not_found",
        "unsupported_value",
        "ambiguous",
    ]