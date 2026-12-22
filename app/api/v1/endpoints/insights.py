from datetime import date

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_current_user
from app.schemas.insights import (
    Dashboard,
    DeadlineList,
    ObligationOverview,
    RiskList,
)
from app.schemas.obligations import ObligationType
from app.services.insights_service import (
    DeadlineKind,
    DeadlineView,
    ObligationStatusFilter,
    RiskLevelFilter,
    get_dashboard,
    get_deadlines,
    get_risks,
    list_all_obligations,
)


router = APIRouter()

TODAY_HELP = (
    "The caller's local date (YYYY-MM-DD), so 'overdue' and "
    "'due soon' match the user's calendar. Defaults to the server's date."
)


@router.get("/dashboard", response_model=Dashboard)
async def read_dashboard(
    today: date | None = Query(default=None, description=TODAY_HELP),
    current_user: dict = Depends(get_current_user),
):
    """Headline figures across all of the user's contracts."""

    return await get_dashboard(user_id=current_user["user_id"], today=today)


@router.get("/deadlines", response_model=DeadlineList)
async def list_deadlines(
    view: DeadlineView = "all",
    kind: DeadlineKind = "dated",
    include_closed: bool = False,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    today: date | None = Query(default=None, description=TODAY_HELP),
    current_user: dict = Depends(get_current_user),
):
    """
    Obligation deadlines across all of the user's contracts, taken
    from each contract's latest completed analysis.
    """

    return await get_deadlines(
        user_id=current_user["user_id"],
        view=view,
        kind=kind,
        include_closed=include_closed,
        skip=skip,
        limit=limit,
        today=today,
    )


@router.get("/risks", response_model=RiskList)
async def list_risks(
    level: RiskLevelFilter = "all",
    category: str | None = Query(default=None, max_length=200),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    current_user: dict = Depends(get_current_user),
):
    """
    Risks across all of the user's contracts, highest score first,
    taken from each contract's latest completed analysis.
    """

    return await get_risks(
        user_id=current_user["user_id"],
        level=level,
        category=category,
        skip=skip,
        limit=limit,
    )


@router.get("/obligations", response_model=ObligationOverview)
async def list_obligations(
    obligation_status: ObligationStatusFilter = Query(default="open", alias="status"),
    obligation_type: ObligationType | None = Query(default=None, alias="type"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    today: date | None = Query(default=None, description=TODAY_HELP),
    current_user: dict = Depends(get_current_user),
):
    """
    Obligations across all of the user's contracts, taken from each
    contract's latest completed analysis. "open" means pending or overdue.
    """

    return await list_all_obligations(
        user_id=current_user["user_id"],
        status=obligation_status,
        obligation_type=obligation_type,
        skip=skip,
        limit=limit,
        today=today,
    )
