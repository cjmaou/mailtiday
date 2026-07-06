# main.py - Updated with graceful shutdown

import logging
import os
import sys
import signal
from pathlib import Path

from dotenv import load_dotenv

from gmail.settings import get_settings
from gmail.imap_client import get_imap_client
from gmail.account_manager import GmailAccountManager
from utils.llm_utils import LLMClient

# ─── Load .env ──────────────────────────────────────────────────────────────
load_dotenv()

# ─── Global reference for cleanup ──────────────────────────────────────────
_manager = None
_shutting_down = False


def _configure_logging():
    """Configure root logging using settings."""
    settings = get_settings()
    
    level_name = os.getenv("LOG_LEVEL", "INFO").strip().upper()
    level = getattr(logging, level_name, None)

    if not isinstance(level, int):
        level = logging.INFO

    # ─── Get log file from settings (FULL PATH) ──────────────────────────────
    log_file = settings.log_file
    
    # Create logs directory if it doesn't exist
    log_file.parent.mkdir(parents=True, exist_ok=True)
    
    # ─── Configure root logger ──────────────────────────────────────────────
    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    root_logger.handlers.clear()
    
    # ─── Console Handler ──────────────────────────────────────────────────
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(level)
    console_format = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )
    console_handler.setFormatter(console_format)
    root_logger.addHandler(console_handler)
    
    # ─── File Handler ─────────────────────────────────────────────────────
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
        
        logger = logging.getLogger(__name__)
        logger.info(f"📝 Logging to: {log_file}")
        logger.info(f"📁 App data: {settings.base_dir}")
    except Exception as e:
        logging.warning(f"⚠️ Could not create log file: {e}")


_configure_logging()
logger = logging.getLogger(__name__)


def signal_handler(sig, frame):
    """Handle Ctrl+C gracefully."""
    global _shutting_down
    
    if _shutting_down:
        # If already shutting down, just exit
        print("\n⚠️ Force exiting...")
        sys.exit(0)
    
    _shutting_down = True
    print("\n🛑 Graceful shutdown initiated...")
    logger.info("🛑 SIGINT received, initiating graceful shutdown...")
    
    if _manager:
        try:
            _manager.stop_idle()
            logger.info("✅ IDLE listener stopped")
        except Exception as e:
            logger.error(f"❌ Error stopping manager: {e}")
    
    print("✅ Shutdown complete")
    sys.exit(0)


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


def main():
    """Main entry point."""
    global _manager
    
    settings = get_settings()
    
    print("=" * 60)
    print("🚀 GMAIL AGENT")
    print("=" * 60)
    
    logger.info(f"📁 App name: {settings.app_name}")
    logger.info(f"📁 Base directory: {settings.base_dir}")
    logger.info(f"📝 Log file: {settings.log_file}")
    
    # ─── Initialize LLM Client ─────────────────────────────────────────────
    logger.info("🤖 Initializing LLM client...")
    try:
        llm_client = LLMClient(settings)
        logger.info(f"✅ LLM client initialized (model: {settings.llm_model})")
    except Exception as e:
        logger.error(f"❌ Failed to initialize LLM client: {e}")
        print(f"\n❌ ERROR: LLM client initialization failed: {e}")
        return
    
    # ─── Initialize IMAP Client ────────────────────────────────────────────
    logger.info("📡 Initializing IMAP client...")
    imap_client = get_imap_client()
    
    if not imap_client:
        logger.error("❌ Failed to get IMAP client instance")
        print("\n❌ ERROR: IMAP client not initialized")
        print("   Check GMAIL_EMAIL and GMAIL_APP_PASSWORD in .env")
        return
    
    # ─── Ensure Connection ─────────────────────────────────────────────────
    if not ensure_imap_connection(imap_client):
        logger.error("❌ IMAP client not connected")
        print("\n❌ ERROR: IMAP client not connected")
        print("   Check:")
        print("   1. GMAIL_EMAIL in .env")
        print("   2. GMAIL_APP_PASSWORD in .env")
        print("   3. Internet connection")
        print("   4. IMAP is enabled in Gmail settings")
        return
    
    # ─── Initialize Gmail Manager ──────────────────────────────────────────
    logger.info("📇 Initializing GmailAccountManager...")
    try:
        manager = GmailAccountManager(settings, llm_client)
        _manager = manager
        logger.info("✅ GmailAccountManager initialized")
    except Exception as e:
        logger.error(f"❌ Failed to initialize GmailAccountManager: {e}")
        print(f"\n❌ ERROR: GmailAccountManager initialization failed: {e}")
        return
    
    # ─── Set up signal handlers ─────────────────────────────────────────────
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    # ─── POLL ONCE AT STARTUP ──────────────────────────────────────────────
    print("\n" + "=" * 60)
    print("📬 CHECKING FOR UNREAD EMAILS")
    print("=" * 60)
    
    try:
        result = manager.process_all(50)
        print(f"✅ Initial processing complete: {result}")
    except Exception as e:
        logger.error(f"❌ Failed to process emails: {e}")
        print(f"❌ Error: {e}")
    
    print("")
    
    # ─── START IDLE LISTENER ──────────────────────────────────────────────
    print("=" * 60)
    print("📡 STARTING IDLE LISTENER")
    print("=" * 60)
    print("   Waiting for new email notifications...")
    print("   Press Ctrl+C to stop")
    print("")
    
    try:
        manager.start_idle()
    except KeyboardInterrupt:
        # Signal handler already handles this
        pass
    except Exception as e:
        logger.error(f"❌ Unexpected error in IDLE listener: {e}")
        print(f"\n❌ ERROR: {e}")
        manager.stop_idle()


if __name__ == "__main__":
    main()