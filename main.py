# main.py - Updated with service support, CLI commands, and local LLM backend

import logging
import os
import sys
import signal
import argparse
from pathlib import Path

from dotenv import load_dotenv

# ─── Load .env ──────────────────────────────────────────────────────────────
load_dotenv()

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

    # ─── Get log file from settings (FULL PATH) ──────────────────────────────
    log_file = settings.log_file
    
    # Create logs directory if it doesn't exist
    log_file.parent.mkdir(parents=True, exist_ok=True)
    
    # ─── Configure root logger ──────────────────────────────────────────────
    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    root_logger.handlers.clear()
    
    # ─── Console Handler (only in non-service mode or debug) ──────────────
    if not service_mode or os.getenv("SERVICE_DEBUG", "false").lower() == "true":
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


# Configure logging early
from gmail.settings import get_settings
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


def create_llm_client(settings):
    """Create LLM client based on configuration."""
    backend = os.getenv("LLM_BACKEND", "ollama").lower()
    
    if backend in ("local", "llama", "llamacpp"):
        try:
            from llm.local_llama_client import LocalLLamaClient
            client = LocalLLamaClient(settings)
            if client.is_available():
                logger.info(f"✅ Local LLM initialized (model: {client.model_path})")
                return client
            else:
                logger.warning("⚠️ Local LLM not available, falling back to Ollama")
        except ImportError as e:
            logger.warning(f"⚠️ llama-cpp-python not installed: {e}")
            logger.warning("   Falling back to Ollama. Install with: pip install llama-cpp-python")
        except Exception as e:
            logger.warning(f"⚠️ Local LLM initialization failed: {e}")
            logger.warning("   Falling back to Ollama")
    
    # Default: use Ollama HTTP client
    from utils.llm_utils import LLMClient
    client = LLMClient(settings)
    logger.info(f"✅ Ollama LLM initialized (model: {settings.llm_model})")
    return client


def run_service():
    """Run the agent in service mode (no console output, runs forever)."""
    global _manager
    
    settings = get_settings()
    
    # Reconfigure logging for service mode
    _configure_logging(settings, service_mode=True)
    
    logger.info("=" * 60)
    logger.info("🚀 GMAIL AGENT SERVICE")
    logger.info("=" * 60)
    logger.info(f"📁 App name: {settings.app_name}")
    logger.info(f"📁 Base directory: {settings.base_dir}")
    logger.info(f"📝 Log file: {settings.log_file}")
    
    # ─── Initialize LLM Client ─────────────────────────────────────────────
    logger.info("🤖 Initializing LLM client...")
    try:
        llm_client = create_llm_client(settings)
        logger.info("✅ LLM client initialized")
    except Exception as e:
        logger.error(f"❌ Failed to initialize LLM client: {e}")
        return 1
    
    # ─── Initialize IMAP Client ────────────────────────────────────────────
    logger.info("📡 Initializing IMAP client...")
    from gmail.imap_client import get_imap_client
    imap_client = get_imap_client()
    
    if not imap_client:
        logger.error("❌ Failed to get IMAP client instance")
        return 1
    
    # ─── Ensure Connection ─────────────────────────────────────────────────
    if not ensure_imap_connection(imap_client):
        logger.error("❌ IMAP client not connected")
        return 1
    
    # ─── Initialize Gmail Manager ──────────────────────────────────────────
    logger.info("📇 Initializing GmailAccountManager...")
    try:
        from gmail.account_manager import GmailAccountManager
        manager = GmailAccountManager(settings, llm_client)
        _manager = manager
        logger.info("✅ GmailAccountManager initialized")
    except Exception as e:
        logger.error(f"❌ Failed to initialize GmailAccountManager: {e}")
        return 1
    
    # ─── Set up signal handlers ─────────────────────────────────────────────
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    # ─── POLL ONCE AT STARTUP ──────────────────────────────────────────────
    logger.info("📬 Checking for unread emails at startup...")
    try:
        result = manager.process_all(50)
        logger.info(f"✅ Initial processing complete: {result}")
    except Exception as e:
        logger.error(f"❌ Failed to process emails: {e}")
    
    # ─── START IDLE LISTENER ──────────────────────────────────────────────
    logger.info("📡 Starting IDLE listener...")
    try:
        manager.start_idle()
    except KeyboardInterrupt:
        # Signal handler already handles this
        pass
    except Exception as e:
        logger.error(f"❌ Unexpected error in IDLE listener: {e}")
        manager.stop_idle()
        return 1
    
    return 0


def run_interactive():
    """Run the agent in interactive mode (with console output)."""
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
        llm_client = create_llm_client(settings)
        logger.info("✅ LLM client initialized")
    except Exception as e:
        logger.error(f"❌ Failed to initialize LLM client: {e}")
        print(f"\n❌ ERROR: LLM client initialization failed: {e}")
        return
    
    # ─── Initialize IMAP Client ────────────────────────────────────────────
    logger.info("📡 Initializing IMAP client...")
    from gmail.imap_client import get_imap_client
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
        from gmail.account_manager import GmailAccountManager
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


def handle_service_command(args):
    """Handle service management commands."""
    from service import install_service, uninstall_service, start_service, stop_service, service_status
    
    if args.service_action == "install":
        print(f"📦 Installing service for {sys.platform}...")
        if install_service():
            print("✅ Service installed successfully")
        else:
            print("❌ Service installation failed")
            sys.exit(1)
    
    elif args.service_action == "uninstall":
        print(f"🗑️ Uninstalling service for {sys.platform}...")
        if uninstall_service():
            print("✅ Service uninstalled successfully")
        else:
            print("❌ Service uninstallation failed")
            sys.exit(1)
    
    elif args.service_action == "start":
        print("▶️ Starting service...")
        if start_service():
            print("✅ Service started successfully")
        else:
            print("❌ Service start failed")
            sys.exit(1)
    
    elif args.service_action == "stop":
        print("⏹️ Stopping service...")
        if stop_service():
            print("✅ Service stopped successfully")
        else:
            print("❌ Service stop failed")
            sys.exit(1)
    
    elif args.service_action == "status":
        status = service_status()
        if status:
            print(f"📊 Service: {status.get('name', 'Unknown')}")
            print(f"   Status: {status.get('status', 'Unknown')}")
        else:
            print("❌ Failed to get service status")
            sys.exit(1)
    
    else:
        print(f"❌ Unknown service action: {args.service_action}")
        sys.exit(1)


def handle_llm_command(args):
    """Handle LLM management commands."""
    from gmail.settings import get_settings
    
    if args.llm_action == "test":
        settings = get_settings()
        print("🤖 Testing LLM connection...")
        
        backend = os.getenv("LLM_BACKEND", "ollama").lower()
        print(f"   Backend: {backend}")
        
        if backend in ("local", "llama", "llamacpp"):
            try:
                from llm.local_llama_client import LocalLLamaClient
                client = LocalLLamaClient(settings)
                if client.is_available():
                    print("✅ Local LLM is available")
                    stats = client.get_stats()
                    print(f"   Model: {stats.get('model_path', 'Unknown')}")
                    print(f"   Context length: {stats.get('context_length', 'Unknown')}")
                    print(f"   Threads: {stats.get('threads', 'Unknown')}")
                else:
                    print("❌ Local LLM is not available")
                    print("   Check LLAMA_MODEL_PATH in .env")
            except ImportError:
                print("❌ llama-cpp-python not installed")
                print("   Install with: pip install llama-cpp-python")
        else:
            from utils.llm_utils import LLMClient
            client = LLMClient(settings)
            if client.is_available():
                print(f"✅ Ollama is available at {client.base_url}")
                print(f"   Model: {client.model}")
            else:
                print(f"❌ Ollama is not available at {client.base_url}")
    
    elif args.llm_action == "info":
        settings = get_settings()
        print("🤖 LLM Configuration:")
        print(f"   Backend: {os.getenv('LLM_BACKEND', 'ollama')}")
        print(f"   Model: {settings.llm_model}")
        
        backend = os.getenv("LLM_BACKEND", "ollama").lower()
        if backend in ("local", "llama", "llamacpp"):
            print(f"   LLAMA_MODEL_PATH: {os.getenv('LLAMA_MODEL_PATH', 'Not set')}")
            print(f"   LLAMA_CONTEXT_LENGTH: {os.getenv('LLAMA_CONTEXT_LENGTH', '4096')}")
            print(f"   LLAMA_THREADS: {os.getenv('LLAMA_THREADS', 'auto')}")
            print(f"   LLAMA_TEMPERATURE: {os.getenv('LLAMA_TEMPERATURE', '0.0')}")
        else:
            print(f"   LLM_HOST: {settings.llm_host}")
            print(f"   LLM_PORT: {settings.llm_port}")
    
    elif args.llm_action == "download":
        settings = get_settings()
        print("📥 Downloading LLM model...")
        print("   Please download a GGUF model manually from:")
        print("   https://huggingface.co/models?search=gguf")
        print("")
        print("   Recommended models:")
        print("   - Llama 3.1 8B: https://huggingface.co/meta-llama/Llama-3.1-8B-GGUF")
        print("   - Mistral 7B: https://huggingface.co/mistralai/Mistral-7B-v0.1-GGUF")
        print("   - Phi-3 Mini: https://huggingface.co/microsoft/Phi-3-mini-4k-instruct-gguf")
        print("")
        print(f"   Place the .gguf file in: {Path(settings.base_dir) / 'llm' / 'model.gguf'}")
        print("   Or set LLAMA_MODEL_PATH in .env to point to your model file")


def handle_ui_command(args):
    """Handle UI command."""
    print("🖥️ Starting UI server...")
    print(f"   http://127.0.0.1:8765")
    print("   Press Ctrl+C to stop")
    print("")
    
    try:
        from ui.ui_server import get_ui_server
        server = get_ui_server()
        # The run() method uses settings.ui_auto_open to control browser opening
        # The --no-browser flag overrides the setting
        if args.no_browser:
            # Temporarily override the setting
            server.auto_open = False
        server.run()
    except ImportError as e:
        print(f"❌ UI module not available: {e}")
        print("   Install dependencies: pip install fastapi uvicorn")
        sys.exit(1)
    except Exception as e:
        print(f"❌ Failed to start UI: {e}")
        sys.exit(1)


def main():
    """Main entry point with CLI argument parsing."""
    parser = argparse.ArgumentParser(
        description="Gmail Agent - AI-powered email processing",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Run interactively (default)
  python main.py
  
  # Run as a service (headless)
  python main.py --service
  
  # Install the service
  python main.py service install
  
  # Uninstall the service
  python main.py service uninstall
  
  # Test LLM connection
  python main.py llm test
  
  # Show LLM configuration
  python main.py llm info
  
  # Launch learning UI
  python main.py ui
"""
    )
    
    # ─── Main modes ──────────────────────────────────────────────────────────
    parser.add_argument(
        "--service",
        action="store_true",
        help="Run in service mode (headless, minimal console output)"
    )
    
    # ─── Subcommands ───────────────────────────────────────────────────────
    subparsers = parser.add_subparsers(dest="command", help="Commands")
    
    # Service subcommand
    service_parser = subparsers.add_parser("service", help="Service management")
    service_parser.add_argument(
        "service_action",
        choices=["install", "uninstall", "start", "stop", "status"],
        help="Service action to perform"
    )
    
    # LLM subcommand
    llm_parser = subparsers.add_parser("llm", help="LLM management")
    llm_parser.add_argument(
        "llm_action",
        choices=["test", "info", "download"],
        help="LLM action to perform"
    )
    
    # UI subcommand
    ui_parser = subparsers.add_parser("ui", help="Launch learning UI")
    ui_parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Don't open browser automatically"
    )
    
    args = parser.parse_args()
    
    # ─── Dispatch subcommands ──────────────────────────────────────────────
    if hasattr(args, "command") and args.command == "service":
        handle_service_command(args)
        return
    
    if hasattr(args, "command") and args.command == "llm":
        handle_llm_command(args)
        return
    
    if hasattr(args, "command") and args.command == "ui":
        handle_ui_command(args)
        return
    
    # ─── Main execution ────────────────────────────────────────────────────
    if args.service:
        sys.exit(run_service())
    else:
        run_interactive()


if __name__ == "__main__":
    main()
