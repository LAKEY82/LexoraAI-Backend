
from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    status,
)

from app.api.dependencies import get_current_user

from app.schemas.lifecycle import (
    LifecycleExtractionResponse,
    LifecycleListResponse,
    LifecycleRecordResponse,
)

from app.services.lifecycle_service import (
    LifecycleExtractionError,
    extract_and_store_contract_lifecycle,
    get_analysis_lifecycle,
    get_contract_lifecycle,
)
from app.db.soft_delete import NOT_VOIDED


router = APIRouter()


VALID_RECORD_TYPES = {
    "effective_date",
    "commencement_date",
    "initial_term",
    "expiry_date",
    "renewal",
    "termination_right",
    "extension_option",
}


def validate_record_type(record_type: str | None):
    if (
        record_type is not None
        and record_type not in VALID_RECORD_TYPES
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid lifecycle record type.",
        )


@router.get(
    "/contracts/{contract_id}/lifecycle",
    response_model=LifecycleListResponse,
)
async def list_contract_lifecycle(
    contract_id: str,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    record_type: str | None = Query(default=None),
    current_user: dict = Depends(get_current_user),
):
    validate_record_type(record_type)

    try:
        result = await get_contract_lifecycle(
            contract_id=contract_id,
            user_id=current_user["user_id"],
            skip=skip,
            limit=limit,
            record_type=record_type,
        )

        return LifecycleListResponse(**result)

    except LifecycleExtractionError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )


@router.get(
    "/analyses/{analysis_id}/lifecycle",
    response_model=LifecycleListResponse,
)
async def list_analysis_lifecycle(
    analysis_id: str,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    record_type: str | None = Query(default=None),
    current_user: dict = Depends(get_current_user),
):
    validate_record_type(record_type)

    try:
        result = await get_analysis_lifecycle(
            analysis_id=analysis_id,
            user_id=current_user["user_id"],
            skip=skip,
            limit=limit,
            record_type=record_type,
        )

        return LifecycleListResponse(**result)

    except LifecycleExtractionError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )


@router.post(
    "/analyses/{analysis_id}/lifecycle/extract",
    response_model=LifecycleExtractionResponse,
    status_code=status.HTTP_200_OK,
)
async def manually_extract_lifecycle(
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
            detail="Lifecycle extraction requires a completed analysis.",
        )

    try:
        result = await extract_and_store_contract_lifecycle(
            contract_id=analysis["contract_id"],
            analysis_id=analysis_id,
            user_id=current_user["user_id"],
            expected_extraction_id=analysis["extraction_id"],
        )

        return LifecycleExtractionResponse(**result)

    except LifecycleExtractionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        )
