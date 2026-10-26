from __future__ import annotations
# gmail/settings.py
"""Settings - Load from config.env file and Secure Vault."""

import os
from pathlib import Path
from typing import Optional
from utils.env_loader import load_project_env, ENV_FILE_PATH
from pydantic_settings import BaseSettings
from pydantic import ConfigDict

class Settings(BaseSettings):
    """Application settings with environment variable support."""
    
    model_config = ConfigDict(
        extra="ignore",
        env_file=str(ENV_FILE_PATH),
        env_file_encoding="utf-8",
        arbitrary_types_allowed=True,
    )
    
    # ─── Application Name ──────────────────────────────────────────────────
    APP_NAME: str = "gmail_agent"  # Default fallback if directory changes
    APP_NAME_OVERRIDE: Optional[str] = None
    
    # ─── Base Directory ────────────────────────────────────────────────────
    BASE_DIR_OVERRIDE: Optional[Path] = None
    
    # ─── IMAP IDLE ──────────────────────────────────────────────────────────
    gmail_email: str = ""
    gmail_app_password: str = ""
    gmail_imap_server: str = "imap.gmail.com"
    
    # ─── LLM ────────────────────────────────────────────────────────────────
    llm_url: str = "http://localhost:11434/api/generate"
    llm_host: str = "localhost"
    llm_port: int = 11434
    llm_model: str = "qwen2.5:1.5b"
    llm_timeout: int = 120
    llm_max_retries: int = 3
    llm_retry_delay: int = 2
    
    # ─── Self-Learning ──────────────────────────────────────────────────────
    gmail_self_learn: bool = True
    gmail_max_learn_patterns: int = 1000
    
    # ─── Telegram ────────────────────────────────────────────────────────────
    telegram_token: str = ""
    telegram_user_id: str = ""
    
    # ─── Scheduler ──────────────────────────────────────────────────────────
    schedule_gmail_time: str = "08:00"
    schedule_expenses_time: str = "09:00"
    schedule_notes_time: str = "10:00"
    schedule_credit_cards_time: str = "11:00"
    
    # ─── Logging ────────────────────────────────────────────────────────────
    log_level: str = "INFO"
    log_name: str = ""  # Only the log filename, e.g., "gmail_agent.log"
    
    # ─── License ────────────────────────────────────────────────────────────
    license_key: str = ""
    license_server_url: str = ""
    ai_agent_license_key: str = ""
    
    # ─── Old Gmail OAuth (deprecated) ──────────────────────────────────────
    gmail_token: str = ""
    gmail_credentials: str = ""
    gmail_account_configs: list = []
    
    # ─── Properties ────────────────────────────────────────────────────────
    
    @property
    def app_name(self) -> str:
        if self.APP_NAME_OVERRIDE:
            return self.APP_NAME_OVERRIDE
        return self.APP_NAME
    
    @property
    def base_dir(self) -> Path:
        """Get the base directory in user's home: ~/.<project_name>/"""
        if self.BASE_DIR_OVERRIDE:
            return self.BASE_DIR_OVERRIDE.expanduser()
        
        env_dir = os.getenv('GMAIL_AGENT_DATA_DIR')
        if env_dir:
            return Path(env_dir).expanduser()
        
        return Path.home() / f'.{self.app_name}'
    
    @property
    def logs_dir(self) -> Path:
        """Get the logs directory in user's home."""
        log_dir = self.base_dir / 'logs'
        log_dir.mkdir(parents=True, exist_ok=True)
        return log_dir
    
    @property
    def log_file(self) -> Path:
        """Get the log file path in user's home."""
        log_filename = self.log_name if self.log_name else f'{self.app_name}.log'
        return self.logs_dir / log_filename
    
    @property
    def cache_dir(self) -> Path:
        cache_dir = self.base_dir / 'cache'
        cache_dir.mkdir(parents=True, exist_ok=True)
        return cache_dir
    
    @property
    def data_dir(self) -> Path:
        data_dir = self.base_dir / 'data'
        data_dir.mkdir(parents=True, exist_ok=True)
        return data_dir
    
    @property
    def config_dir(self) -> Path:
        config_dir = self.base_dir / 'config'
        config_dir.mkdir(parents=True, exist_ok=True)
        return config_dir
    
    @property
    def template_dir(self) -> Path:
        template_dir = self.base_dir / 'templates'
        template_dir.mkdir(parents=True, exist_ok=True)
        return template_dir
    
    @property
    def receipts_dir(self) -> Path:
        receipts_dir = self.data_dir / 'receipts'
        receipts_dir.mkdir(parents=True, exist_ok=True)
        return receipts_dir
    
    @property
    def expenses_dir(self) -> Path:
        expenses_dir = self.data_dir / 'expenses'
        expenses_dir.mkdir(parents=True, exist_ok=True)
        return expenses_dir
    
    @property
    def prompt_cache(self) -> Path:
        return self.cache_dir / 'gmail_prompt.enc'
    
    @property
    def pattern_cache(self) -> Path:
        return self.cache_dir / 'patterns.json'
    
    @property
    def sender_cache(self) -> Path:
        return self.cache_dir / 'sender_cache.json'
    
    @property
    def processed_emails(self) -> Path:
        """Get the processed emails cache file path."""
        return self.cache_dir / 'tracker_email.json'
    
    @property
    def license_file(self) -> Path:
        return self.base_dir / 'license.json'


# ─── Singleton & Unified Factory ─────────────────────────────────────────────

_settings: Optional[Settings] = None


def get_settings() -> Settings:
    """Get the global settings instance, performing a unified environment load."""
    global _settings
    
    if _settings is None:
        # 1. First ingest config.env variables
        load_project_env()
        
        # 2. Synchronously intercept and unlock vault keys on the main thread
        try:
            from utils.secrets_vault import _load_vault_blob
            vault_secrets = _load_vault_blob(force_reload=True)
            
            if vault_secrets:
                # Mirror keys straight into os.environ for Pydantic and downstream config files
                for key, val in vault_secrets.items():
                    if val:
                        os.environ[key] = str(val)
        except Exception:
            pass

        _settings = Settings()
    
    return _settings