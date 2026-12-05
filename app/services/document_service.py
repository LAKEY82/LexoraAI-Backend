
from pathlib import Path
from uuid import uuid4


from fastapi import UploadFile
from fastapi.concurrency import run_in_threadpool
from app.core.config import settings

from app.utils.file_validation import validate_document
from app.core.supabase import get_supabase


# Maximum allowed upload size: 15 MB
MAX_FILE_SIZE = 15 * 1024 * 1024


# Find the project's root directory.
BASE_DIR = Path(__file__).resolve().parents[2]

# Define where uploaded contracts will be stored.
STORAGE_DIR = BASE_DIR / "storage" / "contracts"


async def save_uploaded_document(file: UploadFile) -> dict:
    """
    Validate and save an uploaded contract.

    Returns document metadata.
    """

    # Get the original filename safely.
    original_filename = Path(
        file.filename or "document"
    ).name

    # Read at most 15 MB + 1 byte.
    content = await file.read(MAX_FILE_SIZE + 1)

    # Validate file size.
    if len(content) > MAX_FILE_SIZE:
        raise ValueError(
            "File size exceeds the 15 MB limit."
        )

    # Validate the actual document.
    content_type = validate_document(
        original_filename,
        content
    )

    # Generate a unique document ID.
    contract_id = str(uuid4())

    # Get the document extension.
    extension = Path(original_filename).suffix.lower()

    # Generate a unique stored filename.
    stored_filename = f"{contract_id}{extension}"

    # Path of the file inside the Supabase bucket.
    storage_path = stored_filename

    # 8. Get Supabase client.
    supabase = get_supabase()

    # 9. Upload the file to Supabase Storage.
    try:

        response = await run_in_threadpool(
            lambda: supabase.storage
            .from_(settings.SUPABASE_BUCKET)
            .upload(
                path=storage_path,
                file=content,
                file_options={
                    "content-type": content_type,
                    "upsert": "false"
                }
            )
        )

    except Exception as error:

        print(f"Supabase upload failed: {error}")

        raise RuntimeError(
            "Unable to upload document to storage."
        )

    # 10. Return document metadata.
    return {
        "contract_id": contract_id,
        "original_filename": original_filename,
        "storage_bucket": settings.SUPABASE_BUCKET,
        "storage_path": storage_path,
        "content_type": content_type,
        "size_bytes": len(content),
        "status": "uploaded"
    }
async def delete_uploaded_document(storage_path: str):
    """
    Delete a document from Supabase Storage.
    """

    supabase = get_supabase()

    await run_in_threadpool(
        lambda: supabase.storage
        .from_(settings.SUPABASE_BUCKET)
        .remove([storage_path])
    )