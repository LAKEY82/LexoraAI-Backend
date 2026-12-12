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

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

SUPPORTED_PROVIDERS = ("gemini", "openrouter", "groq")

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


class ProviderUnavailableError(OpenRouterError):
    """
    The provider could not serve the request right now (rate limited,
    overloaded, server error, timeout or no connection). Another
    provider may still work, so this triggers the fallback.
    """
    pass


def _is_unavailable_status(status_code: int) -> bool:
    return status_code in RETRYABLE_STATUS_CODES or status_code >= 500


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


# JSON-schema keywords that make Gemini's constrained decoding
# grow too large ("schema produces a constraint that has too many
# states"): text length limits, array size limits and formats.
COMPLEX_SCHEMA_KEYWORDS = frozenset({
    "minLength",
    "maxLength",
    "minItems",
    "maxItems",
    "format",
    "pattern",
})


def strip_schema_constraints(
    schema: dict,
    keywords: frozenset = COMPLEX_SCHEMA_KEYWORDS,
) -> dict:
    """
    Return a copy of the schema without the given constraint
    keywords, for the copy sent to the AI provider.

    Only use this when the response is validated afterwards with
    the full Pydantic model: the provider no longer enforces these
    limits, so Pydantic must. Property names are never removed,
    even one called e.g. "format".
    """

    def strip(node, in_properties: bool = False):
        if isinstance(node, dict):
            return {
                key: strip(value, in_properties=(key == "properties"))
                for key, value in node.items()
                if in_properties or key not in keywords
            }

        if isinstance(node, list):
            return [strip(item) for item in node]

        return node

    return strip(deepcopy(schema))


def get_provider_config(
    provider: str | None = None,
    model: str | None = None,
) -> dict:
    """
    Return the URL, key, model and display name for a provider:
    the one named, or LLM_PROVIDER when none is given. A model
    given here replaces the provider's configured model.
    """

    config = _base_provider_config(provider)

    if model:
        config["model"] = model

    return config


def _base_provider_config(provider: str | None) -> dict:
    requested = provider if provider is not None else settings.LLM_PROVIDER
    provider = requested.strip().lower()

    if provider == "groq":
        return {
            "provider": "groq",
            "name": "Groq",
            "url": GROQ_URL,
            "api_key": settings.GROQ_API_KEY,
            "model": settings.GROQ_MODEL,
            "reasoning_effort": settings.GROQ_REASONING_EFFORT,
        }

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
        f"Unsupported AI provider {requested!r}. "
        f"Use one of: {', '.join(SUPPORTED_PROVIDERS)}."
    )


def get_fallback_providers() -> list[tuple[str, str | None]]:
    """
    (provider, model) pairs to try after LLM_PROVIDER, in order.

    Entries are "provider" (its configured model) or
    "provider:model", e.g. "gemini:gemini-3.5-flash,groq".
    Model ids may contain "/" (e.g. "groq:openai/gpt-oss-20b").
    """

    fallbacks = []

    for entry in settings.LLM_FALLBACK_PROVIDERS.split(","):
        entry = entry.strip()

        if not entry:
            continue

        provider, _, model = entry.partition(":")
        fallbacks.append((provider.strip().lower(), model.strip() or None))

    return fallbacks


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
        if config["provider"] in ("gemini", "groq"):
            payload["reasoning_effort"] = effort
        else:
            payload["reasoning"] = {"effort": effort}

    # Request schema-constrained JSON only when a schema is supplied.
    if response_schema is not None:
        schema = response_schema

        if config["provider"] in ("gemini", "groq"):
            schema = inline_schema_refs(response_schema)

        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": "contract_analysis",
                # Groq's strict mode requires every field to be
                # required, which our optional fields break. Without
                # it the schema is followed best-effort, and the
                # callers validate the result with Pydantic anyway.
                "strict": config["provider"] != "groq",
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
    """
    Call LLM_PROVIDER. If it is unavailable (rate limited,
    overloaded, server error, timeout), try each provider in
    LLM_FALLBACK_PROVIDERS in order. Other errors, such as a
    rejected request or invalid JSON, are raised immediately.
    """

    configs = [get_provider_config()]
    used = {(configs[0]["provider"], configs[0]["model"])}

    for provider, model in get_fallback_providers():
        config = get_provider_config(provider, model)
        identity = (config["provider"], config["model"])

        # A fallback without a key is simply not set up.
        if config["api_key"] and config["model"] and identity not in used:
            configs.append(config)
            used.add(identity)

    for index, config in enumerate(configs):
        is_last = index == len(configs) - 1

        try:
            return await _call_provider(
                config=config,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                response_schema=response_schema,
                temperature=temperature,
                max_tokens=max_tokens,
                # With another option left, retry once briefly and
                # move on; only the last option waits the full time.
                retry_waits=(
                    RETRY_WAIT_SECONDS
                    if is_last
                    else RETRY_WAIT_SECONDS[:1]
                ),
            )

        except ProviderUnavailableError as exc:
            if is_last:
                raise

            next_config = configs[index + 1]

            logger.warning(
                "%s (%s) unavailable (%s); falling back to %s (%s)",
                config["name"],
                config["model"],
                exc,
                next_config["name"],
                next_config["model"],
            )


async def _call_provider(
    config: dict,
    system_prompt: str,
    user_prompt: str,
    response_schema: dict | None,
    temperature: float,
    max_tokens: int,
    retry_waits: tuple = RETRY_WAIT_SECONDS
) -> dict | str:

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
            for wait in (*retry_waits, None):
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
                    "%s (%s) returned status %s, retrying in %ss",
                    name,
                    config["model"],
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
            error_type = (
                ProviderUnavailableError
                if _is_unavailable_status(response.status_code)
                else OpenRouterError
            )

            raise error_type(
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
        raise ProviderUnavailableError(
            f"{name} request timed out."
        ) from exc

    except httpx.RequestError as exc:
        raise ProviderUnavailableError(
            f"Could not connect to {name}."
        ) from exc

    except ValueError as exc:
        raise OpenRouterError(f"{name} returned an invalid response.") from exc
