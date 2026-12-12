import pytest

from app.schemas.analysis_results import ContractUnderstanding
from app.services import openrouter_service as service


def use_provider(monkeypatch, provider: str):
    monkeypatch.setattr(service.settings, "LLM_PROVIDER", provider)
    monkeypatch.setattr(service.settings, "GEMINI_MODEL", "gemini-test")
    monkeypatch.setattr(service.settings, "GEMINI_REASONING_EFFORT", "low")
    monkeypatch.setattr(service.settings, "OPENROUTER_CHAT_MODEL", "or-test")
    monkeypatch.setattr(
        service.settings, "OPENROUTER_CHAT_REASONING_EFFORT", "low"
    )
    monkeypatch.setattr(service.settings, "GROQ_MODEL", "groq-test")
    monkeypatch.setattr(service.settings, "GROQ_REASONING_EFFORT", "low")
    # No fallback unless a test turns it on, so the real .env
    # keys never change what these tests do.
    monkeypatch.setattr(service.settings, "LLM_FALLBACK_PROVIDERS", "")


def build(schema=None):
    return service.build_payload(
        config=service.get_provider_config(),
        system_prompt="system",
        user_prompt="user",
        response_schema=schema,
        temperature=0.1,
        max_tokens=100
    )


def test_gemini_payload(monkeypatch):
    use_provider(monkeypatch, "gemini")

    config = service.get_provider_config()
    payload = build({"type": "object", "properties": {}})

    assert config["url"] == service.GEMINI_URL
    assert payload["model"] == "gemini-test"
    assert payload["reasoning_effort"] == "low"
    # OpenRouter-only fields must not be sent to Gemini.
    assert "reasoning" not in payload
    assert "provider" not in payload
    assert payload["response_format"]["type"] == "json_schema"


def test_openrouter_payload(monkeypatch):
    use_provider(monkeypatch, "openrouter")

    config = service.get_provider_config()
    payload = build({"type": "object", "properties": {}})

    assert config["url"] == service.OPENROUTER_URL
    assert payload["model"] == "or-test"
    assert payload["reasoning"] == {"effort": "low"}
    assert payload["provider"] == {"require_parameters": True}
    assert "reasoning_effort" not in payload


def test_empty_reasoning_effort_sends_nothing(monkeypatch):
    use_provider(monkeypatch, "gemini")
    monkeypatch.setattr(service.settings, "GEMINI_REASONING_EFFORT", "")

    payload = build()

    assert "reasoning_effort" not in payload
    assert "response_format" not in payload


def test_unknown_provider_is_rejected(monkeypatch):
    use_provider(monkeypatch, "something-else")

    with pytest.raises(service.OpenRouterError):
        service.get_provider_config()


def test_inline_schema_refs_removes_all_refs():
    schema = ContractUnderstanding.model_json_schema()
    assert "$defs" in schema

    inlined = service.inline_schema_refs(schema)

    text = str(inlined)
    assert "$ref" not in text
    assert "$defs" not in text
    # The original schema is left unchanged.
    assert "$defs" in schema


def test_inline_schema_refs_keeps_sibling_keys():
    schema = {
        "$defs": {"Item": {"type": "string"}},
        "type": "object",
        "properties": {
            "item": {"$ref": "#/$defs/Item", "description": "An item"}
        }
    }

    inlined = service.inline_schema_refs(schema)

    assert inlined == {
        "type": "object",
        "properties": {
            "item": {"type": "string", "description": "An item"}
        }
    }


def test_inline_schema_refs_rejects_recursion():
    schema = {
        "$defs": {"Node": {"properties": {"child": {"$ref": "#/$defs/Node"}}}},
        "$ref": "#/$defs/Node"
    }

    with pytest.raises(ValueError):
        service.inline_schema_refs(schema)


@pytest.mark.anyio
async def test_missing_gemini_key_is_reported(monkeypatch):
    use_provider(monkeypatch, "gemini")
    monkeypatch.setattr(service.settings, "GEMINI_API_KEY", "")

    with pytest.raises(service.OpenRouterError, match="Gemini API key"):
        await service.generate_ai_response("system", "user")


class FakeResponse:
    def __init__(self, status_code, body=None):
        self.status_code = status_code
        self.is_error = status_code >= 400
        self.text = "error"
        self._body = body

    def json(self):
        return self._body


def fake_client(responses, calls):
    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            calls.append(kwargs["json"])
            return responses.pop(0)

    return FakeClient


async def no_sleep(seconds):
    pass


@pytest.mark.anyio
async def test_overloaded_provider_is_retried(monkeypatch):
    use_provider(monkeypatch, "gemini")
    monkeypatch.setattr(service.settings, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(service.asyncio, "sleep", no_sleep)

    ok = FakeResponse(200, {
        "choices": [{"message": {"content": "hello"}, "finish_reason": "stop"}]
    })
    calls = []
    monkeypatch.setattr(
        service.httpx, "AsyncClient",
        fake_client([FakeResponse(503), FakeResponse(429), ok], calls)
    )

    assert await service.generate_ai_response("system", "user") == "hello"
    assert len(calls) == 3


@pytest.mark.anyio
async def test_retry_gives_up_after_all_waits(monkeypatch):
    use_provider(monkeypatch, "gemini")
    monkeypatch.setattr(service.settings, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(service.asyncio, "sleep", no_sleep)

    attempts = len(service.RETRY_WAIT_SECONDS) + 1
    calls = []
    monkeypatch.setattr(
        service.httpx, "AsyncClient",
        fake_client([FakeResponse(503) for _ in range(attempts)], calls)
    )

    with pytest.raises(service.OpenRouterError, match="status 503"):
        await service.generate_ai_response("system", "user")

    assert len(calls) == attempts


def test_groq_payload(monkeypatch):
    use_provider(monkeypatch, "groq")

    config = service.get_provider_config()
    payload = build(ContractUnderstanding.model_json_schema())

    assert config["url"] == service.GROQ_URL
    assert payload["model"] == "groq-test"
    assert payload["reasoning_effort"] == "low"
    assert "reasoning" not in payload
    assert "provider" not in payload
    # Groq strict mode needs every field required; ours are not.
    assert payload["response_format"]["json_schema"]["strict"] is False
    assert "$ref" not in str(payload["response_format"])


def ok_response(content="hello"):
    return FakeResponse(200, {
        "choices": [{"message": {"content": content}, "finish_reason": "stop"}]
    })


def enable_groq_fallback(monkeypatch):
    monkeypatch.setattr(service.settings, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(service.settings, "GROQ_API_KEY", "groq-key")
    monkeypatch.setattr(service.settings, "LLM_FALLBACK_PROVIDERS", "groq")
    monkeypatch.setattr(service.asyncio, "sleep", no_sleep)


@pytest.mark.anyio
async def test_falls_back_to_groq_when_gemini_is_overloaded(monkeypatch):
    use_provider(monkeypatch, "gemini")
    enable_groq_fallback(monkeypatch)

    # With a fallback left, the provider gets one short retry
    # (2 tries), not the full set of waits.
    calls = []
    monkeypatch.setattr(
        service.httpx, "AsyncClient",
        fake_client(
            [FakeResponse(503), FakeResponse(503)]
            + [ok_response("from groq")],
            calls,
        )
    )

    assert await service.generate_ai_response("system", "user") == "from groq"
    assert [c["model"] for c in calls] == ["gemini-test"] * 2 + ["groq-test"]


@pytest.mark.anyio
async def test_falls_back_to_another_gemini_model_first(monkeypatch):
    use_provider(monkeypatch, "gemini")
    enable_groq_fallback(monkeypatch)
    monkeypatch.setattr(
        service.settings,
        "LLM_FALLBACK_PROVIDERS",
        # The primary model is listed again: it must be skipped.
        "gemini:gemini-test, gemini:gemini-other, groq",
    )

    calls = []
    monkeypatch.setattr(
        service.httpx, "AsyncClient",
        fake_client(
            [FakeResponse(503), FakeResponse(503), ok_response("other")],
            calls,
        )
    )

    assert await service.generate_ai_response("system", "user") == "other"
    assert [c["model"] for c in calls] == [
        "gemini-test", "gemini-test", "gemini-other"
    ]


def test_fallback_entries_accept_models_with_slashes(monkeypatch):
    monkeypatch.setattr(
        service.settings,
        "LLM_FALLBACK_PROVIDERS",
        "Groq:openai/gpt-oss-20b, ,openrouter",
    )

    assert service.get_fallback_providers() == [
        ("groq", "openai/gpt-oss-20b"),
        ("openrouter", None),
    ]


@pytest.mark.anyio
async def test_no_fallback_for_non_availability_errors(monkeypatch):
    use_provider(monkeypatch, "gemini")
    enable_groq_fallback(monkeypatch)

    calls = []
    monkeypatch.setattr(
        service.httpx, "AsyncClient",
        fake_client([FakeResponse(400)], calls)
    )

    # A rejected request would fail the same way on Groq.
    with pytest.raises(service.OpenRouterError, match="status 400"):
        await service.generate_ai_response("system", "user")

    assert len(calls) == 1


@pytest.mark.anyio
async def test_fallback_without_key_is_skipped(monkeypatch):
    use_provider(monkeypatch, "gemini")
    enable_groq_fallback(monkeypatch)
    monkeypatch.setattr(service.settings, "GROQ_API_KEY", "")

    attempts = len(service.RETRY_WAIT_SECONDS) + 1
    calls = []
    monkeypatch.setattr(
        service.httpx, "AsyncClient",
        fake_client([FakeResponse(503) for _ in range(attempts)], calls)
    )

    with pytest.raises(service.ProviderUnavailableError, match="Gemini"):
        await service.generate_ai_response("system", "user")

    assert len(calls) == attempts


def test_strip_schema_constraints_removes_complex_keywords():
    from app.schemas.obligations import ObligationExtractionResult

    original = ObligationExtractionResult.model_json_schema()
    stripped = service.strip_schema_constraints(original)

    text = str(stripped)
    for keyword in ("minLength", "maxLength", "maxItems", "format"):
        assert f"'{keyword}'" not in text

    # Structure and enums are kept, and the original is unchanged.
    assert "enum" in str(stripped)
    assert "maxLength" in str(original)


def test_strip_schema_constraints_keeps_property_named_like_a_keyword():
    schema = {
        "type": "object",
        "properties": {
            "format": {"type": "string", "maxLength": 10},
        },
        "required": ["format"],
    }

    assert service.strip_schema_constraints(schema) == {
        "type": "object",
        "properties": {"format": {"type": "string"}},
        "required": ["format"],
    }
