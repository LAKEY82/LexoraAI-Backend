
import logging

from app.prompts.understanding_synthesis import (
    UNDERSTANDING_SYNTHESIS_SYSTEM_PROMPT,
    build_understanding_synthesis_prompt
)

from app.schemas.analysis_results import (
    ContractUnderstanding,
    UnderstandingBatchResult
)

from app.services.openrouter_service import (
    generate_ai_response,
    OpenRouterError
)


# Total tries for invalid or truncated AI output.
MAX_SYNTHESIS_ATTEMPTS = 3

logger = logging.getLogger(__name__)


REQUIRED_COMPANY_CONTEXT_FIELDS = [
    "company_name",
    "represented_party_name",
    "business_context"
]


async def synthesize_contract_understanding(
    batch_analysis: dict,
    company_context: dict
) -> dict:
    """
    Combines all successful batch analysis results into
    one validated contract-level understanding.
    """

    if not isinstance(batch_analysis, dict):
        raise ValueError(
            "Batch analysis must be a dictionary."
        )

    if not isinstance(company_context, dict):
        raise ValueError(
            "Company context must be a dictionary."
        )

    # --------------------------------------------------
    # 1. Validate company context
    # --------------------------------------------------

    for field in REQUIRED_COMPANY_CONTEXT_FIELDS:
        if not company_context.get(field):
            raise ValueError(
                f"Missing company context field: {field}"
            )

    # --------------------------------------------------
    # 2. Validate batch analysis metadata
    # --------------------------------------------------

    required_metadata = [
        "contract_id",
        "extraction_id",
        "original_filename",
        "total_batches",
        "successful_batches",
        "results"
    ]

    for field in required_metadata:
        if field not in batch_analysis:
            raise ValueError(
                f"Missing batch analysis field: {field}"
            )

    batch_results = batch_analysis["results"]

    if not isinstance(batch_results, list) or not batch_results:
        raise ValueError(
            "No batch analysis results are available."
        )

    if (
        batch_analysis["total_batches"]
        != len(batch_results)
    ):
        raise ValueError(
            "Cannot synthesize an incomplete batch analysis."
        )

    if (
        batch_analysis["successful_batches"]
        != len(batch_results)
    ):
        raise ValueError(
            "Not all contract batches were successfully analyzed."
        )

    # --------------------------------------------------
    # 3. Validate each batch result using Pydantic
    # --------------------------------------------------

    validated_batches = []

    for batch in batch_results:

        if not isinstance(batch, dict):
            raise ValueError(
                "An invalid batch result was received."
            )

        if "result" not in batch:
            raise ValueError(
                "A batch is missing its analysis result."
            )

        validated_result = (
            UnderstandingBatchResult.model_validate(
                batch["result"]
            )
        )

        validated_batches.append({
            "batch_index": batch["batch_index"],
            "source_locations": batch["source_locations"],
            "result": validated_result.model_dump()
        })

    # --------------------------------------------------
    # 4. Build synthesis prompt
    # --------------------------------------------------

    user_prompt = build_understanding_synthesis_prompt(
        contract_name=batch_analysis["original_filename"],
        company_context=company_context,
        batch_results=validated_batches
    )

    # --------------------------------------------------
    # 5. Request structured AI output
    # --------------------------------------------------

    # Free models sometimes loop or return invalid JSON.
    # These failures are often random, so retry.
    for attempt in range(1, MAX_SYNTHESIS_ATTEMPTS + 1):
        try:
            ai_response = await generate_ai_response(
                system_prompt=UNDERSTANDING_SYNTHESIS_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                response_schema=(
                    ContractUnderstanding.model_json_schema()
                ),
                temperature=0.1,
                max_tokens=32000
            )

            if not isinstance(ai_response, dict):
                raise ValueError(
                    "OpenRouter did not return structured "
                    "synthesis output."
                )

            # ----------------------------------------------
            # 6. Validate final contract understanding
            # ----------------------------------------------

            validated_understanding = (
                ContractUnderstanding.model_validate(ai_response)
            )

            return validated_understanding.model_dump()

        except (OpenRouterError, ValueError) as exc:
            # pydantic.ValidationError is a ValueError.
            if attempt == MAX_SYNTHESIS_ATTEMPTS:
                raise

            logger.warning(
                "Synthesis attempt %s/%s failed, retrying: %s",
                attempt,
                MAX_SYNTHESIS_ATTEMPTS,
                exc,
            )
