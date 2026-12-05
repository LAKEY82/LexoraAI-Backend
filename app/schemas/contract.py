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