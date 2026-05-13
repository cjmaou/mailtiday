import logging
import sys
import os
from config.settings import Settings
from agents.master_agent import MasterAgent
from agents.telegram_agent import TelegramAgent

# Setup logging to both file and console
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler("logs/main.log"),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger(__name__)

def run_cli_loop(master_agent):
    """
    Handles interactive command input via terminal when Telegram is disabled.
    """
    print("\n" + "="*40)
    print("🚀 AI AGENT COMMAND LINE INTERFACE")
    print("="*40)
    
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
                print(f"\nSystem Status: {status}")
                continue

            # Process the command
            print(f"🔄 Processing: {command}...")
            result = master_agent.execute(command)
            
            print(f"\n✅ Result: {result}")

        except KeyboardInterrupt:
            print("\nUse 'exit' to close the agent.")
        except Exception as e:
            logger.error(f"Error processing command: {e}")
            print(f"❌ An error occurred: {e}")

def main():
    try:
        # 1. Initialize settings from .env and config/settings.py
        settings = Settings()
        logger.info("AI Agent starting...")
        
        # 2. Initialize Master Agent (Passing settings for internal use)
        master_agent = MasterAgent(settings) 
        logger.info("Master Agent initialized")
        
        # 3. Check initialization status
        status = master_agent.get_status()
        logger.info(f"Agent initialization status: {status}")
        
        # 4. Determine execution mode
        # We check for a valid token that isn't the placeholder
        has_telegram = (hasattr(settings, 'telegram_token') and 
                        settings.telegram_token and 
                        settings.telegram_token != 'your_telegram_bot_token_here')

        if has_telegram:
            try:
                telegram_agent = TelegramAgent(settings, master_agent)
                logger.info("Telegram agent initialized")
                
                print("\n✅ Telegram Mode: Bot is live. Send commands via your Telegram app.")
                telegram_agent.start() # This call is blocking
            except Exception as e:
                logger.error(f"Failed to start Telegram bot: {e}")
                print(f"⚠️ Telegram failed to connect. Falling back to CLI mode.")
                run_cli_loop(master_agent)
        else:
            logger.warning("Telegram token not configured. Falling back to CLI mode.")
            run_cli_loop(master_agent)

    except Exception as e:
        logger.critical(f"Fatal error during startup: {e}", exc_info=True)
        sys.exit(1)
    finally:
        logger.info("AI Agent shutdown complete")

if __name__ == "__main__":
    main()