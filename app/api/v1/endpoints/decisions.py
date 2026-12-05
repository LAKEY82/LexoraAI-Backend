from fastapi import APIRouter, HTTPException

from app.schemas.decision import DecisionRequest, DecisionResponse
from app.services.decision_service import DecisionError, decide

router = APIRouter()


@router.post("/", response_model=DecisionResponse)
async def make_decision(req: DecisionRequest):
    questions = {k: q.model_dump(exclude_none=True) for k, q in req.questions.items()}
    try:
        data = await decide(req.state, questions)
    except DecisionError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return DecisionResponse(model=data["model"], answers=data["answers"], usage=data.get("usage"))
