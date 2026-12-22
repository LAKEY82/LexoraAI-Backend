
from typing import Literal

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    status,
)

from app.api.dependencies import get_current_user

from app.schemas.analysis import (
    AnalysisReportList,
    AnalysisRequest,
    AnalysisResponse,
    AnalysisResultResponse,
)

from app.services.analysis_service import (
    create_contract_analysis,
    get_contract_analyses,
    get_user_analysis_reports,
    get_analysis_by_id,
    ContractNotFoundError,
    ExtractionNotCompletedError,
    ExtractionIdMissingError,
    AnalysisNotFoundError,
)

from app.services.analysis_orchestration_service import (
    run_contract_analysis,
)


router = APIRouter()


@router.post(
    "/contracts/{contract_id}/analyses",
    response_model=AnalysisResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def start_contract_analysis(
    contract_id: str,
    request: AnalysisRequest,
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(get_current_user),
):
    """
    Create an analysis request and schedule its processing
    as a FastAPI background task.
    """

    try:
        user_id = current_user["user_id"]

        # 1. Create and persist the queued analysis
        analysis = await create_contract_analysis(
            contract_id=contract_id,
            user_id=user_id,
            company_context=request.company_context.model_dump(),
            analysis_type=request.analysis_type,
        )

        # 2. Schedule the analysis pipeline
        background_tasks.add_task(
            run_contract_analysis,
            analysis_id=analysis["analysis_id"],
            user_id=user_id,
        )

        # 3. Return immediately with the accepted response
        return AnalysisResponse(
            analysis_id=analysis["analysis_id"],
            contract_id=analysis["contract_id"],
            status=analysis["status"],
            message="Analysis request accepted and processing scheduled.",
            created_at=analysis["created_at"],
            progress=analysis.get("progress") or {},
        )

    except ContractNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )

    except ExtractionNotCompletedError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )

    except ExtractionIdMissingError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The completed extraction is missing its extraction ID.",
        )


@router.get(
    "/contracts/{contract_id}/analyses",
    response_model=list[AnalysisResponse],
)
async def list_contract_analyses(
    contract_id: str,
    skip: int = 0,
    limit: int = 20,
    current_user: dict = Depends(get_current_user),
):
    """
    List analyses belonging to the authenticated user's contract.
    """

    if skip < 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Skip cannot be negative.",
        )

    if limit < 1 or limit > 100:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Limit must be between 1 and 100.",
        )

    analyses = await get_contract_analyses(
        contract_id=contract_id,
        user_id=current_user["user_id"],
        skip=skip,
        limit=limit,
    )

    return [
        AnalysisResponse(
            analysis_id=analysis["analysis_id"],
            contract_id=analysis["contract_id"],
            status=analysis["status"],
            message="Analysis record retrieved successfully.",
            created_at=analysis["created_at"],
            progress=analysis.get("progress") or {},
        )
        for analysis in analyses
    ]


@router.get(
    "/analyses",
    response_model=AnalysisReportList,
)
async def list_analysis_reports(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    status_filter: Literal["completed", "in_progress", "failed"] | None = Query(
        default=None,
        alias="status",
    ),
    current_user: dict = Depends(get_current_user),
):
    """
    List the authenticated user's analyses across all contracts,
    newest first, for the reports page.
    """

    return await get_user_analysis_reports(
        user_id=current_user["user_id"],
        skip=skip,
        limit=limit,
        status_filter=status_filter,
    )


@router.get(
    "/analyses/{analysis_id}",
    response_model=AnalysisResultResponse,
)
async def retrieve_analysis(
    analysis_id: str,
    current_user: dict = Depends(get_current_user),
):
    """
    Retrieve the status and result of one analysis.
    """

    try:
        analysis = await get_analysis_by_id(
            analysis_id=analysis_id,
            user_id=current_user["user_id"],
        )

        return AnalysisResultResponse(
            analysis_id=analysis["analysis_id"],
            contract_id=analysis["contract_id"],
            status=analysis["status"],
            result=analysis.get("result"),
            error=analysis.get("error"),
            created_at=analysis["created_at"],
            completed_at=analysis.get("completed_at"),
            progress=analysis.get("progress") or {},
            seen_tabs=analysis.get("seen_tabs"),
        )

    except AnalysisNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
