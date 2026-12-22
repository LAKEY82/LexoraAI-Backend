"""
"New since you last looked" counts.

Sidebar sections: each user has a seen_at timestamp per section
(reports, risks, obligations). Reports completed after it count as
new. The first time a user is checked, the timestamps are set to now,
so only reports finished from then on are announced.

Report tabs: an analysis completed by the pipeline starts with
seen_tabs = []. Each tab the user opens is added. Older analyses have
no seen_tabs field and never show tab badges.
"""

from datetime import datetime, timezone
from typing import Literal

from app.db.session import get_database
from app.services.insights_service import _latest_for_existing_contracts
from app.db.soft_delete import NOT_VOIDED


Section = Literal["reports", "risks", "obligations"]
ReportTab = Literal["overview", "risks", "conflicts", "obligations", "evidence"]

SECTIONS: tuple[str, ...] = ("reports", "risks", "obligations")


class ReportNotFoundError(Exception):
    pass


def _utc(value: datetime | None) -> datetime | None:
    """MongoDB returns naive UTC datetimes; compare everything as aware UTC."""

    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


async def _seen_at(db, user_id: str, now: datetime) -> dict[str, datetime]:
    user = await db.users.find_one({"user_id": user_id}) or {}
    seen = dict(user.get("seen_at") or {})

    missing = [section for section in SECTIONS if section not in seen]
    if missing:
        await db.users.update_one(
            {"user_id": user_id},
            {"$set": {f"seen_at.{section}": now for section in missing}},
        )
        for section in missing:
            seen[section] = now

    return {section: _utc(seen[section]) for section in SECTIONS}


async def get_unseen_counts(user_id: str, now: datetime | None = None) -> dict:
    db = get_database()
    now = _utc(now) or datetime.now(timezone.utc)
    seen = await _seen_at(db, user_id, now)

    latest, _ = await _latest_for_existing_contracts(db, user_id)

    def newer_than(section: str) -> list[dict]:
        return [
            item for item in latest.values()
            if (_utc(item.get("completed_at")) or datetime.min.replace(tzinfo=timezone.utc))
            > seen[section]
        ]

    reports = newer_than("reports")

    risks = sum(
        ((item.get("result") or {}).get("risk_summary") or {}).get("total_risks") or 0
        for item in newer_than("risks")
    )

    obligation_ids = [item["analysis_id"] for item in newer_than("obligations")]
    obligations = (
        await db.contract_obligations.count_documents(
            {"user_id": user_id, "analysis_id": {"$in": obligation_ids}}
        )
        if obligation_ids
        else 0
    )

    return {"reports": len(reports), "risks": risks, "obligations": obligations}


async def mark_section_seen(
    user_id: str, section: Section, now: datetime | None = None
) -> dict:
    db = get_database()
    now = _utc(now) or datetime.now(timezone.utc)
    await db.users.update_one(
        {"user_id": user_id},
        {"$set": {f"seen_at.{section}": now}},
    )
    return await get_unseen_counts(user_id, now=now)


async def mark_report_tab_seen(user_id: str, analysis_id: str, tab: ReportTab) -> dict:
    db = get_database()
    analysis = await db.analyses.find_one(
        {**NOT_VOIDED, "analysis_id": analysis_id, "user_id": user_id},
        {"_id": 0, "seen_tabs": 1},
    )
    if not analysis:
        raise ReportNotFoundError("Analysis not found.")

    seen_tabs = analysis.get("seen_tabs")
    # Older reports have no seen_tabs: leave them without badges.
    if not isinstance(seen_tabs, list):
        return {"seen_tabs": None}

    if tab in seen_tabs:
        return {"seen_tabs": list(seen_tabs)}

    updated = [*seen_tabs, tab]
    await db.analyses.update_one(
        {"analysis_id": analysis_id, "user_id": user_id},
        {"$addToSet": {"seen_tabs": tab}},
    )
    return {"seen_tabs": updated}
