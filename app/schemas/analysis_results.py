
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal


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
