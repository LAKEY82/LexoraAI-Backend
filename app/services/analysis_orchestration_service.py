
from datetime import datetime, timezone

from app.db.session import get_database

from app.services.understanding_batch_service import (
    analyze_understanding_batches,
)

from app.services.understanding_synthesis_service import (
    synthesize_contract_understanding,
)

from app.services.evidence_validation_service import (
    validate_contract_evidence,
    attach_risk_evidence_verification,
)

from app.services.risk_scoring_service import (
    score_contract_risks,
    calculate_overall_risk_level,
)


class AnalysisNotFoundError(Exception):
    pass


class AnalysisAlreadyProcessingError(Exception):
    pass


class AnalysisExecutionError(Exception):
    pass


async def run_contract_analysis(
    analysis_id: str,
    user_id: str,
) -> dict:
    """
    Execute the complete contract analysis pipeline.

    The analysis must belong to the supplied user and
    must currently have queued status.
    """

    db = get_database()

    # --------------------------------------------------
    # 1. Load the analysis
    # --------------------------------------------------

    analysis = await db.analyses.find_one({
        "analysis_id": analysis_id,
        "user_id": user_id,
    })

    if not analysis:
        raise AnalysisNotFoundError(
            "Analysis not found."
        )

    if analysis["status"] == "completed":
        return analysis

    if analysis["status"] == "processing":
        raise AnalysisAlreadyProcessingError(
            "This analysis is already being processed."
        )

    if analysis["status"] != "queued":
        raise AnalysisExecutionError(
            "Only queued analyses can be processed."
        )

    # --------------------------------------------------
    # 2. Atomically claim the queued analysis
    # --------------------------------------------------

    now = datetime.now(timezone.utc)

    claim_result = await db.analyses.update_one(
        {
            "analysis_id": analysis_id,
            "user_id": user_id,
            "status": "queued",
        },
        {
            "$set": {
                "status": "processing",
                "updated_at": now,
                "error": None,
            }
        },
    )

    if claim_result.modified_count != 1:
        latest = await db.analyses.find_one({
            "analysis_id": analysis_id,
            "user_id": user_id,
        })

        if latest and latest["status"] == "completed":
            return latest

        raise AnalysisAlreadyProcessingError(
            "This analysis could not be claimed for processing."
        )

    stage = "initialization"

    try:
        # --------------------------------------------------
        # 3. Verify the contract and extraction version
        # --------------------------------------------------

        stage = "contract verification"

        contract = await db.contracts.find_one({
            "contract_id": analysis["contract_id"],
            "user_id": user_id,
        })

        if not contract:
            raise ValueError(
                "The associated contract could not be found."
            )

        extraction = contract.get("extraction", {})

        if extraction.get("status") != "completed":
            raise ValueError(
                "The contract extraction is not completed."
            )

        if (
            extraction.get("extraction_id")
            != analysis["extraction_id"]
        ):
            raise ValueError(
                "The contract extraction has changed since "
                "this analysis was created."
            )

        # --------------------------------------------------
        # 4. Analyze the contract in batches
        # --------------------------------------------------

        stage = "batch understanding"

        batch_analysis = await analyze_understanding_batches(
            contract_id=analysis["contract_id"],
            user_id=user_id,
        )

        # The batch service loads the active extraction.
        # Confirm it is the version saved in this analysis.
        if (
            batch_analysis["extraction_id"]
            != analysis["extraction_id"]
        ):
            raise ValueError(
                "The extraction version changed during analysis."
            )

        # --------------------------------------------------
        # 5. Synthesize the batch results
        # --------------------------------------------------

        stage = "understanding synthesis"

        understanding = await synthesize_contract_understanding(
            batch_analysis=batch_analysis,
            company_context=analysis["company_context"],
        )

        # --------------------------------------------------
        # 6. Verify all evidence against source chunks
        # --------------------------------------------------

        stage = "evidence validation"

        evidence_validation = await validate_contract_evidence(
            contract_id=analysis["contract_id"],
            user_id=user_id,
            extraction_id=analysis["extraction_id"],
            understanding=understanding,
        )

        # --------------------------------------------------
        # 7. Attach evidence verification to risks
        # --------------------------------------------------

        understanding = attach_risk_evidence_verification(
            understanding=understanding,
            validation_result=evidence_validation,
        )

        # --------------------------------------------------
        # 8. Calculate deterministic risk scores
        # --------------------------------------------------

        stage = "risk scoring"

        scored_risks = score_contract_risks(
            understanding.get("risks", [])
        )

        understanding["risks"] = scored_risks

        overall_risk = calculate_overall_risk_level(
            scored_risks
        )

        # --------------------------------------------------
        # 9. Assemble the final analysis result
        # --------------------------------------------------

        result = {
            "contract_id": analysis["contract_id"],
            "extraction_id": analysis["extraction_id"],
            "analysis_type": analysis["analysis_type"],

            "understanding": understanding,

            "evidence_validation": evidence_validation,

            "risk_summary": overall_risk,

            "processing_metadata": {
                "total_batches": batch_analysis["total_batches"],
                "successful_batches": batch_analysis[
                    "successful_batches"
                ],
                "total_source_chunks": batch_analysis[
                    "total_source_chunks"
                ],
                "total_source_blocks": batch_analysis[
                    "total_source_blocks"
                ],
            },
        }

        # --------------------------------------------------
        # 10. Persist the completed analysis
        # --------------------------------------------------

        completed_at = datetime.now(timezone.utc)

        await db.analyses.update_one(
            {
                "analysis_id": analysis_id,
                "user_id": user_id,
                "status": "processing",
            },
            {
                "$set": {
                    "status": "completed",
                    "result": result,
                    "error": None,
                    "updated_at": completed_at,
                    "completed_at": completed_at,
                }
            },
        )

        return await db.analyses.find_one({
            "analysis_id": analysis_id,
            "user_id": user_id,
        })

    except Exception:
        # Do not expose provider errors, prompts, or internal
        # exception details through the user's analysis result.

        failed_at = datetime.now(timezone.utc)

        await db.analyses.update_one(
            {
                "analysis_id": analysis_id,
                "user_id": user_id,
                "status": "processing",
            },
            {
                "$set": {
                    "status": "failed",
                    "error": (
                        f"Analysis failed during {stage}. "
                        "Please try again."
                    ),
                    "updated_at": failed_at,
                    # "completed_at": failed_at,
                }
            },
        )

        return await db.analyses.find_one({
            "analysis_id": analysis_id,
            "user_id": user_id,
        })
