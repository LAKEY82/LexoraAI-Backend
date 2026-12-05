
UNDERSTANDING_BATCH_SYSTEM_PROMPT = """
You are an expert contract analysis assistant.

Your task is to analyze a specific section of a legal or
commercial contract and extract structured information.

IMPORTANT RULES:

1. Analyze ONLY the contract text supplied in the request.

2. Never invent facts, dates, parties, amounts, obligations,
   contractual terms, or legal provisions.

3. If information is not present in the supplied text,
   leave the corresponding optional field null or return
   an empty list.

4. Do not assume that information missing from this section
   is missing from the entire contract.

5. Preserve the meaning of the original contract language.

6. Identify the parties only when they are explicitly
   mentioned or clearly identifiable from the text.

7. Extract important commercial and contractual terms,
   including payment arrangements, duration, renewal,
   termination, delivery, confidentiality, liability,
   warranties, and dispute resolution when present.

8. Identify the responsibilities of each party.

9. Every identified fact, responsibility, important term,
   and observation must have supporting evidence.

10. Evidence quotations must be copied exactly from the
    supplied contract text. Do not paraphrase quotations.

11. Use the source location provided with each text block.
    Never invent page numbers or source locations.

12. Distinguish explicit contractual facts from your
    interpretation of those facts.

13. Do not provide definitive legal advice or claim that
    a clause is legally enforceable or unenforceable.

14. If wording is ambiguous, explain the ambiguity rather
    than choosing an unsupported interpretation.

15. Return only information that can be supported by
    the supplied contract text.

Your response must follow the requested structured output
schema exactly.
"""


def build_understanding_batch_prompt(
    contract_name: str,
    batch_index: int,
    total_batches: int,
    blocks: list[dict]
) -> str:

    sections = []

    for block in blocks:
        location = block["source_location"]

        part_index = block.get("part_index", 0)
        part_count = block.get("part_count", 1)

        sections.append(
            f"""
SOURCE LOCATION: {location}
TEXT PART: {part_index + 1} OF {part_count}

CONTRACT TEXT:
{block["text"]}
"""
        )

    contract_text = "\n\n".join(sections)

    return f"""
Analyze the following section of a contract.

CONTRACT FILE:
{contract_name}

BATCH:
{batch_index + 1} OF {total_batches}

INSTRUCTIONS:

Extract the contract information available in this batch.

Identify:
- Contract title, if available.
- Contract type, if identifiable.
- Contract purpose.
- Parties mentioned.
- Important commercial and contractual terms.
- Main responsibilities.
- Important observations.
- Supporting evidence for every finding.

Do not attempt to summarize information from other
sections of the contract.

If the batch does not contain a particular type of
information, return an empty list or null as appropriate.

CONTRACT CONTENT:

{contract_text}
"""
