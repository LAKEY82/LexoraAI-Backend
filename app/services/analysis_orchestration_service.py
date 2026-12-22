
import logging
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

from app.services.risk_coverage_service import (
    validate_clause_risk_coverage,
)

from app.services.party_validation_service import (
    validate_represented_party,
)
from app.services.risk_register_service import build_risk_register

from app.services.conflict_intelligence_service import (
    build_conflict_report,
)

from app.services.cross_batch_conflict_service import (
    detect_cross_batch_conflicts,
)

from app.services.conflict_merge_service import (
    merge_contract_conflicts,
)

from app.services.obligations_service import (
    extract_and_store_contract_obligations,
)

from app.services.lifecycle_service import (
    extract_and_store_contract_lifecycle,
)

logger = logging.getLogger(__name__)


class AnalysisNotFoundError(Exception):
    pass


class AnalysisAlreadyProcessingError(Exception):
    pass


class AnalysisExecutionError(Exception):
    pass

async def update_analysis_progress(
    db,
    analysis_id: str,
    user_id: str,
    current_stage: str,
    stage_label: str,
    completed_stages: int,
    percentage: int,
    failed_stage: str | None = None,
) -> None:
    """
    Persist analysis progress in MongoDB.
    """

    now = datetime.now(timezone.utc)

    await db.analyses.update_one(
        {
            "analysis_id": analysis_id,
            "user_id": user_id,
            "status": "processing",
        },
        {
            "$set": {
                "progress": {
                    "current_stage": current_stage,
                    "stage_label": stage_label,
                    "completed_stages": completed_stages,
                    "total_stages": 8,
                    "percentage": percentage,
                    "failed_stage": failed_stage,
                },
                "updated_at": now,
            }
        },
    )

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
                "progress": {
                    "current_stage": "contract_verification",
                    "stage_label": "Verifying contract and extraction",
                    "completed_stages": 0,
                    "total_stages": 8,
                    "percentage": 10,
                    "failed_stage": None,
                },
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

        stage = "contract_verification"

        await update_analysis_progress(
            db=db,
            analysis_id=analysis_id,
            user_id=user_id,
            current_stage=stage,
            stage_label="Verifying contract and extraction",
            completed_stages=0,
            percentage=10,
        )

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

        stage = "batch_understanding"

        await update_analysis_progress(
            db=db,
            analysis_id=analysis_id,
            user_id=user_id,
            current_stage=stage,
            stage_label="Understanding contract content with AI",
            completed_stages=1,
            percentage=25,
        )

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
        # 5. Detect conflicts across separate batches
        # --------------------------------------------------

        stage = "cross_batch_conflict_detection"

        await update_analysis_progress(
            db=db,
            analysis_id=analysis_id,
            user_id=user_id,
            current_stage=stage,
            stage_label="Comparing contract findings across sections",
            completed_stages=2,
            percentage=40,
        )

        cross_batch_conflicts = await detect_cross_batch_conflicts(
            batch_analysis=batch_analysis,
            contract_name=batch_analysis.get(
                "original_filename",
                "contract",
            ),
        )

        logger.info(
            (
                "Cross-batch conflict detection completed | "
                "analysis_id=%s | batches=%s | conflicts=%s"
            ),
            analysis_id,
            batch_analysis["total_batches"],
            len(cross_batch_conflicts),
        )

        # --------------------------------------------------
        # 5. Synthesize the batch results
        # --------------------------------------------------

        stage = "understanding_synthesis"

        await update_analysis_progress(
            db=db,
            analysis_id=analysis_id,
            user_id=user_id,
            current_stage=stage,
            stage_label="Combining contract insights",
            completed_stages=3,
            percentage=55,
        )

        understanding = await synthesize_contract_understanding(
            batch_analysis=batch_analysis,
            company_context=analysis["company_context"],
        )

        # --------------------------------------------------
        # 5.1 Merge synthesized and cross-batch conflicts
        # --------------------------------------------------

        synthesized_conflicts = understanding.get(
            "conflicts",
            [],
        )

        merged_conflicts = merge_contract_conflicts(
            synthesized_conflicts=synthesized_conflicts,
            cross_batch_conflicts=cross_batch_conflicts,
        )

        understanding["conflicts"] = merged_conflicts

        logger.info(
            (
                "Contract conflicts merged | "
                "analysis_id=%s | synthesized=%s | "
                "cross_batch=%s | merged=%s"
            ),
            analysis_id,
            len(synthesized_conflicts),
            len(cross_batch_conflicts),
            len(merged_conflicts),
        )

        # --------------------------------------------------
        # 5.2 Validate clause risk assessment coverage
        # --------------------------------------------------

        risk_coverage = validate_clause_risk_coverage(
            understanding=understanding,
        )

        logger.info(
            (
                "Risk coverage validation completed | "
                "analysis_id=%s | complete=%s | "
                "coverage=%.2f%% | findings=%s | "
                "valid_assessments=%s | unresolved=%s"
            ),
            analysis_id,
            risk_coverage.is_complete,
            risk_coverage.coverage_percentage,
            risk_coverage.total_findings,
            risk_coverage.valid_assessments,
            risk_coverage.unresolved_review_count,
        )

        # --------------------------------------------------
        # 5.3 Validate the represented company
        # --------------------------------------------------

        party_validation = validate_represented_party(
            company_context=analysis["company_context"],
            contract_parties=understanding.get("parties", []),
        )

        logger.info(
            "Party validation completed | analysis_id=%s | status=%s",
            analysis_id,
            party_validation.status,
        )

        # --------------------------------------------------
        # 6. Verify all evidence against source chunks
        # --------------------------------------------------

        stage = "evidence_validation"

        await update_analysis_progress(
            db=db,
            analysis_id=analysis_id,
            user_id=user_id,
            current_stage=stage,
            stage_label="Validating findings against contract evidence",
            completed_stages=4,
            percentage=75,
        )

        evidence_validation = await validate_contract_evidence(
            contract_id=analysis["contract_id"],
            user_id=user_id,
            extraction_id=analysis["extraction_id"],
            understanding=understanding,
        )

        # --------------------------------------------------
        # 6.1 Build the deterministic Conflict Intelligence report
        # --------------------------------------------------

        conflict_report = build_conflict_report(
            understanding=understanding,
            evidence_validation=evidence_validation,
        )

        logger.info(
            (
                "Conflict Intelligence completed | "
                "analysis_id=%s | conflicts=%s | "
                "claims=%s | verified=%s | "
                "unverified=%s | unresolved=%s | "
                "issues=%s"
            ),
            analysis_id,
            conflict_report.total_conflicts,
            conflict_report.total_claims,
            conflict_report.verified_claims,
            conflict_report.unverified_claims,
            conflict_report.unresolved_conflicts,
            conflict_report.total_issues,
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

        stage = "risk_scoring"

        await update_analysis_progress(
            db=db,
            analysis_id=analysis_id,
            user_id=user_id,
            current_stage=stage,
            stage_label="Calculating contract risk scores",
            completed_stages=5,
            percentage=90,
        )

        scored_risks = score_contract_risks(
            understanding.get("risks", [])
        )

        understanding["risks"] = scored_risks

        overall_risk = calculate_overall_risk_level(
            scored_risks
        )

        # 5.5 Build the deterministic risk register.
        risk_register = build_risk_register(
            understanding=understanding,
            evidence_validation=evidence_validation,
        )

        # --------------------------------------------------
        # 9. Extract and persist contractual obligations
        # --------------------------------------------------

        stage = "obligations_extraction"

        await update_analysis_progress(
            db=db,
            analysis_id=analysis_id,
            user_id=user_id,
            current_stage=stage,
            stage_label="Extracting contractual obligations and deadlines",
            completed_stages=6,
            percentage=93,
        )

        obligation_result = (
            await extract_and_store_contract_obligations(
                contract_id=analysis["contract_id"],
                analysis_id=analysis_id,
                user_id=user_id,
                expected_extraction_id=analysis["extraction_id"],
            )
        )

        # --------------------------------------------------
        # 10. Extract and persist the contract lifecycle
        # --------------------------------------------------

        stage = "lifecycle_extraction"

        await update_analysis_progress(
            db=db,
            analysis_id=analysis_id,
            user_id=user_id,
            current_stage=stage,
            stage_label="Extracting contract dates, renewal and termination",
            completed_stages=7,
            percentage=96,
        )

        lifecycle_result = await extract_and_store_contract_lifecycle(
            contract_id=analysis["contract_id"],
            analysis_id=analysis_id,
            user_id=user_id,
            expected_extraction_id=analysis["extraction_id"],
        )

        logger.info(
            "Lifecycle extraction completed for analysis %s: %s records",
            analysis_id,
            lifecycle_result["total_records"],
        )

        # --------------------------------------------------
        # 11. Assemble the final analysis result
        # --------------------------------------------------

        result = {
            "contract_id": analysis["contract_id"],
            "extraction_id": analysis["extraction_id"],
            "analysis_type": analysis["analysis_type"],

            "understanding": understanding,

            "party_validation": party_validation.model_dump(),

            "risk_coverage": risk_coverage.model_dump(),

            "evidence_validation": evidence_validation,

            "risk_summary": overall_risk,
            
            "risk_register": risk_register.model_dump(),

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
            
            "conflict_report": conflict_report.model_dump(),

            "obligations_summary": {
                "total_obligations": obligation_result[
                    "total_obligations"
                ],
                "total_batches": obligation_result["total_batches"],
            },

            "lifecycle_summary": {
                "total_records": lifecycle_result["total_records"],
                "total_batches": lifecycle_result["total_batches"],
            },
        }

        # --------------------------------------------------
        # 12. Persist the completed analysis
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
                    # Tabs the user has opened; the rest show a badge.
                    "seen_tabs": [],
                    "progress": {
                        "current_stage": "completed",
                        "stage_label": "Analysis completed",
                        "completed_stages": 8,
                        "total_stages": 8,
                        "percentage": 100,
                        "failed_stage": None,
                        
                    },
                }
            },
        )

        return await db.analyses.find_one({
            "analysis_id": analysis_id,
            "user_id": user_id,
        })

    except Exception as exc:
        # Do not expose provider errors, prompts, or internal
        # exception details through the user's analysis result.
        # Log them server-side so failures can be diagnosed.
        logger.exception(
            "Analysis %s failed during %s",
            analysis_id,
            stage,
        )

        # Batch failures carry the per-batch errors separately.
        failed_batches = getattr(exc, "failed_batches", None)

        if failed_batches:
            for item in failed_batches:
                logger.error(
                    "Analysis %s batch %s failed: %s: %s",
                    analysis_id,
                    item["batch_index"],
                    item["error_type"],
                    item["error"],
                )

        # Keep the last saved percentage and completed-stage
        # count, and record which stage failed.
        latest_analysis = await db.analyses.find_one({
            "analysis_id": analysis_id,
            "user_id": user_id,
        })

        last_progress = (
            latest_analysis.get("progress") or {}
            if latest_analysis
            else {}
        )

        failure_progress = {
            **last_progress,
            "current_stage": "failed",
            "stage_label": (
                f"Failed during "
                f"{last_progress.get('stage_label', 'analysis')}"
            ),
            "failed_stage": stage,
        }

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
                        # "batch_understanding" -> "batch understanding"
                        f"Analysis failed during "
                        f"{stage.replace('_', ' ')}. "
                        "Please try again."
                    ),
                    "updated_at": failed_at,
                    "progress": failure_progress,
                    # "completed_at": failed_at,
                }
            },
        )

        return await db.analyses.find_one({
            "analysis_id": analysis_id,
            "user_id": user_id,
        })
