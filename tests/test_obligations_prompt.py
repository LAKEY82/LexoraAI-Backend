
import pytest

from app.prompts.obligations import (
    OBLIGATIONS_SYSTEM_PROMPT,
    build_obligations_prompt,
)


def sample_batch():
    return {
        "batch_index": 0,
        "blocks": [
            {
                "chunk_index": 2,
                "source_location": "Clause 4.2, Page 5",
                "page_number": 5,
                "part_index": 0,
                "part_count": 1,
                "text": (
                    "The Customer shall pay all undisputed invoices "
                    "within thirty (30) calendar days of receipt."
                ),
            },
            {
                "chunk_index": 3,
                "source_location": "Clause 9.4, Page 7",
                "page_number": 7,
                "part_index": 0,
                "part_count": 1,
                "text": (
                    "The Provider shall notify the Customer of a "
                    "personal data breach within 48 hours."
                ),
            },
        ],
    }


def test_build_obligations_prompt_includes_contract_and_source_text():
    prompt = build_obligations_prompt(
        "Managed IT Services Agreement",
        sample_batch(),
    )

    assert "Managed IT Services Agreement" in prompt
    assert "Clause 4.2, Page 5" in prompt
    assert "within thirty (30) calendar days" in prompt
    assert "Clause 9.4, Page 7" in prompt
    assert "within 48 hours" in prompt


def test_prompt_preserves_source_block_metadata():
    prompt = build_obligations_prompt(
        "Managed IT Services Agreement",
        sample_batch(),
    )

    assert '"chunk_index": 2' in prompt
    assert '"page_number": 5' in prompt
    assert '"part_index": 0' in prompt


def test_prompt_rejects_missing_source_blocks():
    with pytest.raises(ValueError, match="source blocks"):
        build_obligations_prompt(
            "Agreement",
            {"batch_index": 0, "blocks": []},
        )


def test_prompt_rejects_non_dictionary_batch():
    with pytest.raises(ValueError, match="dictionary"):
        build_obligations_prompt(
            "Agreement",
            None,
        )


def test_system_prompt_prevents_calculated_relative_deadlines():
    assert "NEVER calculate a calendar date from a relative deadline" in (
        OBLIGATIONS_SYSTEM_PROMPT
    )


def test_system_prompt_requires_source_evidence():
    assert "direct source_quote" in OBLIGATIONS_SYSTEM_PROMPT
    assert "source_location" in OBLIGATIONS_SYSTEM_PROMPT


def test_system_prompt_extracts_both_parties_obligations():
    assert "BOTH parties" in OBLIGATIONS_SYSTEM_PROMPT
    assert "customer" in OBLIGATIONS_SYSTEM_PROMPT.lower()
    assert "provider" in OBLIGATIONS_SYSTEM_PROMPT.lower()
