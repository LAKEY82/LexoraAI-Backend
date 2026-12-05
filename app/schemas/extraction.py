
from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class ExtractionChunkResponse(BaseModel):
    chunk_index: int
    source_location: str
    page_number: Optional[int] = None
    text: str


class ExtractionMetadataResponse(BaseModel):
    status: str
    extraction_id: Optional[str] = None
    page_count: Optional[int] = None
    word_count: Optional[int] = None
    chunk_count: Optional[int] = None
    error: Optional[str] = None


class ExtractionResponse(BaseModel):
    contract_id: str
    original_filename: str
    extraction: ExtractionMetadataResponse
    chunks: list[ExtractionChunkResponse]
    total_chunks: int
    skip: int
    limit: int
