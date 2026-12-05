from typing import Any, Literal

from pydantic import BaseModel, Field

QuestionType = Literal["noul", "choice", "score"]


class Question(BaseModel):
    """One question for the decisions model.

    - noul:   yes/no. criteria = {"true": "...", "false": "..."}
    - choice: pick one key. criteria = {"key": "description", ...}
    - score:  ordered scale. criteria = ["lowest", ..., "highest"]
    """

    type: QuestionType
    instructions: str
    criteria: dict[str, str] | list[str] | None = None


class DecisionRequest(BaseModel):
    state: str | dict[str, Any] | list[Any] = Field(..., description="The context the questions are about")
    questions: dict[str, Question] = Field(..., min_length=1)


class DecisionResponse(BaseModel):
    model: str
    # Each answer is a dict with "type" plus noul / choice / score / probabilities / confidence.
    # type "refusal" or a missing key means "not answered", not a negative verdict.
    answers: dict[str, dict[str, Any]]
    usage: dict[str, Any] | None = None
