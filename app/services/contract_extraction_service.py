
import hashlib
from datetime import datetime, timezone
from uuid import uuid4

from starlette.concurrency import run_in_threadpool

from app.db.session import get_database
from app.core.supabase import get_supabase
from app.services.extraction_service import extract_document_content
from app.db.soft_delete import NOT_VOIDED


def utc_now():
    return datetime.now(timezone.utc)


async def extract_contract_document(
    contract_id: str,
    user_id: str
) -> dict:
    """
    Download a user's contract from private Supabase storage,
    extract its content, and persist source blocks in MongoDB.
    """

    db = get_database()

    # 1. Find the contract and enforce ownership.
    contract = await db.contracts.find_one({
        **NOT_VOIDED,
        "contract_id": contract_id,
        "user_id": user_id
    })

    if not contract:
        raise LookupError("Contract not found.")

    extraction = contract.get("extraction", {})

    # 2. Avoid repeating a successful extraction.
    if extraction.get("status") == "completed":
        return {
            "contract_id": contract_id,
            "status": "completed",
            "message": "This contract has already been extracted.",
            "word_count": extraction.get("word_count", 0),
            "page_count": extraction.get("page_count"),
            "chunk_count": extraction.get("chunk_count", 0),
            "needs_ocr": False
        }

    storage = contract["storage"]
    bucket = storage["bucket"]
    path = storage["path"]

    extraction_id = str(uuid4())
    started_at = utc_now()

    # 3. Mark extraction as processing.
    await db.contracts.update_one(
        {
            "contract_id": contract_id,
            "user_id": user_id
        },
        {
            "$set": {
                "status": "extracting",
                "extraction.status": "processing",
                "extraction.error": None,
                "extraction.started_at": started_at,
                "updated_at": started_at
            }
        }
    )

    try:
        # 4. Download the original file from Supabase.
        # Supabase's Python client is synchronous, so run it
        # in a threadpool rather than blocking the async event loop.
        supabase = get_supabase()

        file_bytes = await run_in_threadpool(
            lambda: supabase.storage.from_(bucket).download(path)
        )

        if not file_bytes:
            raise ValueError("The stored contract file is empty.")

        # 5. Calculate a hash for this exact file version.
        file_hash = hashlib.sha256(file_bytes).hexdigest()

        # 6. Extract text using the existing PDF/DOCX engine.
        extracted = extract_document_content(
            file_bytes=file_bytes,
            content_type=contract["content_type"]
        )

        blocks = extracted["blocks"]

        # 7. Handle scanned PDFs separately.
        if extracted["needs_ocr"]:
            await db.contracts.update_one(
                {
                    "contract_id": contract_id,
                    "user_id": user_id
                },
                {
                    "$set": {
                        "status": "needs_ocr",
                        "extraction.status": "needs_ocr",
                        "extraction.text": None,
                        "extraction.word_count": extracted["word_count"],
                        "extraction.page_count": extracted["page_count"],
                        "extraction.chunk_count": 0,
                        "extraction.needs_ocr": True,
                        "extraction.file_hash": file_hash,
                        "extraction.extraction_id": extraction_id,
                        "extraction.error": (
                            "No meaningful selectable text was found. "
                            "OCR processing is required."
                        ),
                        "updated_at": utc_now()
                    }
                }
            )

            return {
                "contract_id": contract_id,
                "status": "needs_ocr",
                "message": "This PDF appears to be scanned and requires OCR.",
                "word_count": extracted["word_count"],
                "page_count": extracted["page_count"],
                "chunk_count": 0,
                "needs_ocr": True
            }

        if not extracted["text"].strip():
            raise ValueError("No text could be extracted from this document.")

        # 8. Prepare MongoDB chunk documents.
        chunk_documents = []

        for index, block in enumerate(blocks):
            block_text = block.get("text", "").strip()

            if not block_text:
                continue

            chunk_documents.append({
                "contract_id": contract_id,
                "user_id": user_id,
                "extraction_id": extraction_id,
                "chunk_index": index,
                "source_location": block["source_location"],
                "page_number": block.get("page_number"),
                "text": block_text,
                "content_hash": hashlib.sha256(
                    block_text.encode("utf-8")
                ).hexdigest(),
                "created_at": utc_now()
            })

        if not chunk_documents:
            raise ValueError("No usable text blocks were extracted.")

        # 9. Persist the new extraction version.
        await db.contract_chunks.insert_many(chunk_documents)

        # 10. Mark this extraction version as completed.
        completed_at = utc_now()

        update_result = await db.contracts.update_one(
            {
                "contract_id": contract_id,
                "user_id": user_id
            },
            {
                "$set": {
                    "status": "extracted",
                    "extraction.status": "completed",
                    "extraction.text": None,
                    "extraction.word_count": extracted["word_count"],
                    "extraction.page_count": extracted["page_count"],
                    "extraction.chunk_count": len(chunk_documents),
                    "extraction.needs_ocr": False,
                    "extraction.file_hash": file_hash,
                    "extraction.extraction_id": extraction_id,
                    "extraction.error": None,
                    "extraction.completed_at": completed_at,
                    "updated_at": completed_at
                }
            }
        )

        if update_result.matched_count != 1:
            raise RuntimeError("Contract record could not be updated.")

        # 11. Remove older extraction versions only after the new
        # version has been successfully saved and activated.
        await db.contract_chunks.delete_many({
            "contract_id": contract_id,
            "user_id": user_id,
            "extraction_id": {"$ne": extraction_id}
        })

        return {
            "contract_id": contract_id,
            "status": "completed",
            "message": "Contract extracted successfully.",
            "word_count": extracted["word_count"],
            "page_count": extracted["page_count"],
            "chunk_count": len(chunk_documents),
            "needs_ocr": False
        }

    except Exception as exc:
        # Remove incomplete chunks belonging to this attempt.
        # (Only this attempt's chunks: a previous successful
        # extraction must survive a failed retry.)
        try:
            await db.contract_chunks.delete_many({
                "contract_id": contract_id,
                "user_id": user_id,
                "extraction_id": extraction_id
            })
        except Exception as cleanup_error:
            print(
                f"Warning: Failed to delete incomplete chunks for contract "
                f"{contract_id}: {cleanup_error}"
            )

        # Do not expose provider credentials or internal errors
        # through the public API.
        await db.contracts.update_one(
            {
                "contract_id": contract_id,
                "user_id": user_id
            },
            {
                "$set": {
                    "status": "extraction_failed",
                    "extraction.status": "failed",
                    "extraction.error": str(exc)[:500],
                    "extraction.failed_at": utc_now(),
                    "updated_at": utc_now()
                }
            }
        )

        raise
