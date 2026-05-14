# ai_agent/config/settings.py

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

@dataclass
class Settings:
    """Configuration settings for the AI Agent"""
    
    # LLM Settings
    llm_host: str = os.getenv('LLM_HOST', '172.16.0.36')
    llm_port: int = int(os.getenv('LLM_PORT', '11434'))
    llm_model: str = os.getenv('LLM_MODEL', 'qwen2.5:1.5b')
    
    # Timeout Settings
    llm_timeout: int = int(os.getenv('LLM_TIMEOUT', '60'))
    llm_max_retries: int = int(os.getenv('LLM_MAX_RETRIES', '3'))
    llm_retry_delay: int = int(os.getenv('LLM_RETRY_DELAY', '2'))
    
    # Gmail Settings
    gmail_credentials: str = os.getenv('GMAIL_CREDENTIALS_FILE', 'credentials.json')
    gmail_token: str = os.getenv('GMAIL_TOKEN_FILE', 'token.json')
    
    # Telegram Settings
    telegram_token: str = os.getenv('TELEGRAM_BOT_TOKEN', '')
    telegram_chat_id: str = os.getenv('TELEGRAM_CHAT_ID', '')
    
    # Project paths - Clean organized structure
    base_dir: Path = Path(__file__).parent.parent
    
    # Input directories
    @property
    def input_notes_dir(self) -> str:
        """Directory for input notes"""
        path = self.base_dir / 'input' / 'notes'
        path.mkdir(parents=True, exist_ok=True)
        return str(path)
    
    @property
    def input_receipts_dir(self) -> str:
        """Directory for input receipts"""
        path = self.base_dir / 'input' / 'receipts'
        path.mkdir(parents=True, exist_ok=True)
        return str(path)
    
    # Output directories
    @property
    def output_notes_dir(self) -> str:
        """Directory for notes output (summaries, organized notes)"""
        path = self.base_dir / 'output' / 'notes'
        path.mkdir(parents=True, exist_ok=True)
        return str(path)
    
    @property
    def output_expenses_dir(self) -> str:
        """Directory for expense reports and CSV"""
        path = self.base_dir / 'output' / 'expenses'
        path.mkdir(parents=True, exist_ok=True)
        return str(path)
    
    @property
    def expenses_csv(self) -> str:
        """Path to expenses CSV file"""
        return str(self.base_dir / 'output' / 'expenses' / 'expenses.csv')
    
    # Legacy paths (for backward compatibility, will be deprecated)
    @property
    def notes_input_dir(self) -> str:
        """Legacy: Use input_notes_dir instead"""
        return self.input_notes_dir
    
    @property
    def notes_output_dir(self) -> str:
        """Legacy: Use output_notes_dir instead"""
        return self.output_notes_dir
    
    @property
    def receipts_dir(self) -> str:
        """Legacy: Use input_receipts_dir instead"""
        return self.input_receipts_dir
    
    @property
    def llm_url(self) -> str:
        """LLM API URL"""
        return f"http://{self.llm_host}:{self.llm_port}/api/generate"
    
    def get_timeout_for_task(self, task_type: str) -> int:
        """Get timeout for specific task type"""
        timeouts = {
            'email': int(os.getenv('LLM_TIMEOUT_EMAIL', '30')),
            'receipt': int(os.getenv('LLM_TIMEOUT_RECEIPT', '45')),
            'notes': int(os.getenv('LLM_TIMEOUT_NOTES', '90')),
            'summary': int(os.getenv('LLM_TIMEOUT_SUMMARY', '120')),
        }
        return timeouts.get(task_type, self.llm_timeout)
    
    def __post_init__(self):
        """Log configuration on initialization"""
        import logging
        logger = logging.getLogger(__name__)
        logger.debug(f"Settings initialized with LLM: {self.llm_url}")
        logger.debug(f"Input notes: {self.input_notes_dir}")
        logger.debug(f"Input receipts: {self.input_receipts_dir}")
        logger.debug(f"Output notes: {self.output_notes_dir}")
        logger.debug(f"Output expenses: {self.output_expenses_dir}")
        logger.debug(f"Expenses CSV: {self.expenses_csv}")
        logger.debug(f"Telegram enabled: {bool(self.telegram_token)}")