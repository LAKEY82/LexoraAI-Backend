
from app.services.contract_secgmentation_service import (
    split_text_block,
    create_source_blocks,
    create_batches
)


def test_split_text_block():
    text = (
        "This is the first sentence. "
        "This is the second sentence. "
        "This is the third sentence."
    )

    pieces = split_text_block(text, 50)

    assert len(pieces) > 1

    # Verify no content was lost.
    assert " ".join(pieces) == text


def test_create_source_blocks():
    chunks = [
        {
            "chunk_index": 0,
            "source_location": "page_1",
            "page_number": 1,
            "text": "This is a test contract paragraph."
        }
    ]

    blocks = create_source_blocks(chunks, 12000)

    assert len(blocks) == 1
    assert blocks[0]["source_location"] == "page_1"
    assert blocks[0]["chunk_index"] == 0


def test_create_batches():
    blocks = [
        {
            "chunk_index": 0,
            "source_location": "page_1",
            "page_number": 1,
            "part_index": 0,
            "part_count": 1,
            "text": "A" * 400
        },
        {
            "chunk_index": 1,
            "source_location": "page_2",
            "page_number": 2,
            "part_index": 0,
            "part_count": 1,
            "text": "B" * 400
        },
        {
            "chunk_index": 2,
            "source_location": "page_3",
            "page_number": 3,
            "part_index": 0,
            "part_count": 1,
            "text": "C" * 400
        }
    ]

    batches = create_batches(blocks, 850)

    assert len(batches) == 2
    assert batches[0]["char_count"] <= 850
    assert batches[1]["char_count"] <= 850
