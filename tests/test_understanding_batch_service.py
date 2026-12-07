
from app.prompts.understanding_batch import (
    UNDERSTANDING_BATCH_SYSTEM_PROMPT,
    build_understanding_batch_prompt,
)


def test_build_understanding_batch_prompt():

    blocks = [
        {
            "source_location": "page_1",
            "part_index": 0,
            "part_count": 1,
            "text": "This agreement is between ABC and XYZ."
        },
        {
            "source_location": "page_2",
            "part_index": 0,
            "part_count": 1,
            "text": "Payment must be made within 30 days."
        }
    ]

    prompt = build_understanding_batch_prompt(
        contract_name="test_contract.pdf",
        batch_index=0,
        total_batches=2,
        blocks=blocks
    )

    assert "test_contract.pdf" in prompt
    assert "BATCH:" in prompt
    assert "1 OF 2" in prompt

    assert "page_1" in prompt
    assert "page_2" in prompt

    assert "Payment must be made within 30 days." in prompt


def test_prompt_preserves_split_block_metadata():

    blocks = [
        {
            "source_location": "page_3",
            "part_index": 1,
            "part_count": 2,
            "text": "This is the second part."
        }
    ]

    prompt = build_understanding_batch_prompt(
        contract_name="agreement.pdf",
        batch_index=1,
        total_batches=3,
        blocks=blocks
    )

    assert "TEXT PART: 2 OF 2" in prompt
    assert "page_3" in prompt


def test_batch_system_prompt_covers_commercial_risks():

    prompt = UNDERSTANDING_BATCH_SYSTEM_PROMPT.lower()

    required_topics = [
        "unilateral fee increases",
        "price adjustments",
        "annual or periodic price escalation",
        "maximum limit",
        "mutual agreement",
        "late-payment interest",
        "additional charges",
        "automatic renewal",
        "liability caps",
        "termination",
    ]

    for topic in required_topics:
        assert topic in prompt, (
            f"Commercial risk instruction missing: {topic}"
        )


def test_batch_system_prompt_evaluates_price_adjustments():

    prompt = UNDERSTANDING_BATCH_SYSTEM_PROMPT.lower()

    required_instructions = [
        "which party has the right to increase the price",
        "whether the increase requires mutual agreement",
        "whether the increase is subject to a percentage cap",
        "how much advance notice is required",
        "whether the other party can reject the increase",
        "whether the other party can terminate without penalty",
    ]

    for instruction in required_instructions:
        assert instruction in prompt, (
            f"Price adjustment instruction missing: {instruction}"
        )


def test_batch_system_prompt_evaluates_liability_limitations():

    prompt = UNDERSTANDING_BATCH_SYSTEM_PROMPT.lower()

    required_instructions = [
        "which party benefits from the limitation",
        "how the liability cap is calculated",
        "whether the cap is proportionate to the contract value",
        "liability exclusions",
        "confidentiality breaches",
        "intellectual property infringement",
    ]

    for instruction in required_instructions:
        assert instruction in prompt, (
            f"Liability evaluation instruction missing: {instruction}"
        )


def test_batch_system_prompt_preserves_evidence_and_avoids_false_risks():

    prompt = UNDERSTANDING_BATCH_SYSTEM_PROMPT.lower()

    required_instructions = [
        "exact source_quote",
        "source_location",
        "do not invent financial amounts",
        "do not assume that every price increase",
        "do not automatically classify every contractual",
        "reasonably identifiable disadvantage",
    ]

    for instruction in required_instructions:
        assert instruction in prompt, (
            f"Evidence or risk-quality instruction missing: {instruction}"
        )
