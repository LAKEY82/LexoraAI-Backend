
from app.prompts.understanding_batch import (
    build_understanding_batch_prompt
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
