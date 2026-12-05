
import json
import httpx

from app.core.config import settings


OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"


class OpenRouterError(Exception):
    """Raised when OpenRouter returns an error or invalid response."""
    pass


async def generate_ai_response(
    system_prompt: str,
    user_prompt: str,
    response_schema: dict | None = None,
    temperature: float = 0.2,
    max_tokens: int = 4000
) -> dict | str:

    if not settings.OPENROUTER_CHAT_API_KEY:
        raise OpenRouterError("OpenRouter API key is not configured.")

    if not settings.OPENROUTER_CHAT_MODEL:
        raise OpenRouterError("OpenRouter model is not configured.")

    headers = {
        "Authorization": f"Bearer {settings.OPENROUTER_CHAT_API_KEY}",
        "Content-Type": "application/json"
    }

    payload = {
        "model": settings.OPENROUTER_CHAT_MODEL,
        "messages": [
            {
                "role": "system",
                "content": system_prompt
            },
            {
                "role": "user",
                "content": user_prompt
            }
        ],
        "temperature": temperature,
        "max_tokens": max_tokens
    }

    # Request schema-constrained JSON only when a schema is supplied.
    if response_schema is not None:
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": "contract_analysis",
                "strict": True,
                "schema": response_schema
            }
        }

        payload["provider"] = {
            "require_parameters": True
        }

    timeout = httpx.Timeout(90.0, connect=15.0)

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                OPENROUTER_URL,
                headers=headers,
                json=payload
            )

        if response.is_error:
            # Keep the full provider response out of public API errors.
            raise OpenRouterError(
                f"OpenRouter request failed with status {response.status_code}."
            )

        response_data = response.json()

        choices = response_data.get("choices", [])

        if not choices:
            raise OpenRouterError("OpenRouter returned no choices.")

        message = choices[0].get("message", {})
        content = message.get("content")

        if not content or not isinstance(content, str):
            raise OpenRouterError("OpenRouter returned empty or invalid content.")

        if response_schema is not None:
            try:
                return json.loads(content)
            except json.JSONDecodeError as exc:
                raise OpenRouterError(
                    "OpenRouter returned invalid JSON."
                ) from exc

        return content

    except httpx.TimeoutException as exc:
        raise OpenRouterError("OpenRouter request timed out.") from exc

    except httpx.RequestError as exc:
        raise OpenRouterError("Could not connect to OpenRouter.") from exc

    except ValueError as exc:
        raise OpenRouterError("OpenRouter returned an invalid response.") from exc
