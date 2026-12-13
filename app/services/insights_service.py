"""
Cross-contract views for the dashboard and the deadlines page.

Obligations are stored per analysis, so a contract analysed twice
has two copies of each obligation. Every figure here therefore uses
only the latest completed analysis of each contract.
"""

from datetime import date, timedelta
from typing import Literal

from app.db.session import get_database
from app.services.analysis_service import get_user_analysis_reports
from app.services.obligations_service import serialize_obligation_document


DeadlineView = Literal["overdue", "next_7", "next_30", "next_90", "later", "all"]
DeadlineKind = Literal["dated", "relative"]

OPEN_STATUSES = ["pending", "overdue"]
RISK_LEVELS = ["critical", "high", "moderate", "low"]
_RISK_RANK = {level: rank for rank, level in enumerate(RISK_LEVELS)}

_LATEST_PROJECTION = {
    "_id": 0,
    "analysis_id": 1,
    "contract_id": 1,
    "completed_at": 1,
    "created_at": 1,
    "result.risk_summary": 1,
    "result.conflict_report.total_conflicts": 1,
}


async def get_latest_completed_analyses(db, user_id: str) -> dict[str, dict]:
    """Map each contract_id to its most recent completed analysis."""

    analyses = await (
        db.analyses.find(
            {"user_id": user_id, "status": "completed"},
            _LATEST_PROJECTION,
        )
        .sort([("created_at", -1), ("analysis_id", 1)])
        .to_list(length=None)
    )

    latest: dict[str, dict] = {}
    for analysis in analyses:
        latest.setdefault(analysis["contract_id"], analysis)
    return latest


async def _contract_filenames(db, user_id: str, contract_ids) -> dict[str, str]:
    ids = list(set(contract_ids))
    if not ids:
        return {}

    contracts = await db.contracts.find(
        {"contract_id": {"$in": ids}, "user_id": user_id},
        {"_id": 0, "contract_id": 1, "original_filename": 1},
    ).to_list(length=len(ids))

    return {item["contract_id"]: item.get("original_filename") for item in contracts}


def _date_range(view: DeadlineView, today: date) -> dict | None:
    iso = today.isoformat()

    def ahead(days: int) -> str:
        return (today + timedelta(days=days)).isoformat()

    # deadline_date is stored as an ISO "YYYY-MM-DD" string,
    # so string comparison orders it by date.
    ranges = {
        "overdue": {"$lt": iso},
        "next_7": {"$gte": iso, "$lte": ahead(7)},
        "next_30": {"$gte": iso, "$lte": ahead(30)},
        "next_90": {"$gte": iso, "$lte": ahead(90)},
        "later": {"$gt": ahead(90)},
        "all": None,
    }
    return ranges[view]


def _days_remaining(deadline: str | None, today: date) -> int | None:
    if not deadline:
        return None
    try:
        return (date.fromisoformat(str(deadline)[:10]) - today).days
    except ValueError:
        return None


def _deadline_item(document: dict, filenames: dict, today: date) -> dict:
    item = serialize_obligation_document(document)
    days = _days_remaining(item.get("deadline_date"), today)
    is_open = item.get("status") in OPEN_STATUSES

    item["contract_filename"] = filenames.get(item["contract_id"])
    item["days_remaining"] = days
    item["is_overdue"] = item.get("status") == "overdue" or (
        is_open and days is not None and days < 0
    )
    return item


def _base_obligation_query(user_id: str, analysis_ids: list[str]) -> dict:
    return {"user_id": user_id, "analysis_id": {"$in": analysis_ids}}


async def get_deadlines(
    user_id: str,
    view: DeadlineView = "all",
    kind: DeadlineKind = "dated",
    include_closed: bool = False,
    skip: int = 0,
    limit: int = 20,
    today: date | None = None,
) -> dict:
    """
    List obligation deadlines across all of the user's contracts.

    kind="dated": obligations with a calendar date, soonest first,
    optionally limited to a window (overdue, next 7/30/90 days, later).
    kind="relative": obligations whose deadline depends on an event
    ("within 30 days of invoice"); the date window does not apply.
    """

    db = get_database()
    today = today or date.today()

    latest = await get_latest_completed_analyses(db, user_id)
    analysis_ids = [item["analysis_id"] for item in latest.values()]

    base = _base_obligation_query(user_id, analysis_ids)
    if not include_closed:
        base["status"] = {"$in": OPEN_STATUSES}

    dated_base = {**base, "deadline_type": "fixed_date"}
    counts = {}
    for name in ("overdue", "next_7", "next_30", "next_90", "later", "all"):
        query = dict(dated_base)
        date_range = _date_range(name, today)
        if date_range:
            query["deadline_date"] = date_range
        counts[name] = (
            await db.contract_obligations.count_documents(query)
            if analysis_ids
            else 0
        )
    counts["relative"] = (
        await db.contract_obligations.count_documents(
            {**base, "deadline_type": "relative"}
        )
        if analysis_ids
        else 0
    )

    if kind == "dated":
        query = dict(dated_base)
        date_range = _date_range(view, today)
        if date_range:
            query["deadline_date"] = date_range
        sort = [("deadline_date", 1), ("obligation_id", 1)]
    else:
        query = {**base, "deadline_type": "relative"}
        sort = [("contract_id", 1), ("created_at", 1), ("obligation_id", 1)]

    documents: list[dict] = []
    total = 0
    if analysis_ids:
        total = await db.contract_obligations.count_documents(query)
        documents = await (
            db.contract_obligations.find(query)
            .sort(sort)
            .skip(skip)
            .limit(limit)
            .to_list(length=limit)
        )

    filenames = await _contract_filenames(
        db, user_id, [item["contract_id"] for item in documents]
    )

    return {
        "today": today,
        "total": total,
        "skip": skip,
        "limit": limit,
        "counts": counts,
        "deadlines": [_deadline_item(item, filenames, today) for item in documents],
    }


async def get_dashboard(user_id: str, today: date | None = None) -> dict:
    """Headline figures across every contract the user owns."""

    db = get_database()
    today = today or date.today()

    # Contracts
    contracts = await db.contracts.find(
        {"user_id": user_id},
        {"_id": 0, "contract_id": 1, "original_filename": 1, "status": 1},
    ).to_list(length=None)
    filenames = {item["contract_id"]: item.get("original_filename") for item in contracts}

    latest = await get_latest_completed_analyses(db, user_id)
    # Ignore analyses whose contract has since been deleted.
    latest = {cid: item for cid, item in latest.items() if cid in filenames}

    needs_attention = sum(
        1 for item in contracts
        if item.get("status") in ("needs_ocr", "extraction_failed")
    )

    # Analyses
    analysis_counts = {
        "total": await db.analyses.count_documents({"user_id": user_id}),
        "completed": await db.analyses.count_documents(
            {"user_id": user_id, "status": "completed"}
        ),
        "in_progress": await db.analyses.count_documents(
            {"user_id": user_id, "status": {"$in": ["queued", "processing"]}}
        ),
        "failed": await db.analyses.count_documents(
            {"user_id": user_id, "status": "failed"}
        ),
    }

    # Risk, from each contract's latest report
    distribution = {level: 0 for level in RISK_LEVELS}
    distribution["not_assessed"] = 0
    total_risks = 0
    total_conflicts = 0
    riskiest = []

    for contract_id, analysis in latest.items():
        result = analysis.get("result") or {}
        summary = result.get("risk_summary") or {}
        level = summary.get("overall_risk_level")
        if level not in _RISK_RANK:
            level = "not_assessed"
        distribution[level] += 1
        total_risks += summary.get("total_risks") or 0
        total_conflicts += (result.get("conflict_report") or {}).get("total_conflicts") or 0

        if level != "not_assessed":
            riskiest.append({
                "contract_id": contract_id,
                "contract_filename": filenames.get(contract_id),
                "analysis_id": analysis["analysis_id"],
                "overall_risk_level": level,
                "highest_risk_score": summary.get("highest_risk_score"),
                "total_risks": summary.get("total_risks") or 0,
            })

    riskiest.sort(key=lambda item: (
        _RISK_RANK[item["overall_risk_level"]],
        -(item["highest_risk_score"] or 0),
        item["contract_filename"] or "",
    ))

    # Obligations, from each contract's latest report
    analysis_ids = [item["analysis_id"] for item in latest.values()]
    obligations = []
    if analysis_ids:
        obligations = await db.contract_obligations.find(
            _base_obligation_query(user_id, analysis_ids),
            {
                "_id": 0,
                "status": 1,
                "obligation_type": 1,
                "deadline_type": 1,
                "deadline_date": 1,
            },
        ).to_list(length=None)

    by_status = {"pending": 0, "completed": 0, "overdue": 0, "waived": 0}
    by_type: dict[str, int] = {}
    overdue = due_7 = due_30 = relative = 0

    for item in obligations:
        status = item.get("status", "pending")
        by_status[status] = by_status.get(status, 0) + 1
        kind = item.get("obligation_type") or "other"
        by_type[kind] = by_type.get(kind, 0) + 1

        if status not in OPEN_STATUSES:
            continue
        if item.get("deadline_type") == "relative":
            relative += 1
        days = _days_remaining(item.get("deadline_date"), today)
        if status == "overdue" or (days is not None and days < 0):
            overdue += 1
        elif days is not None:
            due_7 += days <= 7
            due_30 += days <= 30

    upcoming = await get_deadlines(
        user_id=user_id, view="all", kind="dated", limit=5, today=today,
    )
    recent = await get_user_analysis_reports(user_id=user_id, limit=5)

    return {
        "today": today,
        "contracts": {
            "total": len(contracts),
            "analysed": len(latest),
            "not_analysed": len(contracts) - len(latest),
            "needs_attention": needs_attention,
        },
        "analyses": analysis_counts,
        "risk": {
            "distribution": distribution,
            "total_risks": total_risks,
            "total_conflicts": total_conflicts,
            "riskiest_contracts": riskiest[:5],
        },
        "obligations": {
            "total": len(obligations),
            "by_status": by_status,
            "by_type": dict(sorted(by_type.items(), key=lambda pair: (-pair[1], pair[0]))),
            "overdue": overdue,
            "due_next_7": due_7,
            "due_next_30": due_30,
            "relative_deadlines": relative,
        },
        "upcoming_deadlines": upcoming["deadlines"],
        "recent_reports": recent["reports"],
    }
