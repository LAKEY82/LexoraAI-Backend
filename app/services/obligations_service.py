
# app/services/obligations_service.py

import asyncio
import hashlib
import logging
import re
import unicodedata
from datetime import datetime, timezone
from uuid import uuid4

from app.db.session import get_database

from app.prompts.obligations import (
    OBLIGATIONS_SYSTEM_PROMPT,
    build_obligations_prompt,
)

from app.schemas.obligations import (
    ContractObligation,
    ObligationExtractionResult,
    ObligationEvidenceVerification,
)

from app.services.contract_secgmentation_service import (
    prepare_contract_batches,
)

from app.services.evidence_validation_service import (
    verify_evidence_against_chunks,
)

from app.services.openrouter_service import (
    generate_ai_response,
    OpenRouterError,
    strip_schema_constraints,
)
from app.db.soft_delete import NOT_VOIDED


logger = logging.getLogger(__name__)

DEFAULT_CONCURRENCY = 2
MAX_BATCH_ATTEMPTS = 3

# The full schema's length limits, 500-item cap and date format
# make Gemini reject it as too complex (400 "too many states").
# Send a simpler copy; every response is still validated against
# ObligationExtractionResult, so the limits are still enforced.
OBLIGATIONS_RESPONSE_SCHEMA = strip_schema_constraints(
    ObligationExtractionResult.model_json_schema()
)


class ObligationExtractionError(Exception):
    pass


class ObligationBatchAnalysisError(ObligationExtractionError):

    def __init__(self, failed_batches: list[dict]):
        self.failed_batches = failed_batches

        indexes = [
            item["batch_index"]
            for item in failed_batches
        ]

        super().__init__(
            f"Obligation extraction failed for batches: {indexes}"
        )


def serialize_obligation_document(document: dict) -> dict:
    """
    Drop internal database fields (_id, fingerprint) before a
    document reaches the extra="forbid" API schemas.
    """

    return {
        key: value
        for key, value in document.items()
        if key not in ("_id", "fingerprint")
    }


def normalize_obligation_value(value: str | None) -> str:
    if not value:
        return ""

    value = unicodedata.normalize("NFC", value)
    value = " ".join(value.split())

    return value.casefold()


def build_obligation_fingerprint(
    item: dict,
) -> str:
    """
    Build a stable identity for an extracted obligation.

    Different parties, deadlines, triggers, or source clauses
    remain distinct.
    """

    fields = [
        item.get("responsible_party"),
        item.get("obligation_type"),
        item.get("source_location"),
        item.get("source_quote"),
        item.get("trigger_event"),
        item.get("deadline_type"),
        item.get("deadline_expression"),
        str(item.get("deadline_date") or ""),
        item.get("frequency"),
        item.get("title"),
        item.get("description"),
    ]

    normalized = "|".join(
        normalize_obligation_value(str(value or ""))
        for value in fields
    )

    return hashlib.sha256(
        normalized.encode("utf-8")
    ).hexdigest()


async def analyze_obligation_batch(
    batch: dict,
    contract_name: str,
    semaphore: asyncio.Semaphore,
) -> dict:

    async with semaphore:

        user_prompt = build_obligations_prompt(
            contract_name=contract_name,
            batch=batch,
        )

        validated_result = None

        for attempt in range(1, MAX_BATCH_ATTEMPTS + 1):
            try:
                ai_response = await generate_ai_response(
                    system_prompt=OBLIGATIONS_SYSTEM_PROMPT,
                    user_prompt=user_prompt,
                    response_schema=OBLIGATIONS_RESPONSE_SCHEMA,
                    temperature=0.1,
                    max_tokens=16000,
                )

                if not isinstance(ai_response, dict):
                    raise ValueError(
                        "AI provider did not return structured JSON."
                    )

                validated_result = (
                    ObligationExtractionResult.model_validate(
                        ai_response
                    )
                )

                break

            except (OpenRouterError, ValueError) as exc:

                if attempt == MAX_BATCH_ATTEMPTS:
                    raise

                logger.warning(
                    "Obligation batch %s attempt %s/%s failed: %s",
                    batch["batch_index"],
                    attempt,
                    MAX_BATCH_ATTEMPTS,
                    exc,
                )

        if validated_result is None:
            raise ObligationExtractionError(
                "Batch did not produce a valid extraction result."
            )

        return {
            "batch_index": batch["batch_index"],
            "obligations": [
                item.model_dump(mode="json")
                for item in validated_result.obligations
            ],
        }


async def extract_obligations_from_batches(
    prepared: dict,
    concurrency: int = DEFAULT_CONCURRENCY,
) -> list[dict]:

    if concurrency < 1 or concurrency > 3:
        raise ValueError(
            "Concurrency must be between 1 and 3."
        )

    batches = prepared["batches"]

    if not batches:
        raise ObligationExtractionError(
            "No contract batches are available."
        )

    semaphore = asyncio.Semaphore(concurrency)

    tasks = [
        analyze_obligation_batch(
            batch=batch,
            contract_name=prepared["original_filename"],
            semaphore=semaphore,
        )
        for batch in batches
    ]

    responses = await asyncio.gather(
        *tasks,
        return_exceptions=True,
    )

    failed_batches = []
    all_obligations = []

    for batch, response in zip(batches, responses):

        if isinstance(response, Exception):
            failed_batches.append({
                "batch_index": batch["batch_index"],
                "error_type": type(response).__name__,
                "error": str(response),
            })

        else:
            all_obligations.extend(response["obligations"])

    if failed_batches:
        raise ObligationBatchAnalysisError(
            failed_batches=failed_batches
        )

    return all_obligations


def deduplicate_obligations(
    obligations: list[dict],
) -> list[dict]:

    unique = {}
    result = []

    for item in obligations:
        fingerprint = build_obligation_fingerprint(item)

        if fingerprint in unique:
            continue

        unique[fingerprint] = True

        item["_fingerprint"] = fingerprint

        result.append(item)

    return result


async def load_extraction_chunks(
    contract_id: str,
    user_id: str,
    extraction_id: str,
) -> list[dict]:

    db = get_database()

    cursor = (
        db.contract_chunks
        .find({
            "contract_id": contract_id,
            "user_id": user_id,
            "extraction_id": extraction_id,
        })
        .sort("chunk_index", 1)
    )

    return await cursor.to_list(length=None)


def verify_obligation_evidence(
    obligations: list[dict],
    chunks: list[dict],
) -> list[dict]:

    verified_items = []

    for item in obligations:

        verification = verify_evidence_against_chunks(
            source_quote=item["source_quote"],
            source_location=item["source_location"],
            chunks=chunks,
        )

        evidence = ObligationEvidenceVerification(
            status=verification["status"],
            matched_chunk_indexes=(
                verification["matched_chunk_indexes"]
            ),
            matched_source_locations=(
                verification["matched_source_locations"]
            ),
            matched_page_numbers=(
                verification["matched_page_numbers"]
            ),
            message=verification["message"],
        )

        item["verification"] = evidence.model_dump(mode="json")

        verified_items.append(item)

    return verified_items


async def persist_contract_obligations(
    contract_id: str,
    analysis_id: str,
    extraction_id: str,
    user_id: str,
    obligations: list[dict],
) -> list[dict]:
    """
    Upsert the extracted obligations for one analysis.

    Existing statuses are preserved for matching obligations.
    Obsolete records from an earlier extraction run are removed
    only after all current records have been successfully upserted.
    """

    db = get_database()

    now = datetime.now(timezone.utc)

    persisted = []
    current_fingerprints = []

    for item in obligations:

        fingerprint = item["_fingerprint"]

        current_fingerprints.append(fingerprint)

        existing = await db.contract_obligations.find_one({
            "analysis_id": analysis_id,
            "user_id": user_id,
            "fingerprint": fingerprint,
        })

        obligation_id = (
            existing["obligation_id"]
            if existing
            else str(uuid4())
        )

        created_at = (
            existing["created_at"]
            if existing
            else now
        )

        status = (
            existing.get("status", "pending")
            if existing
            else "pending"
        )

        record = {
            **{
                key: value
                for key, value in item.items()
                if key not in ("_fingerprint",)
            },
            "obligation_id": obligation_id,
            "contract_id": contract_id,
            "analysis_id": analysis_id,
            "extraction_id": extraction_id,
            "user_id": user_id,
            "status": status,
            "created_at": created_at,
            "updated_at": now,
        }

        # fingerprint is internal: ContractObligation forbids
        # unknown fields, so it is added after validation.
        validated = ContractObligation.model_validate(record)

        document = validated.model_dump(mode="python")

        # BSON supports datetime but not Python date objects.
        # Store deadline dates as ISO strings while retaining
        # native datetime objects for database timestamps.
        if document.get("deadline_date") is not None:
            document["deadline_date"] = (
                document["deadline_date"].isoformat()
            )

        document["fingerprint"] = fingerprint

        await db.contract_obligations.update_one(
            {
                "analysis_id": analysis_id,
                "user_id": user_id,
                "fingerprint": fingerprint,
            },
            {
                "$set": {
                    key: value
                    for key, value in document.items()
                    if key not in ("created_at",)
                },
                "$setOnInsert": {
                    "created_at": created_at,
                },
            },
            upsert=True,
        )

        persisted.append(
            serialize_obligation_document(document)
        )

    # Remove obligations no longer present in this completed run.
    # An empty extraction intentionally clears the previous set.
    cleanup_query = {
        "analysis_id": analysis_id,
        "user_id": user_id,
    }

    if current_fingerprints:
        cleanup_query["fingerprint"] = {
            "$nin": current_fingerprints
        }

    await db.contract_obligations.delete_many(cleanup_query)

    return persisted


async def extract_and_store_contract_obligations(
    contract_id: str,
    analysis_id: str,
    user_id: str,
    expected_extraction_id: str | None = None,
    concurrency: int = DEFAULT_CONCURRENCY,
) -> dict:
    """
    Complete obligation extraction, verification, and persistence.
    """

    db = get_database()

    analysis = await db.analyses.find_one({
        **NOT_VOIDED,
        "analysis_id": analysis_id,
        "contract_id": contract_id,
        "user_id": user_id,
    })

    if not analysis:
        raise ObligationExtractionError(
            "Analysis not found."
        )

    if expected_extraction_id and (
        analysis.get("extraction_id") != expected_extraction_id
    ):
        raise ObligationExtractionError(
            "The analysis extraction ID does not match."
        )

    prepared = await prepare_contract_batches(
        contract_id=contract_id,
        user_id=user_id,
    )

    extraction_id = prepared["extraction_id"]

    if extraction_id != analysis.get("extraction_id"):
        raise ObligationExtractionError(
            "The active extraction has changed."
        )

    # 1. Extract from every batch.
    extracted = await extract_obligations_from_batches(
        prepared=prepared,
        concurrency=concurrency,
    )

    # 2. Deduplicate repeated findings.
    unique = deduplicate_obligations(extracted)

    # 3. Load original extracted chunks.
    chunks = await load_extraction_chunks(
        contract_id=contract_id,
        user_id=user_id,
        extraction_id=extraction_id,
    )

    if not chunks:
        raise ObligationExtractionError(
            "Original extraction chunks could not be loaded."
        )

    # 4. Verify every obligation against original evidence.
    verified = verify_obligation_evidence(
        obligations=unique,
        chunks=chunks,
    )

    # 5. Persist only after all AI batches and verification finish.
    persisted = await persist_contract_obligations(
        contract_id=contract_id,
        analysis_id=analysis_id,
        extraction_id=extraction_id,
        user_id=user_id,
        obligations=verified,
    )

    logger.info(
        (
            "Obligation extraction completed | analysis_id=%s | "
            "batches=%s | extracted=%s | unique=%s | persisted=%s"
        ),
        analysis_id,
        prepared["total_batches"],
        len(extracted),
        len(unique),
        len(persisted),
    )

    return {
        "contract_id": contract_id,
        "analysis_id": analysis_id,
        "extraction_id": extraction_id,
        "total_batches": prepared["total_batches"],
        "total_extracted": len(extracted),
        "total_obligations": len(persisted),
        "obligations": persisted,
    }

# Append to app/services/obligations_service.py

async def get_contract_obligations(
    contract_id: str,
    user_id: str,
    skip: int = 0,
    limit: int = 20,
    status_filter: str | None = None,
) -> dict:

    db = get_database()

    contract = await db.contracts.find_one({
        **NOT_VOIDED,
        "contract_id": contract_id,
        "user_id": user_id,
    })

    if not contract:
        raise ObligationExtractionError("Contract not found.")

    query = {
        "contract_id": contract_id,
        "user_id": user_id,
    }

    if status_filter:
        query["status"] = status_filter

    total = await db.contract_obligations.count_documents(query)

    cursor = (
        db.contract_obligations
        .find(query)
        .sort([
            ("created_at", -1),
            ("obligation_id", 1),
        ])
        .skip(skip)
        .limit(limit)
    )

    obligations = await cursor.to_list(length=limit)

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "obligations": [
            serialize_obligation_document(item)
            for item in obligations
        ],
    }


async def get_analysis_obligations(
    analysis_id: str,
    user_id: str,
    skip: int = 0,
    limit: int = 20,
    status_filter: str | None = None,
) -> dict:

    db = get_database()

    analysis = await db.analyses.find_one({
        **NOT_VOIDED,
        "analysis_id": analysis_id,
        "user_id": user_id,
    })

    if not analysis:
        raise ObligationExtractionError("Analysis not found.")

    query = {
        "analysis_id": analysis_id,
        "user_id": user_id,
    }

    if status_filter:
        query["status"] = status_filter

    total = await db.contract_obligations.count_documents(query)

    cursor = (
        db.contract_obligations
        .find(query)
        .sort([
            ("created_at", -1),
            ("obligation_id", 1),
        ])
        .skip(skip)
        .limit(limit)
    )

    obligations = await cursor.to_list(length=limit)

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "obligations": [
            serialize_obligation_document(item)
            for item in obligations
        ],
    }


async def get_obligation_by_id(
    obligation_id: str,
    user_id: str,
) -> dict:

    db = get_database()

    obligation = await db.contract_obligations.find_one({
        **NOT_VOIDED,
        "obligation_id": obligation_id,
        "user_id": user_id,
    })

    if not obligation:
        raise ObligationExtractionError("Obligation not found.")

    return serialize_obligation_document(obligation)


async def update_obligation_status(
    obligation_id: str,
    user_id: str,
    new_status: str,
) -> dict:

    allowed_statuses = {
        "pending",
        "completed",
        "overdue",
        "waived",
    }

    if new_status not in allowed_statuses:
        raise ValueError("Invalid obligation status.")

    db = get_database()

    result = await db.contract_obligations.update_one(
        {
            "obligation_id": obligation_id,
            "user_id": user_id,
        },
        {
            "$set": {
                "status": new_status,
                "updated_at": datetime.now(timezone.utc),
            }
        },
    )

    if result.matched_count != 1:
        raise ObligationExtractionError("Obligation not found.")

    return await get_obligation_by_id(
        obligation_id=obligation_id,
        user_id=user_id,
    )
