from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.api.dependencies import get_current_user
from app.services.notifications_service import (
    ReportNotFoundError,
    ReportTab,
    Section,
    get_unseen_counts,
    mark_report_tab_seen,
    mark_section_seen,
)


router = APIRouter()


class UnseenCounts(BaseModel):
    reports: int
    risks: int
    obligations: int


class SeenTabs(BaseModel):
    # None: an older report that never shows tab badges.
    seen_tabs: list[str] | None


@router.get("/notifications/unseen", response_model=UnseenCounts)
async def read_unseen_counts(current_user: dict = Depends(get_current_user)):
    """What is new in each section since the user last opened it."""

    return await get_unseen_counts(user_id=current_user["user_id"])


@router.post("/notifications/seen/{section}", response_model=UnseenCounts)
async def mark_seen(
    section: Section,
    current_user: dict = Depends(get_current_user),
):
    """Record that the user opened a section; returns the new counts."""

    return await mark_section_seen(user_id=current_user["user_id"], section=section)


@router.post("/analyses/{analysis_id}/seen/{tab}", response_model=SeenTabs)
async def mark_tab_seen(
    analysis_id: str,
    tab: ReportTab,
    current_user: dict = Depends(get_current_user),
):
    """Record that the user opened one tab of a report."""

    try:
        return await mark_report_tab_seen(
            user_id=current_user["user_id"], analysis_id=analysis_id, tab=tab,
        )
    except ReportNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
