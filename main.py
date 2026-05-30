# ai_agent/main.py

import logging
import sys
import os
from pathlib import Path
from logging.handlers import RotatingFileHandler

from config.settings import get_settings
from agents.master_agent import MasterAgent
from agents.telegram_agent import TelegramAgent
from agents.gmail_account_manager import GmailAccountManager

# Suppress verbose httpx and telegram logs
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("telegram").setLevel(logging.WARNING)
logging.getLogger("telegram.ext").setLevel(logging.WARNING)

# ── Bootstrap logging (before settings are loaded) ───────────────────────────
log_dir = Path("logs")
log_dir.mkdir(exist_ok=True)

file_handler = RotatingFileHandler(
    log_dir / "main.log",
    maxBytes=10 * 1024 * 1024,
    backupCount=5,
    encoding="utf-8",
)
console_handler = logging.StreamHandler(sys.stdout)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[file_handler, console_handler],
)

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _reconfigure_logging(settings) -> None:
    """Switch log level and file path to whatever .env says."""
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    logging.getLogger().setLevel(level)

    log_path = Path(settings.log_file)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    rotating = RotatingFileHandler(
        log_path,
        maxBytes=10 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    rotating.setFormatter(
        logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")
    )
    root = logging.getLogger()
    for h in list(root.handlers):
        if isinstance(h, RotatingFileHandler):
            root.removeHandler(h)
    root.addHandler(rotating)
    logger.debug(
        f"Logging reconfigured: level={settings.log_level} file={settings.log_file}"
    )


def cleanup_old_logs() -> None:
    """Remove log files older than 30 days."""
    try:
        from datetime import datetime, timedelta
        cutoff = (datetime.now() - timedelta(days=30)).timestamp()
        for log_file in Path("logs").glob("*.log*"):
            if log_file.stat().st_mtime < cutoff:
                log_file.unlink()
                logger.info(f"Removed old log: {log_file}")
    except Exception as exc:
        logger.warning(f"Could not clean old logs: {exc}")


def _print_gmail_account_status(manager: GmailAccountManager) -> None:
    """Log a one-line summary of each Gmail account's auth state."""
    for info in manager.list_accounts():
        state = (
            "⚠️  needs first-time auth"  if info["needs_first_auth"]
            else "✓  authenticated"       if info["token_file_exists"]
            else "✗  missing credentials" if not info["credentials_file_exists"]
            else "?"
        )
        enabled_flag = "" if info["enabled"] else " [DISABLED]"
        logger.info(f"  Gmail [{info['name']}]{enabled_flag}: {state}")


# ─────────────────────────────────────────────────────────────────────────────
# CLI loop
# ─────────────────────────────────────────────────────────────────────────────

def run_cli_loop(master_agent, gmail_manager: GmailAccountManager) -> None:
    """Interactive terminal interface used when Telegram is not configured."""
    print("\n" + "=" * 50)
    print("🚀 AI AGENT COMMAND LINE INTERFACE")
    print("=" * 50)
    master_agent.list_commands()

    while True:
        try:
            command = input("\nAgent > ").strip()

            if not command:
                continue

            if command.lower() in ("quit", "exit", "q"):
                print("Shutting down…")
                break

            if command.lower() in ("help", "?", "list"):
                master_agent.list_commands()
                continue

            if command.lower() == "status":
                status = master_agent.get_status()
                print("\n📊 System Status:")
                print(f"  Initialized : {status['initialized']}")
                print(f"  Agents      : {status['agents']}")
                print(f"  History     : {status['history_count']} commands")
                continue

            # ── Gmail multi-account commands ─────────────────────────────
            if command.lower() == "gmail accounts":
                for info in gmail_manager.list_accounts():
                    print(
                        f"  {info['name']:20s} "
                        f"enabled={info['enabled']} "
                        f"token={info['token_file_exists']} "
                        f"creds={info['credentials_file_exists']}"
                    )
                continue

            if command.lower() == "gmail unread":
                counts = gmail_manager.get_unread_counts()
                print("\n📬 Unread counts:")
                for name, count in counts.items():
                    icon = "✉️ " if count >= 0 else "⚠️ "
                    value = str(count) if count >= 0 else "auth error"
                    print(f"  {icon} {name}: {value}")
                continue

            if command.lower() == "gmail process all":
                print("🔄 Processing all Gmail accounts…")
                results = gmail_manager.process_all(max_results=50)
                for account, res in results.items():
                    status_icon = "✅" if res.get("status") == "success" else "❌"
                    print(
                        f"  {status_icon} [{account}] "
                        f"processed={res.get('processed', '?')} "
                        f"marked_read={res.get('marked_read', '?')} "
                        f"— {res.get('message', '')}"
                    )
                continue

            # ── General command passthrough ──────────────────────────────
            print(f"🔄 Processing: {command}…")
            result = master_agent.execute(command)
            print(f"\n✅ Result: {result.get('result', 'Command executed')}")
            if result.get("error"):
                print(f"❌ Error: {result['error']}")

        except KeyboardInterrupt:
            print("\n\nUse 'exit' to close the agent.")
        except Exception as exc:
            logger.error(f"Error processing command: {exc}")
            print(f"❌ An error occurred: {exc}")


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

def main() -> None:
    try:
        cleanup_old_logs()

        # 1. Settings
        settings = get_settings()
        _reconfigure_logging(settings)
        logger.info("🚀 AI Agent starting…")
        logger.info(f"LLM URL            : {settings.llm_url}")
        logger.info(f"Notes directory    : {settings.notes_input_dir}")
        logger.info(f"Receipts directory : {settings.receipts_dir}")
        logger.info(f"Credentials dir    : {settings.credentials_dir}")

        # 2. Master agent
        master_agent = MasterAgent(settings)
        logger.info("✅ Master Agent initialised")

        # 3. Multi-account Gmail manager
        #    llm_client is whatever MasterAgent exposes — adjust attribute name
        #    if your MasterAgent stores it under a different name.
        llm_client = getattr(master_agent, "llm_client", None)
        gmail_manager = GmailAccountManager(settings, llm_client)

        logger.info(f"✅ GmailAccountManager ready — {len(gmail_manager)} active account(s)")
        _print_gmail_account_status(gmail_manager)

        # 4. Scheduler
        #    Register the multi-account Gmail job so the scheduler calls
        #    process_all() instead of a single-account method.
        master_agent.start_scheduler()

        #    Patch the scheduler's Gmail job if MasterAgent exposes a way
        #    to register callable tasks.  If your scheduler is APScheduler
        #    you can do:
        #
        #      scheduler.add_job(
        #          gmail_manager.process_all,
        #          trigger="cron",
        #          hour=int(settings.schedule_gmail_time.split(":")[0]),
        #          minute=int(settings.schedule_gmail_time.split(":")[1]),
        #          id="gmail_multi_account",
        #          replace_existing=True,
        #      )
        #
        #    Leave the above commented until you verify MasterAgent's
        #    scheduler object is accessible here.
        logger.info("✅ Background scheduler started")

        # 5. Execution mode
        has_telegram = (
            hasattr(settings, "telegram_token")
            and settings.telegram_token
            and settings.telegram_token != "your_telegram_bot_token_here"
        )

        if has_telegram:
            try:
                telegram_agent = TelegramAgent(settings, master_agent)
                # Inject the gmail_manager so Telegram command handlers can
                # call gmail_manager.process_all() / get_unread_counts() etc.
                telegram_agent.gmail_manager = gmail_manager
                logger.info("✅ Telegram agent initialised")

                print("\n" + "=" * 50)
                print("🤖 TELEGRAM MODE ACTIVE")
                print("=" * 50)
                print("✓ Bot is live — send /help in Telegram to get started")
                print("✓ Press Ctrl+C to stop")
                print("=" * 50 + "\n")

                telegram_agent.start()

            except Exception as exc:
                logger.error(f"Failed to start Telegram bot: {exc}")
                print(f"\n⚠️  Telegram failed to connect: {exc}")
                print("Falling back to CLI mode…\n")
                run_cli_loop(master_agent, gmail_manager)
        else:
            logger.warning("⚠️  Telegram token not configured — running in CLI mode")
            print("\n⚠️  Telegram token not found in .env")
            print("To enable Telegram, add TELEGRAM_BOT_TOKEN to .env")
            print("Starting CLI mode…\n")
            run_cli_loop(master_agent, gmail_manager)

    except KeyboardInterrupt:
        logger.info("\n🛑 Shutting down AI Agent…")
        print("\n\n👋 Goodbye!")
    except Exception as exc:
        logger.critical(f"❌ Fatal error during startup: {exc}", exc_info=True)
        print(f"\n❌ Fatal error: {exc}")
        sys.exit(1)
    finally:
        logger.info("AI Agent shutdown complete")


if __name__ == "__main__":
    main()
