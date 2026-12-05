
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal, Optional


class StrictBaseModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ContractParty(StrictBaseModel):
    name: str
    role: str
    description: str


class ImportantTerm(StrictBaseModel):
    term: str
    value: str
    explanation: str
    source_quote: str
    source_location: str


class ContractObservation(StrictBaseModel):
    observation: str
    importance: Literal["low", "medium", "high"]
    explanation: str
    source_quote: str | None
    source_location: str | None


class BatchEvidenceFinding(StrictBaseModel):
    """
    A fact identified from an individual contract batch.
    """

    field_name: str

    value: str

    explanation: str

    source_quote: str

    source_location: str



class ContractConflict(StrictBaseModel):
    """
    Represents contradictory information found in the contract.
    Both claims must retain their original evidence.
    """

    field_name: str

    description: str

    conflicting_values: list[BatchEvidenceFinding]

    resolution_status: Literal[
        "unresolved",
        "resolved",
        "requires_human_review"
    ] = "requires_human_review"


class ContractUnderstanding(StrictBaseModel):
    contract_title: str
    contract_type: str
    contract_purpose: str

    summary: str

    parties: list[ContractParty]

    represented_party: str
    represented_party_role: str

    effective_date: str | None
    expiry_date: str | None
    governing_law: str | None
    jurisdiction: str | None

    important_terms: list[ImportantTerm]

    main_responsibilities: list[str]

    observations: list[ContractObservation]

    missing_information: list[str]

    overall_explanation: str


    conflicts: list[ContractConflict] = Field(
        default_factory=list
    )

    synthesis_notes: list[str] = Field(
        default_factory=list
    )



class UnderstandingBatchResult(StrictBaseModel):
    """
    Partial contract understanding extracted from one batch.
    This is not the final contract-level report.
    """

    contract_title: Optional[str] = None

    contract_type: Optional[str] = None

    contract_purpose: Optional[str] = None

    summary: str

    identified_facts: list[BatchEvidenceFinding] = Field(
        default_factory=list
    )

    parties: list[ContractParty] = Field(
        default_factory=list
    )

    important_terms: list[ImportantTerm] = Field(
        default_factory=list
    )

    main_responsibilities: list[BatchEvidenceFinding] = Field(
        default_factory=list
    )

    observations: list[ContractObservation] = Field(
        default_factory=list
    )

    
