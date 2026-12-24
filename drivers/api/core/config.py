import os

class Settings:
    DB_URL: str = os.getenv("DATABASE_URL", "")
    OLLAMA_URL: str = os.getenv("OLLAMA_URL", "http://ollama-local:11434")
    EMBEDDING_MODEL: str = os.getenv("EMBEDDING_MODEL", "qwen2.5:1.5b")
    EMBEDDING_DIM: int = int(os.getenv("EMBEDDING_DIM", "1536"))
    LOCOMO_HOME: str = os.getenv("LOCOMO_HOME", "/root/.locomo.agent")

    def __init__(self):
        if not self.DB_URL:
            # Let's not raise here instantly to allow importing in scripts without DB
            pass

settings = Settings()
