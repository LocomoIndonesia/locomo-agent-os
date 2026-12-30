import os

class Settings:
    # Version & Identity (Single Source of Truth)
    OS_VERSION: str = os.getenv("LOCOMO_OS_VERSION", "12.5")
    GATEWAY_VERSION: str = os.getenv("LOCOMO_GATEWAY_VERSION", "12.5.0")
    # Database
    DB_URL: str = os.getenv("DATABASE_URL", "")
    # Local Embedding Provider & Model (AD-015)
    OLLAMA_URL: str = os.getenv("OLLAMA_URL", "http://ollama-local:11434")
    EMBEDDING_MODEL: str = os.getenv("EMBEDDING_MODEL", "qwen3-embedding:0.6b")
    EMBEDDING_DIM: int = int(os.getenv("EMBEDDING_DIM", "1024"))
    EMBEDDING_COLUMN: str = os.getenv("EMBEDDING_COLUMN", "embedding_v2")
    LEGACY_EMBEDDING_MODEL: str = os.getenv("LEGACY_EMBEDDING_MODEL", "qwen2.5:1.5b")
    LEGACY_EMBEDDING_DIM: int = int(os.getenv("LEGACY_EMBEDDING_DIM", "1536"))
    # Generative LLM Defaults
    DEFAULT_OLLAMA_LLM_MODEL: str = os.getenv("OLLAMA_LLM_MODEL", "qwen2.5:1.5b")
    DEFAULT_GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-1.5-flash")
    # Runtime Paths & Gateway URLs
    LOCOMO_HOME: str = os.getenv("LOCOMO_HOME", os.path.expanduser("~/.locomo.agent"))
    LOCOMO_ENV: str = os.getenv("LOCOMO_ENV", "development")
    GATEWAY_URL: str = os.getenv(
        "GATEWAY_URL",
        "http://localhost:8000" if os.getenv("LOCOMO_ENV") == "production" else "http://localhost:8100"
    )
    GATEWAY_INTERNAL_URL: str = os.getenv(
        "GATEWAY_INTERNAL_URL",
        "http://127.0.0.1:8000" if os.getenv("LOCOMO_ENV") == "production" else "http://127.0.0.1:8100"
    )
    GATEWAY_WS_URL: str = os.getenv(
        "GATEWAY_WS_URL",
        GATEWAY_URL.replace("https://", "wss://").replace("http://", "ws://")
    )

    def __init__(self):
        if not self.DB_URL:
            # Let's not raise here instantly to allow importing in scripts without DB
            pass

settings = Settings()
