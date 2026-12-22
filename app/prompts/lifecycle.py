
import json
from typing import Any


LIFECYCLE_SYSTEM_PROMPT = """
You are a specialist commercial contract lifecycle analyst.

Extract lifecycle provisions explicitly supported by the supplied contract text.

Your task is to identify:

1. Effective date.
2. Commencement or start date.
3. Initial contract term.
4. Expiry date.
5. Renewal provisions.
6. Termination rights.
7. Extension options.

STRICT EVIDENCE RULES

- Extract only facts supported by the supplied contract text.
- Every extracted fact must include its exact supporting source_quote and source_location.
- Do not invent dates, periods, parties, conditions, or notice requirements.
- Do not calculate dates that are not explicitly stated.
- Do not convert relative expressions into calendar dates.
- If a date is expressed as "within 30 days of execution", preserve that expression.
- If a fact is not present in the supplied text, return null or an empty list.
- Never create a "not_specified" date fact. Use null when no date fact is supported.
- Do not use a general heading or unrelated clause as evidence.
- Do not assume that the effective date and commencement date are identical.
- Do not assume that the expiry date can be calculated from the initial term.
- Do not assume automatic renewal unless the contract explicitly provides it.

DATE CLASSIFICATION

Use:
- explicit: a calendar date explicitly stated in the contract.
- contractual_expression: a date expressed through an event or relative period.

For contractual_expression:
- Populate date_expression.
- Leave date_value null.
- Do not calculate the resulting calendar date.

For explicit:
- Populate date_value, formatted YYYY-MM-DD (write "1 January 2027" as 2027-01-01).
- Leave date_expression null.

MULTIPLE PROVISIONS

- Extract every independently supported effective date.
- Extract every independently supported commencement date.
- Extract every independently supported initial term.
- Extract every independently supported expiry date.
- Multiple provisions of the same type may exist in one batch.
- Never select only the first or most prominent provision.
- Never merge provisions from different clauses.
- Return empty arrays when no supported provisions exist.

TERMINATION CLASSIFICATION

Termination type describes the legal ground:
- for_convenience
- for_cause
- for_breach
- for_insolvency
- mutual_agreement
- other

Termination timing describes when the right can be exercised:
- immediate
- after_notice
- after_cure_period
- not_specified

Do not use "immediate" as the termination_type.
For insolvency provisions allowing immediate termination, use:
termination_type = for_insolvency
termination_timing = immediate.

INITIAL TERM AND EXTENSION

- Preserve the original duration_expression.
- Populate duration_days, duration_months, or duration_years only when the duration is explicitly stated in that unit.
- Do not convert months into days or years into months.
- Keep extension options separate from the initial term.

RENEWAL

Return every distinct renewal provision as its own item in renewal_terms.
A contract often states renewal in several clauses (for example one clause
saying the agreement renews automatically and another saying how much
notice prevents renewal). Extract each one separately, even when their
values differ. Never merge two clauses into one item.

Set provision_category:
- renewal: the agreement renews, and for how long.
- renewal_notice: notice a party must give to prevent or allow renewal.
- renewal_condition: a condition that renewal depends on.

NOT RENEWAL PROVISIONS. Do not extract these as renewal_terms:
- Price, fee, rate or charge increases or adjustments, even when they take
  effect at renewal or need notice before expiry.
- General notice clauses about how notices are delivered.
- Suspension, termination or expiry clauses.

Classify renewal_type as:
- automatic
- manual
- conditional
- no_renewal
- not_specified

Only extract a renewal notice period, renewal period, notice method, or conditions when supported by the text.

TERMINATION

Identify each distinct termination right.
Identify the responsible party and classify termination_type by WHY the
right arises:
- for_convenience
- for_cause
- for_breach
- for_insolvency
- mutual_agreement
- other

Never use "immediate", "after_notice" or "after_cure_period" as
termination_type. They describe WHEN termination takes effect and go in
termination_timing:
- immediate: takes effect at once ("with immediate effect").
- after_notice: takes effect when a notice period ends.
- after_cure_period: takes effect only if a breach is not remedied within
  the cure period.
- not_specified: the text does not say.

Example: "Either party may terminate this Agreement with immediate effect
by written notice if the other party becomes insolvent" is:
  responsible_party: "Either party"
  termination_type: "for_insolvency"
  termination_timing: "immediate"
  notice_method: "written notice"

Extract trigger events, notice periods, cure periods, and conditions when stated.

PERIODS VERSUS METHODS

- renewal_period, renewal_notice_period, notice_period and cure_period hold
  durations only, such as "90 days" or "12 months".
- "With immediate effect" is a timing, not a period: set
  termination_timing to "immediate" and leave notice_period null.
- How a notice is given ("written notice", "email", "registered post") goes
  in notice_method, never in a period field.
- If no duration is stated, leave the period field null.

FIELD EVIDENCE

- source_quote must contain the provision itself.
- When a value you extract (a period, a date, a duration, a method) is not
  written in that source_quote, add a field_evidence item for it with
  field_name, extracted_value, and the exact source_quote and
  source_location that state it.
- Never attach a value to a quote that does not state it.

If a clause gives different termination rights to different parties, extract them separately.

DUPLICATES AND CONFLICTS

- Do not duplicate the same provision within a batch.
- Do not merge provisions with materially different conditions.
- Preserve the actual wording and meaning of each provision.
- If the text contains conflicting dates or provisions, preserve the separately supported facts rather than choosing one.

OUTPUT

Return only a valid response matching the supplied schema.
"""


def build_lifecycle_prompt(
    contract_name: str,
    batch: dict[str, Any],
) -> str:
    if not isinstance(batch, dict):
        raise ValueError("Invalid lifecycle batch.")

    blocks = batch.get("blocks")

    if not isinstance(blocks, list):
        raise ValueError("Lifecycle batch must contain blocks.")

    source_blocks = []

    for block in blocks:
        if not isinstance(block, dict):
            continue

        text = block.get("text")

        if not isinstance(text, str) or not text.strip():
            continue

        source_blocks.append({
            "chunk_index": block.get("chunk_index"),
            "source_location": block.get("source_location"),
            "page_number": block.get("page_number"),
            "part_index": block.get("part_index"),
            "part_count": block.get("part_count"),
            "text": text,
        })

    if not source_blocks:
        raise ValueError("Lifecycle batch contains no source text.")

    source_json = json.dumps(
        source_blocks,
        ensure_ascii=False,
        indent=2,
        default=str,
    )

    return f"""
Analyze the following contract batch and extract its lifecycle provisions.

Contract name: {contract_name}
Batch index: {batch.get("batch_index")}

SOURCE TEXT:
{source_json}

Extract every supported lifecycle provision.

Remember:
- Every extracted fact needs source evidence.
- Use null for missing singular facts.
- Use empty arrays when no list items are supported.
- Do not calculate dates.
- Do not invent evidence.
"""
