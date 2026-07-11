# main.py - Entry point for Gmail Agent with Presidio privacy filtering

import logging
import os
import sys
import signal
from pathlib import Path

from dotenv import load_dotenv

# ─── Load .env ──────────────────────────────────────────────────────────────
load_dotenv()

# ─── Import privacy utilities ─────────────────────────────────────────────
from utils.privacy import install_privacy_filter, mask_email

# ─── Global reference for cleanup ──────────────────────────────────────────
_manager = None
_shutting_down = False


def _configure_logging(settings=None, service_mode: bool = False):
    """Configure root logging using settings."""
    if settings is None:
        from gmail.settings import get_settings
        settings = get_settings()
    
    level_name = os.getenv("LOG_LEVEL", "INFO").strip().upper()
    level = getattr(logging, level_name, None)

    if not isinstance(level, int):
        level = logging.INFO

    log_file = settings.log_file
    
    log_file.parent.mkdir(parents=True, exist_ok=True)
    
    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    root_logger.handlers.clear()
    
    if not service_mode or os.getenv("SERVICE_DEBUG", "false").lower() == "true":
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(level)
        console_format = logging.Formatter(
            "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S"
        )
        console_handler.setFormatter(console_format)
        root_logger.addHandler(console_handler)
    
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
    except Exception as e:
        logging.warning(f"⚠️ Could not create log file: {e}")
    
    # Install privacy filter on all handlers
    install_privacy_filter()


# Configure logging early
from gmail.settings import get_settings
_configure_logging()
logger = logging.getLogger(__name__)


def signal_handler(sig, frame):
    """Handle Ctrl+C gracefully."""
    global _shutting_down
    
    if _shutting_down:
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


def create_llm_client(settings):
    """Create LLM client based on configuration."""
    backend = os.getenv("LLM_BACKEND", "ollama").lower()
    
    if backend in ("local", "llama", "llamacpp"):
        try:
            from llm.local_llama_client import LocalLLamaClient
            client = LocalLLamaClient(settings)
            if client.is_available():
                logger.info("✅ Local LLM initialized")
                return client
            else:
                logger.warning("⚠️ Local LLM not available, falling back to Ollama")
        except ImportError as e:
            logger.warning(f"⚠️ llama-cpp-python not installed: {e}")
            logger.warning("   Falling back to Ollama. Install with: pip install llama-cpp-python")
        except Exception as e:
            logger.warning(f"⚠️ Local LLM initialization failed: {e}")
            logger.warning("   Falling back to Ollama")
    
    from utils.llm_utils import LLMClient
    client = LLMClient(settings)
    logger.info("✅ Ollama LLM initialized")
    return client


def run_cli_loop(master_agent, gmail_manager):
    """Interactive CLI mode."""
    print("\n" + "=" * 50)
    print("🚀 AI AGENT COMMAND LINE INTERFACE")
    print("=" * 50)
    
    if hasattr(master_agent, 'list_commands'):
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
                if hasattr(master_agent, 'list_commands'):
                    master_agent.list_commands()
                continue
            
            result = master_agent.execute(command)
            if result.get("success"):
                print(f"\n✅ Result: {result.get('result', 'Command executed')}")
            else:
                print(f"\n❌ Error: {result.get('error', 'Unknown error')}")
                
        except KeyboardInterrupt:
            print("\n\nUse 'exit' to close the agent.")
        except Exception as exc:
            logger.error(f"Error processing command: {exc}")
            print(f"❌ An error occurred: {exc}")


def run_interactive():
    """Run the agent in interactive mode (with console output)."""
    global _manager
    
    settings = get_settings()
    
    # Mask email for display
    masked_email = mask_email(settings.gmail_email)
    
    print("=" * 60)
    print("🚀 GMAIL AGENT")
    print("=" * 60)
    
    logger.info(f"📁 App name: {settings.app_name}")
    logger.info(f"📁 Base directory: {settings.base_dir}")
    logger.info(f"📝 Log file: {settings.log_file}")
    logger.info(f"📧 Email: {masked_email}")
    
    logger.info("🧠 Initializing MasterOrchestrator…")
    try:
        from master_orchestrator import MasterOrchestrator
        master = MasterOrchestrator(settings)
        logger.info("✅ MasterOrchestrator initialized")
    except Exception as e:
        logger.error(f"❌ Failed to initialize MasterOrchestrator: {e}")
        print(f"\n❌ ERROR: MasterOrchestrator initialization failed: {e}")
        return
    
    # Get gmail_manager from master
    gmail_manager = getattr(master, 'gmail_manager', None)
    
    if not gmail_manager:
        logger.error("❌ Gmail manager not available")
        print("\n❌ ERROR: Gmail manager not available")
        print("   Check your Gmail account credentials in .env")
        return
    
    # Set up signal handlers
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    # POLL ONCE AT STARTUP
    print("\n" + "=" * 60)
    print("📬 CHECKING FOR UNREAD EMAILS")
    print("=" * 60)
    
    try:
        result = gmail_manager.process_all(50)
        print(f"✅ Initial processing complete: {result}")
    except Exception as e:
        logger.error(f"❌ Failed to process emails: {e}")
        print(f"❌ Error: {e}")
    
    print("")
    
    # START IDLE LISTENER
    print("=" * 60)
    print("📡 STARTING IDLE LISTENER")
    print("=" * 60)
    print("   Waiting for new email notifications...")
    print("   Press Ctrl+C to stop")
    print("")
    
    try:
        gmail_manager.start_idle()
    except KeyboardInterrupt:
        pass
    except Exception as e:
        logger.error(f"❌ Unexpected error in IDLE listener: {e}")
        print(f"\n❌ ERROR: {e}")
        gmail_manager.stop_idle()


def main():
    """Main entry point."""
    run_interactive()


if __name__ == "__main__":
    main()
