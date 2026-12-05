
import re

from app.db.session import get_database


# Approximately 3,000 tokens for many English-language documents.
# This is a character-based limit, not an exact token count.
DEFAULT_MAX_BATCH_CHARS = 12_000


def split_text_block(text: str, max_chars: int) -> list[str]:
    """
    Split a large text block without unnecessarily breaking
    paragraphs or sentences.
    """

    text = text.strip()

    if not text:
        return []

    if len(text) <= max_chars:
        return [text]

    # First preference: split by paragraphs.
    paragraphs = re.split(r"\n\s*\n", text)

    pieces = []

    for paragraph in paragraphs:
        paragraph = paragraph.strip()

        if not paragraph:
            continue

        if len(paragraph) <= max_chars:
            pieces.append(paragraph)
            continue

        # Second preference: split oversized paragraphs by sentences.
        sentences = re.split(r"(?<=[.!?])\s+", paragraph)

        current_piece = ""

        for sentence in sentences:
            sentence = sentence.strip()

            if not sentence:
                continue

            # A single sentence might exceed the limit.
            if len(sentence) > max_chars:
                if current_piece:
                    pieces.append(current_piece)
                    current_piece = ""

                # Final fallback: split by words.
                words = sentence.split()
                word_piece = ""

                for word in words:
                    candidate = (
                        f"{word_piece} {word}".strip()
                    )

                    if len(candidate) > max_chars and word_piece:
                        pieces.append(word_piece)
                        word_piece = word
                    else:
                        word_piece = candidate

                if word_piece:
                    pieces.append(word_piece)

                continue

            candidate = (
                f"{current_piece} {sentence}".strip()
            )

            if len(candidate) > max_chars and current_piece:
                pieces.append(current_piece)
                current_piece = sentence
            else:
                current_piece = candidate

        if current_piece:
            pieces.append(current_piece)

    return pieces


def create_source_blocks(
    chunks: list[dict],
    max_chars: int
) -> list[dict]:
    """
    Convert MongoDB extraction chunks into smaller,
    source-aware blocks.
    """

    source_blocks = []

    for chunk in chunks:
        text = chunk.get("text", "").strip()

        if not text:
            continue

        pieces = split_text_block(text, max_chars)

        for part_index, piece in enumerate(pieces):
            source_blocks.append({
                "chunk_index": chunk["chunk_index"],
                "source_location": chunk["source_location"],
                "page_number": chunk.get("page_number"),
                "part_index": part_index,
                "part_count": len(pieces),
                "text": piece
            })

    return source_blocks


def create_batches(
    source_blocks: list[dict],
    max_chars: int
) -> list[dict]:
    """
    Group source blocks into batches without exceeding
    the configured character limit.
    """

    batches = []
    current_blocks = []
    current_chars = 0

    for block in source_blocks:
        block_text = block["text"]
        block_length = len(block_text)

        # Add separator length when calculating the batch size.
        separator_length = 2 if current_blocks else 0

        if (
            current_blocks
            and current_chars + separator_length + block_length > max_chars
        ):
            batches.append(current_blocks)
            current_blocks = []
            current_chars = 0
            separator_length = 0

        current_blocks.append(block)
        current_chars += separator_length + block_length

    if current_blocks:
        batches.append(current_blocks)

    result = []

    for batch_index, blocks in enumerate(batches):
        batch_text = "\n\n".join(
            block["text"] for block in blocks
        )

        result.append({
            "batch_index": batch_index,
            "char_count": len(batch_text),
            "block_count": len(blocks),
            "source_locations": list(dict.fromkeys(
                block["source_location"] for block in blocks
            )),
            "blocks": blocks,
            "text": batch_text
        })

    return result


async def prepare_contract_batches(
    contract_id: str,
    user_id: str,
    max_chars: int = DEFAULT_MAX_BATCH_CHARS
) -> dict:
    """
    Load the active extraction belonging to the user
    and prepare source-aware AI batches.
    """

    if max_chars < 1000:
        raise ValueError(
            "max_chars must be at least 1000."
        )

    db = get_database()

    # 1. Verify contract ownership.
    contract = await db.contracts.find_one({
        "contract_id": contract_id,
        "user_id": user_id
    })

    if not contract:
        raise ValueError("Contract not found.")

    extraction = contract.get("extraction", {})

    # 2. Ensure extraction is complete.
    if extraction.get("status") != "completed":
        raise ValueError(
            "Contract extraction is not completed."
        )

    extraction_id = extraction.get("extraction_id")

    if not extraction_id:
        raise ValueError(
            "Contract does not have an active extraction ID."
        )

    # 3. Load only chunks from the active extraction.
    query = {
        "contract_id": contract_id,
        "user_id": user_id,
        "extraction_id": extraction_id
    }

    cursor = (
        db.contract_chunks
        .find(query)
        .sort("chunk_index", 1)
    )

    chunks = await cursor.to_list(length=None)

    if not chunks:
        raise ValueError(
            "No extracted text chunks were found."
        )

    # 4. Convert chunks into source-aware blocks.
    source_blocks = create_source_blocks(
        chunks=chunks,
        max_chars=max_chars
    )

    if not source_blocks:
        raise ValueError(
            "The extracted document contains no usable text."
        )

    # 5. Group blocks into AI batches.
    batches = create_batches(
        source_blocks=source_blocks,
        max_chars=max_chars
    )

    return {
        "contract_id": contract_id,
        "extraction_id": extraction_id,
        "original_filename": contract["original_filename"],
        "total_source_chunks": len(chunks),
        "total_source_blocks": len(source_blocks),
        "total_batches": len(batches),
        "max_batch_chars": max_chars,
        "batches": batches
    }
