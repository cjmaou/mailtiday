# main.py

import logging
import os
import sys
import signal
import threading
import time
import asyncio  # ✅ Required for the thread's event loop
from dotenv import load_dotenv

load_dotenv()

from utils.privacy import install_privacy_filter, mask_email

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

    # ─── Silencing External Polling Frameworks ───────────────────────
    # Silence HTTPX request logs (like POST /getUpdates "HTTP/1.1 200 OK")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    
    # Silence internal python-telegram-bot connection tracking
    logging.getLogger("telegram").setLevel(logging.WARNING)
    logging.getLogger("telegram.ext").setLevel(logging.WARNING)

_shutdown_requested = False


def signal_handler(sig, frame):
    global _master_orchestrator, _shutdown_requested

    if _shutdown_requested:
        # Second Ctrl+C: the user wants out NOW. A background job (e.g. a
        # still-running local-LLM classification pass with no cooperative
        # cancellation point) may never finish on its own - don't make them
        # wait for it.
        print("\n🛑 Force exiting immediately (second interrupt received)...")
        os._exit(1)

    _shutdown_requested = True
    print("\n🛑 Shutting down environment, please wait gracefully... (press Ctrl+C again to force quit)")
    if _master_orchestrator and hasattr(_master_orchestrator, "gmail_manager"):
        try:
            _master_orchestrator.gmail_manager.stop_idle()
        except:
            pass

    # ✅ concurrent.futures.ThreadPoolExecutor - which asyncio.to_thread()
    # uses via the default executor - registers an atexit hook that BLOCKS
    # interpreter shutdown until every submitted task completes. If a
    # /check_email command is still mid-flight (classifying up to 50 emails
    # via a local LLM, with no way to cooperatively cancel that work),
    # sys.exit() would sit waiting on that hook forever - which is exactly
    # why repeated Ctrl+C previously did nothing. os._exit() skips Python's
    # cleanup machinery (atexit hooks included) for an immediate, real exit,
    # after we've already made a best-effort attempt to stop_idle() above.
    os._exit(0)


def run_telegram_bot(tg_agent):
    """Thread target worker loop that establishes a valid event loop context."""
    try:
        # ✅ Create and establish a fresh asynchronous event loop inside this specific subthread
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        
        # ✅ Run the initialization and polling runner within the new loop context
        loop.run_until_complete(tg_agent.start())
    except Exception as e:
        logging.getLogger(__name__).error(f"Telegram client engine thread crash: {e}")


def main():
    global _master_orchestrator, _telegram_agent
    
    from gmail.settings import get_settings
    settings = get_settings()
    _configure_logging(settings)
    
    logger = logging.getLogger("main")
    logger.info("Initializing Workspace Orchestration Platforms...")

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

    try:
        from utils.secrets_vault import get_secret
    except ImportError:
        def get_secret(name, default=None):
            return os.getenv(name, default)

    # Look up environment parameters for tokens
    token = get_secret("TELEGRAM_BOT_TOKEN") or getattr(settings, 'telegram_token', None)
    user_id = get_secret("TELEGRAM_USER_ID") or getattr(settings, 'telegram_user_id', None)
    
    if token:
        settings.telegram_token = token
        settings.telegram_user_id = user_id
        
        logger.info("Connecting Telegram Interface Core Context...")
        _telegram_agent = TelegramAgent(settings, _master_orchestrator)
        _telegram_agent.gmail_manager = gmail_manager
        
        # Deploy Telegram polling inside a daemon subthread worker loop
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
        print(f"✅ Initial processing cycle completed: {result}")
    except Exception as e:
        logger.error(f"Startup execution thread fault: {e}")

    print("\n" + "=" * 60)
    print("📡 DEPLOYING PERSISTENT IMAP INBOX LISTENER")
    print("=" * 60)
    
    try:
        gmail_manager.start_idle()
        logger.info("✅ Listening for new emails (round-robin IDLE thread running). Press Ctrl+C to stop.")
        # start_idle() now launches a background daemon thread and returns
        # immediately (needed so it can round-robin across multiple accounts
        # from one thread instead of blocking on a single account forever).
        # Without something keeping the main thread alive, the process would
        # reach the end of main() and exit immediately, taking the daemon
        # IDLE thread down with it. This loop is that keep-alive.
        while True:
            time.sleep(60)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()