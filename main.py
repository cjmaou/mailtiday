# main.py

import logging
import os
import sys
import signal
import threading
import time
import asyncio  
from utils.privacy import install_privacy_filter, mask_email
logger = logging.getLogger(__name__)


_master_orchestrator = None
_telegram_agent = None


def _configure_logging(settings=None, service_mode: bool = False):
    if settings is None:
        from gmail.settings import get_settings
        settings = get_settings()
    
    level_name = os.getenv("LOG_LEVEL", "INFO").strip().upper()
    level = getattr(logging, level_name, None) or logging.INFO

    log_file = settings.log_file
    log_file.parent.mkdir(parents=True, exist_ok=True)
    
    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    root_logger.handlers.clear()
    
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(level)
    console_handler.setFormatter(logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    ))
    root_logger.addHandler(console_handler)

    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("telegram").setLevel(logging.WARNING)
    logging.getLogger("telegram.ext").setLevel(logging.WARNING)

_shutdown_requested = False


def signal_handler(sig, frame):
    global _master_orchestrator, _shutdown_requested

    if _shutdown_requested:
        print("\n🛑 Force exiting immediately (second interrupt received)...")
        os._exit(1)

    _shutdown_requested = True
    print("\n🛑 Shutting down environment, please wait gracefully... (press Ctrl+C again to force quit)")
    if _master_orchestrator and hasattr(_master_orchestrator, "gmail_manager"):
        try:
            _master_orchestrator.gmail_manager.stop_idle()
        except:
            pass

    os._exit(0)


def run_telegram_bot(tg_agent):
    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.run_until_complete(tg_agent.start())
    except Exception as e:
        logging.getLogger(__name__).error(f"Telegram client engine thread crash: {e}")


def main():
    global _master_orchestrator, _telegram_agent
    
    # Trigger loading sequence: locks foreground thread, handles getpass, and maps to os.environ
    from gmail.settings import get_settings
    settings = get_settings()
    
    _configure_logging(settings)
    logger = logging.getLogger("main")
    logger.info("Initializing Workspace Orchestration Platforms...")

    from utils.secrets_vault import get_secret
    from master_orchestrator import MasterOrchestrator
    from telegram_agent import TelegramAgent
    
    try:
        _master_orchestrator = MasterOrchestrator(settings)
    except Exception as e:
        logger.error(f"Failed to launch master core engine: {e}")
        return

    gmail_manager = getattr(_master_orchestrator, 'gmail_manager', None)
    if not gmail_manager:
        logger.error("❌ Gmail connection context not established. Verify setup credentials.")
        return

    token = get_secret("TELEGRAM_BOT_TOKEN") or getattr(settings, 'telegram_token', None)
    user_id = get_secret("TELEGRAM_USER_ID") or getattr(settings, 'telegram_user_id', None)
    
    if token:
        settings.telegram_token = token
        settings.telegram_user_id = user_id
        
        logger.info("Connecting Telegram Interface Core Context...")
        _telegram_agent = TelegramAgent(settings, _master_orchestrator)
        _telegram_agent.gmail_manager = gmail_manager
        
        tg_thread = threading.Thread(target=run_telegram_bot, args=(_telegram_agent,), daemon=True)
        tg_thread.start()
        logger.info("✅ Telegram bot active and monitoring commands.")
    else:
        logger.warning("⚠️ TELEGRAM_BOT_TOKEN absent within setup profile. Skipping chatbot engine.")

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    print("\n" + "=" * 60)
    print("📬 RUNNING STARTUP MAILBOX RECONCILIATION SCAN")
    print("=" * 60)
    try:
        result = gmail_manager.process_all(50)
        if isinstance(result, dict):
                    # Using logger instead of print ensures the file identity is logged
                    logger.info(
                        f"✅ Initial processing cycle completed successfully.\n"
                        f"   Scanned: {result.get('scanned', 0)} | "
                        f"Receipts Saved: {result.get('receipts_saved', 0)} | "
                        f"Expenses Total: ${result.get('expenses_total', 0.0):.2f}"
                    )
                    logger.debug(f"Initial processing cycle completed: {result}")
        else:
            logger.info(f"✅ Initial processing cycle completed: {result}")

    except Exception as e:
        logger.error(f"Startup execution thread fault: {e}")

    print("\n" + "=" * 60)
    print("📡 DEPLOYING PERSISTENT IMAP INBOX LISTENER")
    print("=" * 60)
    
    try:
        gmail_manager.start_idle()
        logger.info("✅ Listening for new emails (round-robin IDLE thread running). Press Ctrl+C to stop.")
        while True:
            time.sleep(60)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()