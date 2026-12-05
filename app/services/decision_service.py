import httpx

from app.core.config import settings


class DecisionError(Exception):
    """Raised when the OpenRouter decisions call fails."""


async def decide(state, questions: dict, model: str | None = None) -> dict:
    """Call OpenRouter's Decisions API and return the parsed JSON response."""
    if not settings.OPENROUTER_API_KEY:
        raise DecisionError("OPENROUTER_API_KEY is not set")

    payload = {
        "model": model or settings.OPENROUTER_MODEL,
        "state": state,
        "questions": questions,
    }
    headers = {"Authorization": f"Bearer {settings.OPENROUTER_API_KEY}"}

    try:
        async with httpx.AsyncClient(timeout=settings.LLM_TIMEOUT_SECONDS) as client:
            resp = await client.post(
                f"{settings.OPENROUTER_DECISIONS_URL}", json=payload, headers=headers
            )
    except httpx.HTTPError as exc:
        raise DecisionError(f"Request to OpenRouter failed: {exc}") from exc

    if resp.status_code != 200:
        raise DecisionError(f"OpenRouter returned {resp.status_code}: {resp.text}")
    return resp.json()
