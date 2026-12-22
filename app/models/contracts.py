from datetime import datetime, timezone
from typing import Optional


def create_contract_document(
    contract_id: str,
    original_filename: str,
    storage_bucket: str,
    storage_path: str,
    content_type: str,
    size_bytes: int,
    user_id: Optional[str] = None
) -> dict:
    """
    Build a MongoDB contract document.
    """

    now = datetime.now(timezone.utc)

    return {
        "contract_id": contract_id,

        "user_id": user_id,

        "original_filename": original_filename,

        "storage": {
            "provider": "supabase",
            "bucket": storage_bucket,
            "path": storage_path
        },

        "content_type": content_type,

        "size_bytes": size_bytes,

        "status": "uploaded",

        # Soft delete: True once the user deletes the contract.
        "voided": False,

        "voided_at": None,

        "extraction": {
            "status": "pending",
            "text": None,
            "page_count": None,
            "error": None
        },

        "created_at": now,

        "updated_at": now
    }