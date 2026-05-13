# ai_agent/config/settings.py
import os
from dataclasses import dataclass
from typing import Optional
from dotenv import load_dotenv

load_dotenv()

# Add these lines to fix the ImportError
GMAIL_CONFIG_SET = os.path.exists('credentials.json')
TELEGRAM_CONFIG_SET = bool(os.getenv("TELEGRAM_BOT_TOKEN"))




@dataclass
class Settings:
    """Configuration settings for the AI Agent"""
    
    # LLM Settings
    llm_host: str = os.getenv('LLM_HOST', '172.16.0.29')
    llm_port: int = int(os.getenv('LLM_PORT', '11434'))
    llm_model: str = os.getenv('LLM_MODEL', 'qwen2.5:3b')
    
    # Gmail Settings
    gmail_credentials: str = os.getenv('GMAIL_CREDENTIALS_FILE', 'credentials.json')
    gmail_token: str = os.getenv('GMAIL_TOKEN_FILE', 'token.json')
    
    # Telegram Settings
    telegram_token: str = os.getenv('TELEGRAM_BOT_TOKEN', '')
    telegram_chat_id: str = os.getenv('TELEGRAM_CHAT_ID', '')
    
    # Paths
    notes_input_dir: str = os.getenv('NOTES_INPUT_DIR', './data/notes_review')
    notes_output_dir: str = os.getenv('NOTES_OUTPUT_DIR', './data/output')
    receipts_dir: str = os.getenv('RECEIPTS_DIR', './data/receipts')
    expenses_csv: str = os.getenv('EXPENSES_CSV', './data/expenses/expenses.csv')
    
    @property
    def llm_url(self) -> str:
        return f"http://{self.llm_host}:{self.llm_port}/api/generate"