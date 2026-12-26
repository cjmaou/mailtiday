from __future__ import annotations
# main.py

import logging
import os
import sys
import signal
import threading
import time
import asyncio  
from utils.privacy import install_privacy_filter, mask_email
from utils.runtime_mode import enforce_release_logging, is_compiled_release, source_trace_enabled
logger = logging.getLogger(__name__)


_master_orchestrator = None
_telegram_agent = None


def _configure_logging(settings=None, service_mode: bool = False):
    enforce_release_logging()
    if settings is None:
        from gmail.settings import get_settings
        settings = get_settings()
    
    level_name = os.getenv("LOG_LEVEL", "INFO").strip().upper()
    level = (
        logging.WARNING if is_compiled_release()
        else getattr(logging, level_name, None) or logging.INFO
    )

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
_lock_file_handle = None


def _acquire_single_instance_lock(settings):
    """Takes an exclusive, non-blocking OS file lock at startup to prevent dual polling."""
    global _lock_file_handle

    lock_dir = getattr(settings, "cache_dir", None) or settings.log_file.parent
    lock_dir.mkdir(parents=True, exist_ok=True)
    lock_path = lock_dir / "gmail_agent.lock"

    fh = open(lock_path, "w")
    try:
        if sys.platform == "win32":
            import msvcrt
            fh.write(" ")
            fh.flush()
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        print(
            f"❌ Another instance of this agent already appears to be running "
            f"(lock held on {lock_path}). Refusing to start a second copy, since "
            f"two instances sharing one Telegram token will fight over getUpdates "
            f"and one of them will silently stop responding."
        )
        sys.exit(1)

    fh.seek(0)
    fh.write(str(os.getpid()))
    fh.flush()
    _lock_file_handle = fh


def signal_handler(sig, frame):
    global _master_orchestrator, _shutdown_requested

    if _shutdown_requested:
        print("\n🛑 Force exiting immediately (second interrupt received)...")
        os._exit(1)

    _shutdown_requested = True
    print("\n🛑 Shutting down environment, please wait gracefully... (press Ctrl+C again to force quit)")
    if _master_orchestrator and hasattr(_master_orchestrator, "gmail_manager"):
        try:
            _master_orchestrator.gmail_manager.stop_polling()
        except:
            pass

    os._exit(0)


def run_telegram_bot(settings, master_orchestrator):
    """Runs the Telegram agent on a dedicated event loop and handles reconnects safely."""
    from telegram_agent import TelegramAgent

    retry_delay = 5
    max_retry_delay = 60
    log = logging.getLogger(__name__)

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    while not _shutdown_requested:
        try:
            agent = TelegramAgent(settings, master_orchestrator)
            agent.gmail_manager = getattr(master_orchestrator, 'gmail_manager', None)
            loop.run_until_complete(agent.start())
        except Exception:
            # Telegram exceptions can contain the bot-token-bearing API URL.
            log.error("Telegram client engine thread crashed; reconnecting.")

        if _shutdown_requested:
            break

        log.warning(f"🔁 Telegram bot thread ended unexpectedly - restarting in {retry_delay}s...")
        time.sleep(retry_delay)
        retry_delay = min(retry_delay * 2, max_retry_delay)

    try:
        loop.close()
    except Exception:
        pass


def main():
    global _master_orchestrator, _telegram_agent
    from utils.env_loader import load_project_env
    from utils.runtime_paths import resolve_data_dir
    from utils.profile_lifecycle import ensure_profile_access
    load_project_env()
    ensure_profile_access(resolve_data_dir())
    
    from gmail.settings import get_settings
    settings = get_settings()
    
    _configure_logging(settings)
    from utils.logging_setup import setup_logging
    active_log_file = setup_logging(settings.log_file)
    _acquire_single_instance_lock(settings)
    logger = logging.getLogger("main")
    logger.info("Starting MailTiday - local AI email assistant")
    logger.info("Log file: %s", active_log_file)
    if is_compiled_release():
        from utils.update_check import start_update_checks
        start_update_checks()
    if not is_compiled_release():
        if source_trace_enabled():
            logger.warning("Source AI tracing is enabled on stderr; prompts and email inputs may contain private data.")
        else:
            logger.info("Source AI tracing is off; set GMAIL_AI_DEBUG_TRACE=1 before launch to print AI requests locally.")

    from utils.license import get_license
    lic = get_license()
    if lic.licensed:
        logger.info(f"🔑 Licensed to {mask_email(lic.email or '')} ({lic.license_id}), "
                    f"updates until {lic.updates_until}")
    elif lic.local_trial:
        logger.info("%s: %s day(s) remaining, ends %s; full Pro features and account allowances.",
                    lic.display_name, lic.trial_days_remaining, lic.trial_ends_utc)
    else:
        logger.warning("Mail processing unavailable: %s", lic.reason)

    from utils.secrets_vault import get_secret
    from master_orchestrator import MasterOrchestrator
    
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
        tg_thread = threading.Thread(
            target=run_telegram_bot,
            args=(settings, _master_orchestrator),
            daemon=True
        )
        tg_thread.start()
        logger.info("Telegram bot thread started; command readiness is not yet confirmed.")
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
            if result.get("status") == "success":
                logger.info(
                    f"Initial processing cycle completed successfully.\n"
                    f"   Scanned: {result.get('scanned', 0)} | "
                    f"Receipts Saved: {result.get('receipts_saved', 0)} | "
                    f"Expenses Total: ${result.get('expenses_total', 0.0):.2f}"
                )
            else:
                logger.warning(
                    "Initial mailbox scan did not complete (%s): %s | Scanned: %s",
                    result.get("status"), result.get("message") or "See account errors above.",
                    result.get("scanned", 0),
                )
            logger.debug(f"Initial processing cycle completed: {result}")
        else:
            logger.error("Initial mailbox scan returned an invalid result; no successful scan was confirmed.")

    except Exception as e:
        logger.error(f"Startup execution thread fault: {e}")

    print("\n" + "=" * 60)
    print("📡 STARTING PERIODIC GMAIL POLLING")
    print("=" * 60)
    
    try:
        gmail_manager.start_polling()
        logger.info("✅ Gmail polling active. Press Ctrl+C to stop.")
        while True:
            time.sleep(60)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
