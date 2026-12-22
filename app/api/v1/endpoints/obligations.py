
# app/api/v1/endpoints/obligations.py

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    status,
)

from app.api.dependencies import get_current_user

from app.schemas.obligations import (
    ContractObligation,
    ObligationListResponse,
    ObligationStatusUpdate,
    ObligationsResponse,
)

from app.services.obligations_service import (
    ObligationExtractionError,
    extract_and_store_contract_obligations,
    get_analysis_obligations,
    get_contract_obligations,
    get_obligation_by_id,
    update_obligation_status,
)
from app.db.soft_delete import NOT_VOIDED


router = APIRouter()


VALID_STATUSES = {
    "pending",
    "completed",
    "overdue",
    "waived",
}


def validate_pagination(skip: int, limit: int):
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


@router.get(
    "/contracts/{contract_id}/obligations",
    response_model=ObligationListResponse,
)
async def list_contract_obligations(
    contract_id: str,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    obligation_status: str | None = Query(
        default=None,
        alias="status",
    ),
    current_user: dict = Depends(get_current_user),
):

    if (
        obligation_status is not None
        and obligation_status not in VALID_STATUSES
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid obligation status.",
        )

    try:
        result = await get_contract_obligations(
            contract_id=contract_id,
            user_id=current_user["user_id"],
            skip=skip,
            limit=limit,
            status_filter=obligation_status,
        )

        return ObligationListResponse(**result)

    except ObligationExtractionError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )


@router.get(
    "/analyses/{analysis_id}/obligations",
    response_model=ObligationListResponse,
)
async def list_analysis_obligations(
    analysis_id: str,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    obligation_status: str | None = Query(
        default=None,
        alias="status",
    ),
    current_user: dict = Depends(get_current_user),
):

    if (
        obligation_status is not None
        and obligation_status not in VALID_STATUSES
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid obligation status.",
        )

    try:
        result = await get_analysis_obligations(
            analysis_id=analysis_id,
            user_id=current_user["user_id"],
            skip=skip,
            limit=limit,
            status_filter=obligation_status,
        )

        return ObligationListResponse(**result)

    except ObligationExtractionError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )


@router.get(
    "/obligations/{obligation_id}",
    response_model=ContractObligation,
)
async def retrieve_obligation(
    obligation_id: str,
    current_user: dict = Depends(get_current_user),
):

    try:
        obligation = await get_obligation_by_id(
            obligation_id=obligation_id,
            user_id=current_user["user_id"],
        )

        return ContractObligation.model_validate(obligation)

    except ObligationExtractionError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )


@router.patch(
    "/obligations/{obligation_id}",
    response_model=ContractObligation,
)
async def change_obligation_status(
    obligation_id: str,
    request: ObligationStatusUpdate,
    current_user: dict = Depends(get_current_user),
):

    try:
        obligation = await update_obligation_status(
            obligation_id=obligation_id,
            user_id=current_user["user_id"],
            new_status=request.status,
        )

        return ContractObligation.model_validate(obligation)

    except ObligationExtractionError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )


@router.post(
    "/analyses/{analysis_id}/obligations/extract",
    response_model=ObligationsResponse,
    status_code=status.HTTP_200_OK,
)
async def manually_extract_obligations(
    analysis_id: str,
    current_user: dict = Depends(get_current_user),
):

    from app.db.session import get_database

    db = get_database()

    analysis = await db.analyses.find_one({
        **NOT_VOIDED,
        "analysis_id": analysis_id,
        "user_id": current_user["user_id"],
    })

    if not analysis:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Analysis not found.",
        )

    if analysis.get("status") != "completed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Obligations can only be extracted from a completed analysis.",
        )

    try:
        result = await extract_and_store_contract_obligations(
            contract_id=analysis["contract_id"],
            analysis_id=analysis_id,
            user_id=current_user["user_id"],
            expected_extraction_id=analysis["extraction_id"],
        )

        return ObligationsResponse(
            contract_id=result["contract_id"],
            analysis_id=result["analysis_id"],
            total_obligations=result["total_obligations"],
            obligations=[
                ContractObligation.model_validate(item)
                for item in result["obligations"]
            ],
        )

    except ObligationExtractionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        )
