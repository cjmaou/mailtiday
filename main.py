# ai_agent/main.py - Updated with log rotation

import logging
import sys
import os
from pathlib import Path
from logging.handlers import RotatingFileHandler
from dotenv import load_dotenv
from config.settings import Settings
from agents.master_agent import MasterAgent
from agents.telegram_agent import TelegramAgent

# Suppress verbose httpx and telegram logs
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("telegram").setLevel(logging.WARNING)
logging.getLogger("telegram.ext").setLevel(logging.WARNING)

# Load environment variables from .env file
load_dotenv()

# Setup logging with rotation
log_dir = Path("logs")
log_dir.mkdir(exist_ok=True)

# Create rotating file handler (10 MB per file, keep 5 backup files)
file_handler = RotatingFileHandler(
    log_dir / "main.log",
    maxBytes=10 * 1024 * 1024,  # 10 MB
    backupCount=5,               # Keep 5 backup files
    encoding='utf-8'
)

# Console handler
console_handler = logging.StreamHandler(sys.stdout)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[file_handler, console_handler]
)

logger = logging.getLogger(__name__)

def run_cli_loop(master_agent):
    """
    Handles interactive command input via terminal when Telegram is disabled.
    """
    print("\n" + "="*50)
    print("🚀 AI AGENT COMMAND LINE INTERFACE")
    print("="*50)
    
    # Display available commands once at start
    master_agent.list_commands()
    
    while True:
        try:
            command = input("\nAgent > ").strip()
            
            if not command:
                continue

            if command.lower() in ['quit', 'exit', 'q']:
                print("Shutting down...")
                break
            
            if command.lower() in ['help', '?', 'list']:
                master_agent.list_commands()
                continue
            
            if command.lower() == 'status':
                status = master_agent.get_status()
                print(f"\n📊 System Status:")
                print(f"  Initialized: {status['initialized']}")
                print(f"  Agents: {status['agents']}")
                print(f"  History: {status['history_count']} commands")
                continue

            # Process the command
            print(f"🔄 Processing: {command}...")
            result = master_agent.execute(command)
            
            print(f"\n✅ Result: {result.get('result', 'Command executed')}")
            if result.get('error'):
                print(f"❌ Error: {result['error']}")

        except KeyboardInterrupt:
            print("\n\nUse 'exit' to close the agent.")
        except Exception as e:
            logger.error(f"Error processing command: {e}")
            print(f"❌ An error occurred: {e}")

def cleanup_old_logs():
    """Clean up logs older than 30 days"""
    try:
        from datetime import datetime, timedelta
        log_dir = Path("logs")
        if log_dir.exists():
            cutoff_date = datetime.now() - timedelta(days=30)
            for log_file in log_dir.glob("*.log*"):
                if log_file.stat().st_mtime < cutoff_date.timestamp():
                    log_file.unlink()
                    logger.info(f"Removed old log: {log_file}")
    except Exception as e:
        logger.warning(f"Could not clean old logs: {e}")

def main():
    """Main entry point for the AI Agent"""
    try:
        # Clean up old logs on startup
        cleanup_old_logs()
        
        # 1. Initialize settings from .env and config/settings.py
        settings = Settings()
        logger.info("🚀 AI Agent starting...")
        logger.info(f"LLM URL: {settings.llm_url}")
        logger.info(f"Notes directory: {settings.notes_input_dir}")
        logger.info(f"Receipts directory: {settings.receipts_dir}")
        
        # 2. Initialize Master Agent
        master_agent = MasterAgent(settings) 
        logger.info("✅ Master Agent initialized")

        #2.a # Start the background scheduler
        master_agent.start_scheduler()
        logger.info("✅ Background scheduler started")

        # 3. Check initialization status
        status = master_agent.get_status()
        logger.info(f"Agent initialization status: {status}")
        
        # 4. Determine execution mode
        # Check for valid Telegram token (not placeholder and not empty)
        has_telegram = (hasattr(settings, 'telegram_token') and 
                        settings.telegram_token and 
                        settings.telegram_token != 'your_telegram_bot_token_here')

        if has_telegram:
            try:
                telegram_agent = TelegramAgent(settings, master_agent)
                logger.info("✅ Telegram agent initialized")
                
                print("\n" + "="*50)
                print("🤖 TELEGRAM MODE ACTIVE")
                print("="*50)
                print("✓ Bot is live and waiting for commands")
                print("✓ Open Telegram and send /help to get started")
                print("✓ Press Ctrl+C to stop the bot")
                print("="*50 + "\n")
                
                # Start the bot (this is blocking)
                telegram_agent.start()
                
            except Exception as e:
                logger.error(f"Failed to start Telegram bot: {e}")
                print(f"\n⚠️ Telegram failed to connect: {e}")
                print("Falling back to CLI mode...\n")
                run_cli_loop(master_agent)
        else:
            logger.warning("⚠️ Telegram token not configured. Running in CLI mode.")
            print("\n⚠️ Telegram token not found in .env file")
            print("To enable Telegram, add TELEGRAM_BOT_TOKEN to .env")
            print("Starting CLI mode...\n")
            run_cli_loop(master_agent)

    except KeyboardInterrupt:
        logger.info("\n🛑 Shutting down AI Agent...")
        print("\n\n👋 Goodbye!")
    except Exception as e:
        logger.critical(f"❌ Fatal error during startup: {e}", exc_info=True)
        print(f"\n❌ Fatal error: {e}")
        sys.exit(1)
    finally:
        logger.info("AI Agent shutdown complete")

if __name__ == "__main__":
    main()