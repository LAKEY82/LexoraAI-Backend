
import asyncio
import logging

from app.prompts.understanding_batch import (
    UNDERSTANDING_BATCH_SYSTEM_PROMPT,
    build_understanding_batch_prompt
)

from app.schemas.analysis_results import (
    UnderstandingBatchResult
)

from app.services.openrouter_service import (
    generate_ai_response,
    OpenRouterError
)

from app.services.contract_secgmentation_service import (
    prepare_contract_batches
)


# Limit simultaneous requests to avoid overwhelming
# the free model endpoint or hitting rate limits.
DEFAULT_CONCURRENCY = 2

# Total tries per batch for invalid or truncated AI output.
MAX_BATCH_ATTEMPTS = 3

logger = logging.getLogger(__name__)


class UnderstandingBatchAnalysisError(Exception):
    """
    Raised when one or more contract batches fail analysis.
    """

    def __init__(self, failed_batches: list[dict]):
        self.failed_batches = failed_batches

        failed_indexes = [
            item["batch_index"]
            for item in failed_batches
        ]

        super().__init__(
            f"Understanding analysis failed for batches: "
            f"{failed_indexes}"
        )


async def analyze_single_batch(
    batch: dict,
    contract_name: str,
    total_batches: int,
    semaphore: asyncio.Semaphore
) -> dict:
    """
    Analyze one segmented contract batch using OpenRouter.
    """

    async with semaphore:

        user_prompt = build_understanding_batch_prompt(
            contract_name=contract_name,
            batch_index=batch["batch_index"],
            total_batches=total_batches,
            blocks=batch["blocks"]
        )

        # Free models sometimes loop or return truncated JSON.
        # These failures are often random, so retry the batch.
        for attempt in range(1, MAX_BATCH_ATTEMPTS + 1):
            try:
                ai_response = await generate_ai_response(
                    system_prompt=UNDERSTANDING_BATCH_SYSTEM_PROMPT,
                    user_prompt=user_prompt,
                    response_schema=(
                        UnderstandingBatchResult.model_json_schema()
                    ),
                    temperature=0.1,
                    max_tokens=16000
                )

                # The structured response should be a dictionary.
                if not isinstance(ai_response, dict):
                    raise ValueError(
                        "OpenRouter did not return structured "
                        "JSON output."
                    )

                # Validate the AI response against our schema.
                validated_result = (
                    UnderstandingBatchResult.model_validate(
                        ai_response
                    )
                )
                break

            except (OpenRouterError, ValueError) as exc:
                # pydantic.ValidationError is a ValueError.
                if attempt == MAX_BATCH_ATTEMPTS:
                    raise

                logger.warning(
                    "Batch %s attempt %s/%s failed, retrying: %s",
                    batch["batch_index"],
                    attempt,
                    MAX_BATCH_ATTEMPTS,
                    exc,
                )

        return {
            "batch_index": batch["batch_index"],
            "source_locations": batch["source_locations"],
            "char_count": batch["char_count"],
            "result": validated_result.model_dump()
        }


async def analyze_understanding_batches(
    contract_id: str,
    user_id: str,
    max_chars: int = 12000,
    concurrency: int = DEFAULT_CONCURRENCY
) -> dict:
    """
    Prepare contract batches and analyze them using OpenRouter.

    Returns validated partial understanding results.
    """

    if concurrency < 1 or concurrency > 3:
        raise ValueError(
            "Concurrency must be between 1 and 3."
        )

    # 1. Load and segment the active contract extraction.
    prepared = await prepare_contract_batches(
        contract_id=contract_id,
        user_id=user_id,
        max_chars=max_chars
    )

    batches = prepared["batches"]

    if not batches:
        raise ValueError(
            "No batches are available for AI analysis."
        )

    # 2. Create a semaphore to control simultaneous requests.
    semaphore = asyncio.Semaphore(concurrency)

    # 3. Run all batch requests.
    tasks = [
        analyze_single_batch(
            batch=batch,
            contract_name=prepared["original_filename"],
            total_batches=len(batches),
            semaphore=semaphore
        )
        for batch in batches
    ]

    responses = await asyncio.gather(
        *tasks,
        return_exceptions=True
    )

    # 4. Separate successful results from failures.
    successful_results = []
    failed_batches = []

    for batch, response in zip(batches, responses):

        if isinstance(response, Exception):
            failed_batches.append({
                "batch_index": batch["batch_index"],
                "error_type": type(response).__name__,
                "error": str(response)
            })

        else:
            successful_results.append(response)

    # 5. Do not return an incomplete report as successful.
    if failed_batches:
        raise UnderstandingBatchAnalysisError(
            failed_batches=failed_batches
        )

    # 6. Sort results by their original batch index.
    successful_results.sort(
        key=lambda item: item["batch_index"]
    )

    return {
        "contract_id": prepared["contract_id"],
        "extraction_id": prepared["extraction_id"],
        "original_filename": prepared["original_filename"],
        "total_source_chunks": prepared["total_source_chunks"],
        "total_source_blocks": prepared["total_source_blocks"],
        "total_batches": len(batches),
        "successful_batches": len(successful_results),
        "results": successful_results
    }
