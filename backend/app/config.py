import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
for env_candidate in [Path("/etc/secrets/.env"), BASE_DIR.parent / ".env", BASE_DIR / ".env"]:
    if env_candidate.is_file():
        load_dotenv(env_candidate)


class Settings:
    """Application settings loaded from environment variables."""

    def __init__(self) -> None:
        self.groq_api_key: str = os.getenv("GROQ_API_KEY", "").strip().strip('"').strip("'")
        self.gemini_api_key: str = os.getenv("GEMINI_API_KEY", "").strip().strip('"').strip("'")
        self.openrouter_api_key: str = os.getenv("OPENROUTER_API_KEY", "").strip().strip('"').strip("'")
        self.llm_provider: str = os.getenv("LLM_PROVIDER", "auto").strip().lower()
        self.escalation_max_turns: int = int(os.getenv("ESCALATION_MAX_TURNS", "6"))
        self.min_turns_before_escalate: int = int(os.getenv("MIN_TURNS_BEFORE_ESCALATE", "2"))
        self.pipecat_tts_voice: str = os.getenv("PIPECAT_TTS_VOICE", "en-US-AriaNeural").strip()
        self.database_url: str = os.getenv(
            "DATABASE_URL",
            f"sqlite+aiosqlite:///{(BASE_DIR / 'support_tickets.db').as_posix()}",
        )

    def active_provider(self) -> str:
        """Resolve which free AI provider is currently active."""
        if self.llm_provider in {"groq", "gemini", "openrouter", "demo"}:
            if self.llm_provider == "groq" and self.groq_api_key:
                return "groq"
            if self.llm_provider == "gemini" and self.gemini_api_key:
                return "gemini"
            if self.llm_provider == "openrouter" and self.openrouter_api_key:
                return "openrouter"
            if self.llm_provider == "demo":
                return "demo"
        if self.gemini_api_key:
            return "gemini"
        if self.groq_api_key:
            return "groq"
        if self.openrouter_api_key:
            return "openrouter"
        return "demo"


settings = Settings()
