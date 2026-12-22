
import asyncio
import hashlib
import json
import logging
import re
import unicodedata

from datetime import date, datetime, timezone
from uuid import uuid4

from app.db.session import get_database

from app.prompts.lifecycle import (
    LIFECYCLE_SYSTEM_PROMPT,
    build_lifecycle_prompt,
)

from app.schemas.lifecycle import (
    DURATION_PATTERN,
    IMMEDIATE_PATTERN,
    ContractLifecycleExtractionResult,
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

LIFECYCLE_RESPONSE_SCHEMA = strip_schema_constraints(
    ContractLifecycleExtractionResult.model_json_schema()
)


class LifecycleExtractionError(Exception):
    pass


class LifecycleBatchAnalysisError(LifecycleExtractionError):
    def __init__(self, failed_batches: list[dict]):
        self.failed_batches = failed_batches

        super().__init__(
            "Lifecycle extraction failed for batches: "
            + ", ".join(
                str(item["batch_index"]) for item in failed_batches
            )
        )


def serialize_lifecycle_document(document: dict) -> dict:
    document.pop("_id", None)
    document.pop("fingerprint", None)
    # Internal; the API response does not include it.
    document.pop("user_id", None)
    return document


def normalize_lifecycle_value(value: str) -> str:
    return " ".join(
        unicodedata.normalize("NFC", value).split()
    ).casefold()


def make_lifecycle_fingerprint(
    record_type: str,
    data: dict,
) -> str:
    normalized = {
        "record_type": record_type,
        "data": data,
    }

    serialized = json.dumps(
        normalized,
        sort_keys=True,
        ensure_ascii=False,
        default=str,
    )

    return hashlib.sha256(
        serialized.encode("utf-8")
    ).hexdigest()


def to_mongo_value(value):
    if isinstance(value, date) and not isinstance(value, datetime):
        return value.isoformat()

    if isinstance(value, datetime):
        return value

    if isinstance(value, dict):
        return {
            key: to_mongo_value(item)
            for key, item in value.items()
        }

    if isinstance(value, list):
        return [
            to_mongo_value(item)
            for item in value
        ]

    return value


async def analyze_lifecycle_batch(
    batch: dict,
    contract_name: str,
    semaphore: asyncio.Semaphore,
) -> dict:
    async with semaphore:
        prompt = build_lifecycle_prompt(
            contract_name=contract_name,
            batch=batch,
        )

        last_error = None

        for attempt in range(MAX_BATCH_ATTEMPTS):
            try:
                response = await generate_ai_response(
                    system_prompt=LIFECYCLE_SYSTEM_PROMPT,
                    user_prompt=prompt,
                    response_schema=LIFECYCLE_RESPONSE_SCHEMA,
                    temperature=0.1,
                    max_tokens=12000,
                )

                if not isinstance(response, dict):
                    raise ValueError(
                        "Lifecycle AI response must be an object."
                    )

                validated = ContractLifecycleExtractionResult.model_validate(
                    response
                )

                return {
                    "batch_index": batch["batch_index"],
                    "result": validated.model_dump(mode="json"),
                }

            except (OpenRouterError, ValueError) as exc:
                last_error = exc

                logger.warning(
                    "Lifecycle batch %s failed on attempt %s: %s",
                    batch.get("batch_index"),
                    attempt + 1,
                    exc,
                )

        raise LifecycleExtractionError(
            f"Lifecycle batch {batch.get('batch_index')} failed: "
            f"{last_error}"
        )


async def extract_lifecycle_batches(
    prepared: dict,
    concurrency: int = DEFAULT_CONCURRENCY,
) -> list[dict]:
    if concurrency < 1 or concurrency > 3:
        raise ValueError("Concurrency must be between 1 and 3.")

    batches = prepared.get("batches", [])

    if not batches:
        raise LifecycleExtractionError(
            "No contract batches are available for lifecycle extraction."
        )

    semaphore = asyncio.Semaphore(concurrency)

    tasks = [
        analyze_lifecycle_batch(
            batch=batch,
            contract_name=prepared.get("original_filename", "Contract"),
            semaphore=semaphore,
        )
        for batch in batches
    ]

    results = await asyncio.gather(
        *tasks,
        return_exceptions=True,
    )

    failed_batches = []
    successful_results = []

    for index, result in enumerate(results):
        if isinstance(result, Exception):
            failed_batches.append({
                "batch_index": batches[index].get("batch_index", index),
                "error_type": type(result).__name__,
                "error": str(result),
            })
        else:
            successful_results.append(result)

    if failed_batches:
        raise LifecycleBatchAnalysisError(failed_batches)

    return successful_results


RENEWAL_TITLES = {
    "renewal": "Renewal terms",
    "renewal_notice": "Renewal notice",
    "renewal_condition": "Renewal condition",
}

_PRICE_CHANGE = re.compile(
    # "increase the Monthly Service Fee" or "the Charges will be increased".
    r"\b(increase|adjust|index|raise)\w*\b[^.]*"
    r"\b(fee|price|charge|rate|cost)s?\b"
    r"|\b(fee|price|charge|rate|cost)s?\b[^.]*"
    r"\b(increase|adjust|index|raise)\w*\b",
    re.IGNORECASE,
)

# How the contract renews or is stopped from renewing. Merely naming a
# renewal ("upon renewal", "before the Agreement renews", "Renewal Term")
# is not enough, because price clauses use those words for timing.
_RENEWAL_MECHANICS = re.compile(
    r"\brenews?\s+(?:automatically|for)\b"
    r"|\bautomatic(?:ally)?\s+renew"
    r"|\b(?:shall|will|is)\s+(?:be\s+)?(?:automatically\s+)?renewed\b"
    r"|\bsuccessive\s+(?:renewal\s+)?(?:periods?|terms?)\b"
    r"|\bnon-renewal\b"
    r"|\b(?:prevent|avoid)\w*\s+(?:the\s+)?(?:automatic\s+)?renewal\b"
    r"|\bnot\s+to\s+renew\b",
    re.IGNORECASE,
)


def is_price_adjustment(quote: str) -> bool:
    """
    A clause about changing prices at renewal (e.g. "may increase the
    Monthly Service Fee ... before the expiry of the then-current term")
    is not a renewal provision, even though it mentions renewal.

    A backstop only: the prompt does the classifying. A clause that
    changes prices AND states how the contract renews is kept.
    """

    return bool(
        _PRICE_CHANGE.search(quote or "")
        and not _RENEWAL_MECHANICS.search(quote or "")
    )


def flatten_lifecycle_results(
    batch_results: list[dict],
) -> list[dict]:
    """
    Preserve facts found in different batches independently.

    This intentionally does not choose one date or term when different
    batches contain different supported provisions.
    """

    records = []

    list_fields = {
        "effective_dates": ("effective_date", "Effective date"),
        "commencement_dates": (
            "commencement_date",
            "Commencement date",
        ),
        "initial_terms": ("initial_term", "Initial term"),
        "expiry_dates": ("expiry_date", "Expiry date"),
    }

    for batch_result in batch_results:
        result = batch_result["result"]

        for field, (record_type, title) in list_fields.items():
            for value in result.get(field) or []:
                records.append({
                    "record_type": record_type,
                    "title": title,
                    "data": value,
                })

        for item in result.get("renewal_terms", []):
            if is_price_adjustment(item.get("source_quote", "")):
                logger.info(
                    "Lifecycle: dropped a price adjustment "
                    "extracted as a renewal term."
                )
                continue

            records.append({
                "record_type": "renewal",
                "title": RENEWAL_TITLES.get(
                    item.get("provision_category"), "Renewal terms"
                ),
                "data": item,
            })

        for item in result.get("termination_rights", []):
            records.append({
                "record_type": "termination_right",
                "title": "Termination right",
                "data": item,
            })

        for item in result.get("extension_options", []):
            records.append({
                "record_type": "extension_option",
                "title": "Extension option",
                "data": item,
            })

    return records


async def load_lifecycle_chunks(
    contract_id: str,
    user_id: str,
    extraction_id: str,
) -> list[dict]:
    db = get_database()

    cursor = db.contract_chunks.find({
        "contract_id": contract_id,
        "user_id": user_id,
        "extraction_id": extraction_id,
    }).sort("chunk_index", 1)

    return await cursor.to_list(length=None)


# ---------- Field-level evidence ----------

# The values that reminders and dashboards rely on, per record type.
KEY_FIELDS = {
    "effective_date": ("date_value", "date_expression"),
    "commencement_date": ("date_value", "date_expression"),
    "expiry_date": ("date_value", "date_expression"),
    "initial_term": ("duration_expression",),
    "extension_option": ("duration_expression",),
    "renewal": ("renewal_period", "renewal_notice_period", "notice_method"),
    "termination_right": (
        "notice_period",
        "cure_period",
        "notice_method",
        "termination_timing",
    ),
}

_DURATION = DURATION_PATTERN.pattern
_GAP = r"[^.;]{0,60}?"

# What the quote must say for each termination_timing. Each one checks
# the timing itself: a notice or cure period extracted elsewhere in the
# record is not enough.
TIMING_PATTERNS = {
    # "with immediate effect", "may terminate immediately",
    # "may immediately terminate", "forthwith". Not "must immediately
    # return all data" after a termination on notice.
    "immediate": re.compile(
        r"\bimmediate\s+effect\b"
        r"|\beffective\s+immediately\b"
        r"|\bforthwith\b"
        r"|\bterminat\w*(?:(?!notice|days?|months?)[^.;]){0,60}?"
        r"\bimmediately\b"
        r"|\bimmediately\s+(?:\w+\s+){0,3}?terminat",
        re.IGNORECASE,
    ),
    # "on 90 days' written notice", "by giving notice of 30 days".
    "after_notice": re.compile(
        rf"(?:{_DURATION}){_GAP}\bnotice\b"
        rf"|\bnotice\b{_GAP}(?:{_DURATION})",
        re.IGNORECASE,
    ),
    # "is not remedied within 30 days", "a 14-day cure period".
    "after_cure_period": re.compile(
        rf"\b(?:remed|cure|rectif)\w*{_GAP}(?:{_DURATION})"
        rf"|(?:{_DURATION}){_GAP}\b(?:remed|cure|rectif)\w*",
        re.IGNORECASE,
    ),
}


def should_check(field_name: str, value) -> bool:
    if value in (None, ""):
        return False

    # "not_specified" claims nothing, so there is nothing to check.
    if field_name == "termination_timing":
        return value in TIMING_PATTERNS

    return True

_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
    "twelve": 12, "fourteen": 14, "fifteen": 15, "twenty": 20,
    "thirty": 30, "forty five": 45, "forty-five": 45, "sixty": 60,
    "ninety": 90,
}

_STOP_WORDS = {
    "the", "and", "of", "by", "to", "a", "an", "on", "in", "at", "or",
    "any", "its", "this", "that", "from", "with", "for", "each",
}

_MONTHS = (
    "january|february|march|april|may|june|july|august|september|"
    "october|november|december"
)


def _clean(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").casefold()
    text = re.sub(r"[\u2018\u2019'\u201c\u201d\"]", "", text)
    return " ".join(text.split())


def _durations(text: str) -> set[tuple[int, str]]:
    found = set()

    for number, unit in DURATION_PATTERN.findall(_clean(text)):
        number = number.replace("-", " ")
        value = int(number) if number.isdigit() else _NUMBER_WORDS[number]
        found.add((value, unit))

    return found


def _dates(text: str) -> set[str]:
    text = _clean(text)
    found = set(re.findall(r"\b\d{4}-\d{2}-\d{2}\b", text))

    patterns = (
        (rf"\b(\d{{1,2}})(?:st|nd|rd|th)? ({_MONTHS}) (\d{{4}})\b", "%d %B %Y"),
        (rf"\b({_MONTHS}) (\d{{1,2}})(?:st|nd|rd|th)?,? (\d{{4}})\b", "%B %d %Y"),
    )

    for pattern, layout in patterns:
        for match in re.findall(pattern, text):
            try:
                found.add(
                    datetime.strptime(" ".join(match), layout)
                    .date()
                    .isoformat()
                )
            except ValueError:
                continue

    return found


def _words(text: str) -> set[str]:
    return {
        word.rstrip("s")
        for word in re.findall(r"[a-z0-9]+", _clean(text))
        if word not in _STOP_WORDS
    }


def value_is_supported(field_name: str, value: str, quote: str) -> bool:
    """Does the quote actually state this value?"""

    if field_name == "date_value":
        return str(value) in _dates(quote)

    if field_name == "termination_timing":
        pattern = TIMING_PATTERNS.get(value)
        return bool(pattern and pattern.search(quote))

    durations = _durations(value)
    if durations:
        return durations <= _durations(quote)

    if IMMEDIATE_PATTERN.search(value):
        return bool(IMMEDIATE_PATTERN.search(quote))

    words = _words(value)
    return bool(words) and words <= _words(quote)


def verify_field(
    field_name: str,
    value: str,
    record: dict,
    chunks: list[dict],
) -> dict:
    """
    Check one value against the quote given for it, or else against
    the provision's own quote. The quote must be in the contract AND
    must state the value.
    """

    data = record["data"]

    candidates = [
        item
        for item in data.get("field_evidence") or []
        if item.get("field_name") == field_name
    ]
    candidates.append({
        "source_quote": data.get("source_quote"),
        "source_location": data.get("source_location"),
    })

    first = None
    unsupported = None

    for candidate in candidates:
        check = verify_evidence_against_chunks(
            source_quote=candidate.get("source_quote"),
            source_location=candidate.get("source_location"),
            chunks=chunks,
        )

        entry = {
            "field_name": field_name,
            "extracted_value": str(value),
            "source_quote": candidate.get("source_quote"),
            "source_location": candidate.get("source_location"),
        }

        if check["status"] not in ("verified", "normalized_match"):
            first = first or {
                **entry,
                "verification_status": (
                    "ambiguous"
                    if check["status"] == "ambiguous"
                    else "not_found"
                ),
            }
            continue

        if value_is_supported(field_name, str(value), entry["source_quote"]):
            return {
                **entry,
                "verification_status": check["status"],
            }

        unsupported = unsupported or {
            **entry,
            "verification_status": "unsupported_value",
        }

    return unsupported or first


def verify_record_fields(record: dict, chunks: list[dict]) -> list[dict]:
    return [
        verify_field(field_name, record["data"][field_name], record, chunks)
        for field_name in KEY_FIELDS.get(record["record_type"], ())
        if should_check(field_name, record["data"].get(field_name))
    ]


async def verify_lifecycle_records(
    records: list[dict],
    chunks: list[dict],
) -> list[dict]:
    verified_records = []

    for record in records:
        data = record["data"]

        source_quote = data.get("source_quote")
        source_location = data.get("source_location")

        if not source_quote or not source_location:
            raise LifecycleExtractionError(
                "A lifecycle fact is missing its source evidence."
            )

        verification = verify_evidence_against_chunks(
            source_quote=source_quote,
            source_location=source_location,
            chunks=chunks,
        )

        record["evidence_verification"] = verification

        field_evidence = verify_record_fields(record, chunks)
        record["field_evidence"] = field_evidence
        record["fields_verified"] = all(
            item["verification_status"] in ("verified", "normalized_match")
            for item in field_evidence
        )

        # The checked entries replace the AI's unchecked ones.
        record["data"] = {
            key: value
            for key, value in data.items()
            if key != "field_evidence"
        }

        verified_records.append(record)

    return verified_records


async def persist_lifecycle_records(
    contract_id: str,
    analysis_id: str,
    extraction_id: str,
    user_id: str,
    records: list[dict],
) -> list[dict]:
    db = get_database()
    collection = db.contract_lifecycle

    now = datetime.now(timezone.utc)
    persisted = []
    active_fingerprints = set()

    for item in records:
        record_type = item["record_type"]
        data = to_mongo_value(item["data"])
        verification = to_mongo_value(
            item["evidence_verification"]
        )

        fingerprint = make_lifecycle_fingerprint(
            record_type=record_type,
            data=data,
        )

        # The same provision found in two batches is stored once,
        # so the count matches what is in the database.
        if fingerprint in active_fingerprints:
            continue

        active_fingerprints.add(fingerprint)

        existing = await collection.find_one({
            "analysis_id": analysis_id,
            "user_id": user_id,
            "fingerprint": fingerprint,
        })

        lifecycle_record_id = (
            existing.get("lifecycle_record_id")
            if existing
            else str(uuid4())
        )

        created_at = (
            existing.get("created_at")
            if existing
            else now
        )

        document = {
            "lifecycle_record_id": lifecycle_record_id,
            "contract_id": contract_id,
            "analysis_id": analysis_id,
            "extraction_id": extraction_id,
            "user_id": user_id,
            "record_type": record_type,
            "title": item["title"],
            "data": data,
            "evidence_verification": verification,
            "field_evidence": to_mongo_value(item.get("field_evidence", [])),
            "fields_verified": item.get("fields_verified"),
            "fingerprint": fingerprint,
            "created_at": created_at,
            "updated_at": now,
        }

        await collection.update_one(
            {
                "analysis_id": analysis_id,
                "user_id": user_id,
                "fingerprint": fingerprint,
            },
            {
                "$set": {
                    key: value
                    for key, value in document.items()
                    if key != "created_at"
                },
                "$setOnInsert": {
                    "created_at": created_at,
                },
            },
            upsert=True,
        )

        persisted.append(
            serialize_lifecycle_document(document.copy())
        )

    # Remove records no longer present in this completed extraction.
    # This runs only after all batches and evidence checks succeeded.
    obsolete_query = {
        "analysis_id": analysis_id,
        "user_id": user_id,
    }

    if active_fingerprints:
        obsolete_query["fingerprint"] = {
            "$nin": list(active_fingerprints)
        }

    await collection.delete_many(obsolete_query)

    return persisted


async def extract_and_store_contract_lifecycle(
    contract_id: str,
    analysis_id: str,
    user_id: str,
    expected_extraction_id: str | None = None,
    concurrency: int = DEFAULT_CONCURRENCY,
) -> dict:
    db = get_database()

    analysis = await db.analyses.find_one({
        **NOT_VOIDED,
        "analysis_id": analysis_id,
        "contract_id": contract_id,
        "user_id": user_id,
    })

    if not analysis:
        raise LifecycleExtractionError("Analysis not found.")

    extraction_id = analysis.get("extraction_id")

    if not extraction_id:
        raise LifecycleExtractionError(
            "Analysis does not contain an extraction ID."
        )

    if (
        expected_extraction_id
        and extraction_id != expected_extraction_id
    ):
        raise LifecycleExtractionError(
            "The contract extraction has changed since this analysis."
        )

    prepared = await prepare_contract_batches(
        contract_id=contract_id,
        user_id=user_id,
    )

    if prepared.get("extraction_id") != extraction_id:
        raise LifecycleExtractionError(
            "The prepared contract batches do not match the analysis extraction."
        )

    batch_results = await extract_lifecycle_batches(
        prepared=prepared,
        concurrency=concurrency,
    )

    records = flatten_lifecycle_results(batch_results)

    chunks = await load_lifecycle_chunks(
        contract_id=contract_id,
        user_id=user_id,
        extraction_id=extraction_id,
    )

    if not chunks:
        raise LifecycleExtractionError(
            "Original contract chunks could not be found."
        )

    verified_records = await verify_lifecycle_records(
        records=records,
        chunks=chunks,
    )

    persisted = await persist_lifecycle_records(
        contract_id=contract_id,
        analysis_id=analysis_id,
        extraction_id=extraction_id,
        user_id=user_id,
        records=verified_records,
    )

    # A manual re-extraction replaces the records, so the completed
    # analysis's summary must follow. During the analysis itself the
    # result doesn't exist yet; the pipeline writes the summary then.
    await db.analyses.update_one(
        {
            "analysis_id": analysis_id,
            "user_id": user_id,
            "status": "completed",
        },
        {
            "$set": {
                "result.lifecycle_summary": {
                    "total_records": len(persisted),
                    "total_batches": len(batch_results),
                },
                "updated_at": datetime.now(timezone.utc),
            }
        },
    )

    return {
        "contract_id": contract_id,
        "analysis_id": analysis_id,
        "extraction_id": extraction_id,
        "total_batches": len(batch_results),
        "total_extracted": len(records),
        "total_records": len(persisted),
        "records": persisted,
    }


async def get_contract_lifecycle(
    contract_id: str,
    user_id: str,
    skip: int = 0,
    limit: int = 20,
    record_type: str | None = None,
) -> dict:
    db = get_database()

    contract = await db.contracts.find_one({
        **NOT_VOIDED,
        "contract_id": contract_id,
        "user_id": user_id,
    })

    if not contract:
        raise LifecycleExtractionError("Contract not found.")

    query = {
        "contract_id": contract_id,
        "user_id": user_id,
    }

    if record_type:
        query["record_type"] = record_type

    total = await db.contract_lifecycle.count_documents(query)

    cursor = (
        db.contract_lifecycle.find(query)
        .sort([
            ("created_at", -1),
            ("lifecycle_record_id", 1),
        ])
        .skip(skip)
        .limit(limit)
    )

    records = await cursor.to_list(length=limit)

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "records": [
            serialize_lifecycle_document(item)
            for item in records
        ],
    }


async def get_analysis_lifecycle(
    analysis_id: str,
    user_id: str,
    skip: int = 0,
    limit: int = 20,
    record_type: str | None = None,
) -> dict:
    db = get_database()

    analysis = await db.analyses.find_one({
        **NOT_VOIDED,
        "analysis_id": analysis_id,
        "user_id": user_id,
    })

    if not analysis:
        raise LifecycleExtractionError("Analysis not found.")

    query = {
        "analysis_id": analysis_id,
        "user_id": user_id,
    }

    if record_type:
        query["record_type"] = record_type

    total = await db.contract_lifecycle.count_documents(query)

    cursor = (
        db.contract_lifecycle.find(query)
        .sort([
            ("created_at", -1),
            ("lifecycle_record_id", 1),
        ])
        .skip(skip)
        .limit(limit)
    )

    records = await cursor.to_list(length=limit)

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "records": [
            serialize_lifecycle_document(item)
            for item in records
        ],
    }
