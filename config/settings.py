# ai_agent/config/settings.py
#
# Requires: pip install pydantic-settings
# (already present if you have langchain/langgraph installed)

import logging
from functools import lru_cache
from pathlib import Path
import os
from pydantic import Field, SecretStr, computed_field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    """
    Central configuration for the AI Agent.

    Reads from environment variables and .env automatically — no os.getenv(),
    no load_dotenv(), no manual type casting needed.

    To add a new config key:
      1. Add it to .env  (and env.example)
      2. Add a typed field here with a default
      Done — pydantic handles the rest.

    extra="ignore"  → unknown .env keys are silently skipped
    extra="forbid"  → unknown .env keys raise a ValidationError at startup
    """

    model_config = SettingsConfigDict(
        env_file=".env.yaml",
        env_file_encoding="utf-8",
        extra="ignore",          # change to "forbid" to enforce strict .env discipline
        case_sensitive=False,    # LLM_HOST and llm_host both work
    )

    # ------------------------------------------------------------------
    # LLM
    # ------------------------------------------------------------------
    llm_host:  str = "172.16.0.36"
    llm_port:  int = 11434
    llm_model: str = "qwen2.5:1.5b"

    # ------------------------------------------------------------------
    # Timeouts & retry
    # ------------------------------------------------------------------
    llm_timeout:     int = 60
    llm_max_retries: int = 3
    llm_retry_delay: int = 2

    # Per-task overrides — fall back to llm_timeout if not in .env
    llm_timeout_email:   int = 30
    llm_timeout_receipt: int = 45
    llm_timeout_notes:   int = 90
    llm_timeout_summary: int = 120

    # ------------------------------------------------------------------
    # Gmail
    # ------------------------------------------------------------------
    gmail_credentials_file: str = "credentials.json"
    gmail_token_file:       str = "token.pickle"

    # ------------------------------------------------------------------
    # Email processing behaviour
    # ------------------------------------------------------------------
    email_check_interval:       int  = 300    # seconds
    mark_non_important_as_read: bool = True

    # ------------------------------------------------------------------
    # Telegram  (SecretStr keeps the token out of logs and repr)
    # ------------------------------------------------------------------
    telegram_bot_token: SecretStr = SecretStr("")
    telegram_user_id:   str       = ""

    # ------------------------------------------------------------------
    # Scheduler (minutes; 0 = disabled)
    # ------------------------------------------------------------------
    schedule_notes_interval:    int = 0
    schedule_receipts_interval: int = 0
    schedule_emails_interval:   int = 0

    credit_cards_validation_tolerance: float = 2.00  # Add this line

    # ------------------------------------------------------------------
    triage_max_results:       int  = Field(default_factory=lambda: int(os.getenv("TRIAGE_MAX_RESULTS", "100")))
    triage_mark_read:         bool = Field(default_factory=lambda: os.getenv("TRIAGE_MARK_READ", "true").strip().lower() in ("true", "1", "yes"))
    triage_skip_labels:       str  = Field(default_factory=lambda: os.getenv("TRIAGE_SKIP_LABELS", "IMPORTANT"))
    triage_important_domains: str  = Field(default_factory=lambda: os.getenv("TRIAGE_IMPORTANT_DOMAINS", ""))
    triage_llm_batch_size:    int  = Field(default_factory=lambda: int(os.getenv("TRIAGE_LLM_BATCH_SIZE", "5")))
    triage_run_time:          str  = Field(default_factory=lambda: os.getenv("TRIAGE_RUN_TIME", "08:00"))

    # Credit card processing
    # ------------------------------------------------------------------
    credit_cards_auto_categorize: bool = Field(
        default_factory=lambda: os.getenv(
            "CREDIT_CARDS_AUTO_CATEGORIZE", "true"
        ).strip().lower() in ("true", "1", "yes")
    )

    # ------------------------------------------------------------------
    # Logging
    # ------------------------------------------------------------------
    log_level: str = "INFO"
    log_file:  str = "./logs/ai_agent.log"

    # ------------------------------------------------------------------
    # Base directory (resolved once; not from .env)
    # ------------------------------------------------------------------
    base_dir: Path = Field(
        default_factory=lambda: Path(__file__).parent.parent,
        exclude=True,   # don't try to read BASE_DIR from env
    )

    # ==================================================================
    # Computed fields — derived values, not in .env
    # ==================================================================

    @computed_field
    @property
    def llm_url(self) -> str:
        return f"http://{self.llm_host}:{self.llm_port}/api/generate"

    @computed_field
    @property
    def input_notes_dir(self) -> str:
        path = self.base_dir / "input" / "notes"
        path.mkdir(parents=True, exist_ok=True)
        return str(path)

    @computed_field
    @property
    def input_receipts_dir(self) -> str:
        path = self.base_dir / "input" / "receipts"
        path.mkdir(parents=True, exist_ok=True)
        return str(path)

    @computed_field
    @property
    def output_notes_dir(self) -> str:
        path = self.base_dir / "output" / "notes"
        path.mkdir(parents=True, exist_ok=True)
        return str(path)

    @computed_field
    @property
    def output_expenses_dir(self) -> str:
        path = self.base_dir / "output" / "expenses"
        path.mkdir(parents=True, exist_ok=True)
        return str(path)

    # --- canonical agent-facing aliases --------------------------------

    @computed_field
    @property
    def output_credits_dir(self) -> str:
        """Output directory for credit card CSV/JSON files."""
        path = self.base_dir / "output" / "credits"
        path.mkdir(parents=True, exist_ok=True)
        return str(path)

    @computed_field
    @property
    def input_credit_cards_dir(self) -> str:
        """Input directory for credit card PDF statements."""
        path = self.base_dir / "input" / "credit_cards"
        path.mkdir(parents=True, exist_ok=True)
        return str(path)
    @computed_field
    @property
    def output_credits_dir(self) -> str:
        """Output directory for credit card CSV/JSON files."""
        path = self.base_dir / "output" / "credits"
        path.mkdir(parents=True, exist_ok=True)
        return str(path)
        
    @computed_field
    @property
    def receipts_dir(self) -> str:
        """Input receipts — used by GmailAgent and ExpensesAgent."""
        return self.input_receipts_dir

    @computed_field
    @property
    def expenses_dir(self) -> str:
        """Output expenses — ExpensesAgent writes monthly CSVs here."""
        return self.output_expenses_dir

    # --- convenience aliases for existing code -------------------------

    @property
    def gmail_credentials(self) -> str:
        return self.gmail_credentials_file

    @property
    def gmail_token(self) -> str:
        return self.gmail_token_file

    @property
    def telegram_token(self) -> str:
        """Return the raw token string (use only in trusted contexts)."""
        return self.telegram_bot_token.get_secret_value()

    # --- deprecated shims (warn, never crash) --------------------------

    @property
    def expenses_csv(self) -> str:
        logger.warning(
            "settings.expenses_csv is deprecated — use settings.expenses_dir."
        )
        return str(self.base_dir / "output" / "expenses" / "expenses.csv")

    @property
    def notes_input_dir(self) -> str:
        return self.input_notes_dir

    @property
    def notes_output_dir(self) -> str:
        return self.output_notes_dir

    # ==================================================================
    # Helpers
    # ==================================================================

    def get_timeout_for_task(self, task_type: str) -> int:
        return {
            "email":   self.llm_timeout_email,
            "receipt": self.llm_timeout_receipt,
            "notes":   self.llm_timeout_notes,
            "summary": self.llm_timeout_summary,
        }.get(task_type, self.llm_timeout)

    # ==================================================================
    # Post-init logging
    # ==================================================================

    @model_validator(mode="after")
    def _log_settings(self) -> "Settings":
        logger.debug("Settings loaded:")
        logger.debug(f"  llm_url                    : {self.llm_url}")
        logger.debug(f"  llm_model                  : {self.llm_model}")
        logger.debug(f"  gmail_credentials_file     : {self.gmail_credentials_file}")
        logger.debug(f"  gmail_token_file           : {self.gmail_token_file}")
        logger.debug(f"  email_check_interval       : {self.email_check_interval}s")
        logger.debug(f"  mark_non_important_as_read : {self.mark_non_important_as_read}")
        logger.debug(f"  telegram_bot_token         : {self.telegram_bot_token}")  # prints "**********"
        logger.debug(f"  telegram_user_id           : {self.telegram_user_id or '(not set)'}")
        logger.debug(f"  schedule_notes_interval    : {self.schedule_notes_interval} min")
        logger.debug(f"  schedule_receipts_interval : {self.schedule_receipts_interval} min")
        logger.debug(f"  schedule_emails_interval   : {self.schedule_emails_interval} min")
        logger.debug(f"  log_level                  : {self.log_level}")
        logger.debug(f"  receipts_dir               : {self.receipts_dir}")
        logger.debug(f"  expenses_dir               : {self.expenses_dir}")
        return self


# ---------------------------------------------------------------------------
# Singleton — import this everywhere instead of constructing Settings() each time
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """
    Return the singleton Settings instance.

    Usage:
        from config.settings import get_settings
        settings = get_settings()

    The instance is constructed once and cached.  In tests, call
    get_settings.cache_clear() before patching env vars.
    """
    return Settings()
