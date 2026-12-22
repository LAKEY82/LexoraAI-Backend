from datetime import datetime

from pydantic import BaseModel


class ContractUploadResponse(BaseModel):

    contract_id: str

    original_filename: str

    storage_bucket: str

    storage_path: str

    content_type: str

    size_bytes: int

    status: str

class ContractListResponse(BaseModel):

    contracts: list[ContractUploadResponse]

    total: int

    limit: int

    skip: int


class ContractVoidedCounts(BaseModel):

    analyses: int

    obligations: int

    lifecycle_records: int


class ContractDeleteResponse(BaseModel):

    contract_id: str

    original_filename: str

    voided: bool

    voided_at: datetime

    voided_records: ContractVoidedCounts
