from datetime import date

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_current_user
from app.schemas.insights import Dashboard, DeadlineList
from app.services.insights_service import (
    DeadlineKind,
    DeadlineView,
    get_dashboard,
    get_deadlines,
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
