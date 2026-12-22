from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Only the fields declared here are loaded from .env.
    # A variable in .env that is NOT declared here is ignored (extra="ignore").

    # App
    APP_NAME: str = "Contract Intelligence API"
    APP_VERSION: str = "0.1.0"
    DEBUG: bool = False
    API_V1_PREFIX: str = "/api/v1"

    # Browser origins allowed to call the API (the Next.js frontend).
    # Comma-separated; override in .env for other hosts or ports.
    CORS_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000"

    # MongoDB: no default, so the app refuses to start if these are missing from .env
    MONGODB_URL: str
    DATABASE_NAME: str

    #JWT configuration
    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"

    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # Google sign-in (Google Cloud Console > OAuth client > Web application).
    # Off until both are set. The redirect address must match the one
    # registered with Google exactly.
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = (
        "http://localhost:8000/api/v1/auth/google/callback"
    )
    # Where the browser is sent back to after signing in with Google.
    FRONTEND_URL: str = "http://localhost:3000"

    # Supabase (file storage): no default, so the app refuses to start if missing from .env
    SUPABASE_URL: str
    SUPABASE_SECRET_KEY: str  # server-side key: never send it to a browser or commit it
    SUPABASE_BUCKET: str

    # LLM providers
    # OpenRouter decisions (decision_service.py)
    OPENROUTER_API_KEY: str = ""
    OPENROUTER_MODEL: str = "perplexity/pplx-decider-v1.3:free"
    OPENROUTER_DECISIONS_URL: str = "https://openrouter.ai/api/alpha/decisions"

    # OpenRouter chat (openrouter_service.py)
    OPENROUTER_CHAT_API_KEY: str = ""
    # Must support structured outputs (strict JSON schema): Gemma 4 free does not.
    OPENROUTER_CHAT_MODEL: str = "nvidia/nemotron-3.5-super-vl:free"
    # Reasoning models spend output tokens "thinking" before answering.
    # "low" leaves room for the JSON answer. Use "" for models without
    # reasoning support.
    OPENROUTER_CHAT_REASONING_EFFORT: str = "low"
    OPENROUTER_CHAT_TIMEOUT_SECONDS: float = 300.0

    # Which AI provider openrouter_service.py calls: "gemini" or "openrouter".
    LLM_PROVIDER: str = "gemini"

    # Gemini (Google AI Studio key), called through Google's
    # OpenAI-compatible endpoint. The model must support structured outputs.
    GEMINI_API_KEY: str = ""
    # gemini-2.5-flash is closed to new users. 3.5-flash-lite is fast;
    # gemini-3.5-flash is slower but may analyse more thoroughly.
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"
    # Thinking budget: "none", "low", "medium" or "high".
    # "none" turns thinking off on Flash models; "" sends nothing.
    GEMINI_REASONING_EFFORT: str = "low"
    # Groq (console.groq.com key), OpenAI-compatible endpoint.
    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "openai/gpt-oss-120b"
    # gpt-oss models accept "low", "medium" or "high"; "" sends nothing.
    GROQ_REASONING_EFFORT: str = "low"

    # Tried in order when LLM_PROVIDER is unavailable (rate limited,
    # overloaded, timed out). Comma-separated "provider" or
    # "provider:model" entries. Each Gemini model has its own
    # capacity, so another Gemini model is the best first fallback.
    # Groq's free tier allows only ~8,000 tokens a minute, so it is
    # last. Providers without a key are skipped.
    LLM_FALLBACK_PROVIDERS: str = (
        "gemini:gemini-3.5-flash,"
        "gemini:gemini-3.1-flash-lite,"
        "groq"
    )

    LLM_TIMEOUT_SECONDS: float = 60.0

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
