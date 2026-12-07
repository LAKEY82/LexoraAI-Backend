
from app.schemas.analysis_results import ContractUnderstanding

from app.prompts.understanding import (
    UNDERSTANDING_SYSTEM_PROMPT,
    build_understanding_user_prompt
)

from app.services.openrouter_service import (
    generate_ai_response,
    OpenRouterError
)


async def understand_contract(
    contract_text: str,
    company_context: dict
) -> dict:

    if not contract_text or not contract_text.strip():
        raise ValueError("Contract text is empty.")

    # Avoid silently sending only part of a contract.
    if len(contract_text) > 60000:
        raise ValueError(
            "Contract text is too large for this initial "
            "analysis implementation. Document chunking is "
            "required before analyzing this contract."
        )

    required_context = [
        "company_name",
        "represented_party_name",
        "business_context"
    ]

    for field in required_context:
        if not company_context.get(field):
            raise ValueError(
                f"Missing company context field: {field}"
            )

    user_prompt = build_understanding_user_prompt(
        company_context=company_context,
        contract_text=contract_text
    )

    response_schema = ContractUnderstanding.model_json_schema()

    ai_result = await generate_ai_response(
        system_prompt=UNDERSTANDING_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        response_schema=response_schema,
        temperature=0.1,
        max_tokens=16000
    )

    # Validate the AI response using our Pydantic model.
    validated_result = ContractUnderstanding.model_validate(
        ai_result
    )

    return validated_result.model_dump()
