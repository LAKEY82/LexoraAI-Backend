from app.services.evidence_validation_service import (
    verify_evidence_against_chunks,
)
from app.utils.text_cleanup import collapse_dot_leaders


def test_collapses_table_of_contents_leaders():
    text = "3. Scope of Services . . . . . . . . . . . . 4"

    assert collapse_dot_leaders(text) == "3. Scope of Services ... 4"


def test_collapses_unspaced_dot_runs():
    assert collapse_dot_leaders("Term..........5") == "Term ... 5"


def test_keeps_normal_punctuation():
    text = "Clause 7.3 applies. See 1.2 and 3.4. Fees are USD 2,000.00."

    assert collapse_dot_leaders(text) == text


def test_quote_from_collapsed_text_matches_original_chunk():
    chunks = [
        {
            "chunk_index": 0,
            "source_location": "page_2",
            "page_number": 2,
            "text": "3. Scope of Services . . . . . . . . . . 4",
        }
    ]

    result = verify_evidence_against_chunks(
        source_quote="3. Scope of Services ... 4",
        source_location="page_2",
        chunks=chunks,
    )

    assert result["status"] == "normalized_match"
