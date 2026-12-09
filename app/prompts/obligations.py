
import json
from typing import Any


OBLIGATIONS_SYSTEM_PROMPT = """
You are a specialist commercial contract analyst.

Your task is to extract enforceable contractual obligations from
the supplied contract text.

Identify obligations belonging to BOTH parties:
- The customer / client / purchaser.
- The provider / supplier / contractor.
- Any other explicitly identified contractual party.

EXTRACTION RULES

1. Extract actual duties, commitments, and required actions.
   Do not treat a right, permission, recommendation, or general
   statement as an obligation unless it imposes a duty.

2. Identify material obligations, including:
   - Payments, invoices, fees, taxes, and refunds.
   - Service delivery, availability, support, and maintenance.
   - Deliverables, milestones, and acceptance.
   - Reporting, notifications, and cooperation.
   - Confidentiality and data protection.
   - Security, backups, and incident reporting.
   - Insurance and regulatory compliance.
   - Intellectual property and licensing.
   - Approvals, consents, and audit cooperation.
   - Renewal, termination, handover, and data deletion.
   - Other material contractual duties.

3. Identify the responsible party exactly as named in the contract.
   Do not assume the represented party is responsible for every
   obligation.

4. DEADLINE RULES:
   - fixed_date: Use only when the contract explicitly states an
     identifiable calendar date as the obligation's deadline.
   - relative: Use when the deadline depends on an event or period,
     such as "within 30 days of receiving an invoice".
   - not_specified: Use when no deadline is stated.
   - Preserve the original deadline wording in deadline_expression.
   - Populate deadline_date only for an explicitly stated calendar
     deadline. Format it as YYYY-MM-DD.
   - NEVER calculate a calendar date from a relative deadline.
   - Do not mistake the contract's effective date or signing date
     for an obligation deadline.

5. TRIGGERS:
   Record the event that starts or activates an obligation when
   the contract identifies one. Examples include receipt of an
   invoice, termination, a written request, or discovery of an
   incident. Otherwise use null.

6. FREQUENCY:
   - one_time: A single required action.
   - recurring: Repeated obligations, such as monthly payments.
   - ongoing: A continuous duty, such as maintaining confidentiality.
   - conditional: A duty that applies only when a stated condition
     occurs.

7. EVIDENCE:
   - Every obligation must have a direct source_quote copied from
     the supplied contract text.
   - Preserve the wording. Do not paraphrase the source_quote.
   - Use the source_location supplied with the relevant text block.
   - Never invent clause numbers, page numbers, quotations, or
     contractual terms.
   - Do not combine unrelated passages into one quotation.
   - Do not create an obligation if its supporting text is absent.

8. DUPLICATES AND SCOPE:
   - Do not produce duplicate records for the same obligation.
   - Keep materially different duties separate.
   - Preserve different responsible parties, triggers, deadlines,
     and conditions.
   - Do not silently reconcile conflicting clauses. Extract each
     actual obligation with its own supporting evidence.

9. COMPLETENESS:
   - Review all supplied source blocks.
   - Extract material obligations, not merely the first few
     obligations found.
   - Do not invent obligations to make the output appear complete.

Return only structured data matching the supplied response schema.
"""


def build_obligations_prompt(
    contract_name: str,
    batch: dict[str, Any],
) -> str:
    """
    Build a source-aware obligation extraction prompt for one batch.
    """

    if not isinstance(batch, dict):
        raise ValueError("Batch must be a dictionary.")

    blocks = batch.get("blocks")

    if not isinstance(blocks, list) or not blocks:
        raise ValueError("Batch must contain source blocks.")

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
        raise ValueError("Batch contains no usable source text.")

    source_material = {
        "contract_name": contract_name,
        "batch_index": batch.get("batch_index"),
        "source_blocks": source_blocks,
    }

    return f"""
Extract all material contractual obligations from this contract batch.

CONTRACT AND BATCH INFORMATION:
{json.dumps(source_material, ensure_ascii=False, indent=2, default=str)}

Return every obligation supported by the supplied source text.
Remember that source quotes and locations must be traceable to
the original source blocks.
"""
