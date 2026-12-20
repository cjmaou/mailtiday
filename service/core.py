from __future__ import annotations
# service/core.py
"""
Service core - shared logic for running as a service across platforms.
Extracted from main.py with print statements removed for headless operation.
"""

import logging
import os
import signal
import sys
from pathlib import Path
from typing import Optional, Any, TYPE_CHECKING

from utils.env_loader import load_project_env
from utils.runtime_mode import enforce_release_logging

if TYPE_CHECKING:
    from gmail.account_manager import GmailAccountManager


logger = logging.getLogger(__name__)

# Global reference for cleanup
_manager: Optional[GmailAccountManager] = None
_shutting_down = False


def configure_logging(settings) -> None:
    """Configure root logging using settings."""
    enforce_release_logging()
    level_name = os.getenv("LOG_LEVEL", "INFO").strip().upper()
    level = getattr(logging, level_name, None)

    if not isinstance(level, int):
        level = logging.INFO

    log_file = settings.log_file
    log_file.parent.mkdir(parents=True, exist_ok=True)

    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    root_logger.handlers.clear()

    # Console handler (minimal for service mode - mainly for debugging)
    if os.getenv("SERVICE_DEBUG", "false").lower() == "true":
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(level)
        console_format = logging.Formatter(
            "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S"
        )
        console_handler.setFormatter(console_format)
        root_logger.addHandler(console_handler)

    # File handler
    try:
        file_handler = logging.FileHandler(
            log_file,
            mode='a',
            encoding='utf-8'
        )
        file_handler.setLevel(level)
        file_format = logging.Formatter(
            "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S"
        )
        file_handler.setFormatter(file_format)
        root_logger.addHandler(file_handler)

        logger.info(f"📝 Logging to: {log_file}")
        logger.info(f"📁 App data: {settings.base_dir}")
    except Exception as e:
        logging.warning(f"⚠️ Could not create log file: {e}")


def ensure_imap_connection(imap_client) -> bool:
    """Ensure the IMAP client is connected."""
    if not imap_client:
        logger.error("❌ IMAP client is None")
        return False

    if imap_client.client is not None:
        logger.debug("✅ IMAP client already connected")
        return True

    logger.info("🔌 IMAP client not connected, attempting to connect...")
    try:
        if imap_client.connect():
            logger.info("✅ IMAP client connected successfully")
            return True
        else:
            logger.error("❌ IMAP client connection failed")
            return False
    except Exception as e:
        logger.error(f"❌ IMAP client connection error: {e}")
        return False


class AgentService:
    """Core service for running the Gmail agent as a background service."""
    
    def __init__(self):
        self.settings = None
        self.llm_client = None
        self.manager = None
        self._initialized = False
    
    def initialize(self) -> bool:
        """Initialize the service components."""
        if self._initialized:
            return True
        
        load_project_env()
        from utils.profile_lifecycle import ensure_profile_access
        from utils.runtime_paths import resolve_data_dir
        ensure_profile_access(resolve_data_dir())
        from gmail.settings import get_settings
        from gmail.imap_client import get_imap_client
        from gmail.account_manager import GmailAccountManager
        self.settings = get_settings()
        configure_logging(self.settings)
        from utils.runtime_mode import is_compiled_release
        if is_compiled_release():
            from utils.update_check import start_update_checks
            start_update_checks()
        
        logger.info(f"📁 App name: {self.settings.app_name}")
        logger.info(f"📁 Base directory: {self.settings.base_dir}")
        
        # Initialize LLM Client
        logger.info("🤖 Initializing LLM client...")
        try:
            self.llm_client = self._create_llm_client()
            logger.info(f"✅ LLM client initialized (model: {self.settings.llm_model})")
        except Exception as e:
            logger.error(f"❌ Failed to initialize LLM client: {e}")
            return False
        
        # Initialize IMAP Client
        logger.info("📡 Initializing IMAP client...")
        imap_client = get_imap_client()
        
        if not imap_client:
            logger.error("❌ Failed to get IMAP client instance")
            return False
        
        if not ensure_imap_connection(imap_client):
            logger.error("❌ IMAP client not connected")
            return False
        
        # Initialize Gmail Manager
        logger.info("📇 Initializing GmailAccountManager...")
        try:
            self.manager = GmailAccountManager(self.settings, self.llm_client)
            global _manager
            _manager = self.manager
            logger.info("✅ GmailAccountManager initialized")
        except Exception as e:
            logger.error(f"❌ Failed to initialize GmailAccountManager: {e}")
            return False
        
        self._initialized = True
        return True
    
    def _create_llm_client(self):
        """Create LLM client based on configuration."""
        backend = os.getenv("LLM_BACKEND", "ollama").lower()
        
        if backend == "local" or backend == "llama":
            # Use local llama.cpp
            from llm.local_llama_client import LocalLLamaClient
            return LocalLLamaClient(self.settings)
        else:
            # Default: use Ollama HTTP client
            from utils.llm_utils import LLMClient
            return LLMClient(self.settings)
    
    def run_once(self, max_results: int = 50) -> dict:
        """Run a single processing pass."""
        if not self._initialized:
            if not self.initialize():
                return {"error": "Service not initialized", "processed": 0}
        
        try:
            return self.manager.process_all(max_results)
        except Exception as e:
            logger.error(f"❌ Error processing emails: {e}")
            return {"error": str(e), "processed": 0}
    
    def start_idle(self):
        """Start periodic mailbox polling (legacy service entry point)."""
        if not self._initialized:
            if not self.initialize():
                logger.error("❌ Service not initialized")
                return
        
        logger.info("📡 Starting Gmail polling...")
        try:
            self.manager.start_polling()
        except Exception as e:
            logger.error(f"❌ Gmail polling error: {e}")
            raise
    
    def stop(self):
        """Stop the service."""
        global _shutting_down
        _shutting_down = True
        
        if self.manager:
            try:
                self.manager.stop_polling()
                logger.info("✅ Gmail polling stopped")
            except Exception as e:
                logger.error(f"❌ Error stopping manager: {e}")


# Singleton instance
_service: Optional[AgentService] = None


def get_service() -> AgentService:
    """Get or create the service instance."""
    global _service
    if _service is None:
        _service = AgentService()
    return _service


def signal_handler(sig, frame):
    """Handle Ctrl+C gracefully."""
    global _shutting_down
    
    if _shutting_down:
        print("\n⚠️ Force exiting...")
        sys.exit(0)
    
    _shutting_down = True
    print("\n🛑 Graceful shutdown initiated...")
    logger.info("🛑 SIGINT received, initiating graceful shutdown...")
    
    service = get_service()
    service.stop()
    
    print("✅ Shutdown complete")
    sys.exit(0)