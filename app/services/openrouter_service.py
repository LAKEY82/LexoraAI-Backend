import asyncio
import json
import logging
from copy import deepcopy

import httpx

from app.core.config import settings


OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

# Gemini's OpenAI-compatible endpoint: same request and response
# format as OpenRouter, so one code path serves both.
GEMINI_URL = (
    "https://generativelanguage.googleapis.com"
    "/v1beta/openai/chat/completions"
)

SUPPORTED_PROVIDERS = ("gemini", "openrouter")

# Rate limited (429) or overloaded (503): usually temporary, so wait
# and resend. One wait per extra try, in seconds.
RETRYABLE_STATUS_CODES = {429, 503}
RETRY_WAIT_SECONDS = (5, 15, 30)

logger = logging.getLogger(__name__)


class OpenRouterError(Exception):
    """
    Raised when the AI provider returns an error or invalid response.

    The name is kept for existing callers; it covers every provider.
    """
    pass


# Provider-neutral name for new code.
AIProviderError = OpenRouterError


def inline_schema_refs(schema: dict) -> dict:
    """
    Replace every {"$ref": "#/$defs/Name"} with a copy of its
    definition and drop "$defs".

    Pydantic schemas use $defs/$ref for nested models. Gemini's
    structured output support for references is limited, so send
    it a plain nested schema. Our schemas are not recursive, so
    this always terminates.
    """

    definitions = schema.get("$defs", {})

    def resolve(node, seen: tuple = ()):
        if isinstance(node, dict):
            ref = node.get("$ref")

            if isinstance(ref, str) and ref.startswith("#/$defs/"):
                name = ref.removeprefix("#/$defs/")

                if name in seen:
                    raise ValueError(
                        f"Recursive schema reference: {name}"
                    )

                # Sibling keys (e.g. "description") override the definition.
                merged = {
                    **deepcopy(definitions[name]),
                    **{k: v for k, v in node.items() if k != "$ref"}
                }

                return resolve(merged, seen + (name,))

            return {
                key: resolve(value, seen)
                for key, value in node.items()
                if key != "$defs"
            }

        if isinstance(node, list):
            return [resolve(item, seen) for item in node]

        return node

    return resolve(schema)


def get_provider_config() -> dict:
    """
    Return the URL, key, model and display name for the
    configured provider.
    """

    provider = settings.LLM_PROVIDER.strip().lower()

    if provider == "gemini":
        return {
            "provider": "gemini",
            "name": "Gemini",
            "url": GEMINI_URL,
            "api_key": settings.GEMINI_API_KEY,
            "model": settings.GEMINI_MODEL,
            "reasoning_effort": settings.GEMINI_REASONING_EFFORT,
        }

    if provider == "openrouter":
        return {
            "provider": "openrouter",
            "name": "OpenRouter",
            "url": OPENROUTER_URL,
            "api_key": settings.OPENROUTER_CHAT_API_KEY,
            "model": settings.OPENROUTER_CHAT_MODEL,
            "reasoning_effort": settings.OPENROUTER_CHAT_REASONING_EFFORT,
        }

    raise OpenRouterError(
        f"Unsupported LLM_PROVIDER {settings.LLM_PROVIDER!r}. "
        f"Use one of: {', '.join(SUPPORTED_PROVIDERS)}."
    )


def build_payload(
    config: dict,
    system_prompt: str,
    user_prompt: str,
    response_schema: dict | None,
    temperature: float,
    max_tokens: int
) -> dict:
    """
    Build the chat completions request body for the provider.
    """

    payload = {
        "model": config["model"],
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

    # Limit how many tokens a reasoning model spends thinking,
    # so it doesn't use up max_tokens before writing the answer.
    # The two providers name this parameter differently.
    effort = config["reasoning_effort"]

    if effort:
        if config["provider"] == "gemini":
            payload["reasoning_effort"] = effort
        else:
            payload["reasoning"] = {"effort": effort}

    # Request schema-constrained JSON only when a schema is supplied.
    if response_schema is not None:
        schema = response_schema

        if config["provider"] == "gemini":
            schema = inline_schema_refs(response_schema)

        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": "contract_analysis",
                "strict": True,
                "schema": schema
            }
        }

        if config["provider"] == "openrouter":
            # Only route to OpenRouter providers that honour the schema.
            payload["provider"] = {
                "require_parameters": True
            }

    return payload


async def generate_ai_response(
    system_prompt: str,
    user_prompt: str,
    response_schema: dict | None = None,
    temperature: float = 0.2,
    max_tokens: int = 4000
) -> dict | str:

    config = get_provider_config()
    name = config["name"]

    if not config["api_key"]:
        raise OpenRouterError(f"{name} API key is not configured.")

    if not config["model"]:
        raise OpenRouterError(f"{name} model is not configured.")

    headers = {
        "Authorization": f"Bearer {config['api_key']}",
        "Content-Type": "application/json"
    }

    payload = build_payload(
        config=config,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        response_schema=response_schema,
        temperature=temperature,
        max_tokens=max_tokens
    )

    # Larger token budgets take longer to generate.
    timeout = httpx.Timeout(
        settings.OPENROUTER_CHAT_TIMEOUT_SECONDS,
        connect=15.0
    )

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            for wait in (*RETRY_WAIT_SECONDS, None):
                response = await client.post(
                    config["url"],
                    headers=headers,
                    json=payload
                )

                if (
                    response.status_code not in RETRYABLE_STATUS_CODES
                    or wait is None
                ):
                    break

                logger.warning(
                    "%s returned status %s, retrying in %ss",
                    name,
                    response.status_code,
                    wait,
                )
                await asyncio.sleep(wait)

        if response.is_error:
            # Server-side only: the provider's reason (bad model name,
            # rejected schema, rate limit). Never contains the API key.
            logger.warning(
                "%s request failed with status %s: %s",
                name,
                response.status_code,
                response.text[:500],
            )
            # Keep the full provider response out of public API errors.
            raise OpenRouterError(
                f"{name} request failed with status {response.status_code}."
            )

        response_data = response.json()

        choices = response_data.get("choices", [])

        if not choices:
            raise OpenRouterError(f"{name} returned no choices.")

        message = choices[0].get("message", {})
        content = message.get("content")

        # Why the model stopped, e.g. "stop" or "length"
        # ("length" means it ran out of max_tokens).
        finish_reason = choices[0].get("finish_reason")
        usage = response_data.get("usage", {})
        details = (
            f"model={response_data.get('model')}, "
            f"finish_reason={finish_reason}, "
            f"has_reasoning={bool(message.get('reasoning'))}, "
            f"completion_tokens={usage.get('completion_tokens')}"
        )

        if not content or not isinstance(content, str):
            raise OpenRouterError(
                f"{name} returned empty or invalid content ({details})."
            )

        if response_schema is not None:
            try:
                return json.loads(content)
            except json.JSONDecodeError as exc:
                # Server-side only: the end of the output shows
                # whether the model looped or was cut off.
                logger.warning(
                    "Invalid JSON from %s (%s chars), "
                    "last 300 chars: %r",
                    name,
                    len(content),
                    content[-300:],
                )
                raise OpenRouterError(
                    f"{name} returned invalid JSON ({details})."
                ) from exc

        return content

    except httpx.TimeoutException as exc:
        raise OpenRouterError(f"{name} request timed out.") from exc

    except httpx.RequestError as exc:
        raise OpenRouterError(f"Could not connect to {name}.") from exc

    except ValueError as exc:
        raise OpenRouterError(f"{name} returned an invalid response.") from exc
