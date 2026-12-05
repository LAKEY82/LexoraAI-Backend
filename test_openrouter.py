
import asyncio

from app.services.openrouter_service import generate_ai_response


async def main():
    result = await generate_ai_response(
        system_prompt="You are a helpful assistant.",
        user_prompt="Reply with exactly: OpenRouter connection successful.",
        temperature=0
    )

    print("OpenRouter response:")
    print(result)


if __name__ == "__main__":
    asyncio.run(main())
