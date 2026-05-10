import os
from pathlib import Path
from dotenv import load_dotenv
from dataclasses import dataclass

load_dotenv()

@dataclass
class Config:
    # LLM
    llm_url: str = os.getenv("LLM_URL", "http://localhost:11434")
    llm_model: str = os.getenv("LLM_MODEL", "llama2")
    
    # Folders
    notes_input: Path = Path(os.getenv("NOTES_INPUT_FOLDER", "./notes_review"))
    notes_output: Path = Path(os.getenv("NOTES_OUTPUT_FOLDER", "./output"))
    receipts_folder: Path = Path(os.getenv("RECEIPTS_FOLDER", "./receipts"))
    expenses_csv: Path = Path(os.getenv("EXPENSES_CSV", "./data/expenses.csv"))
    
    # Email
    email_check_interval: int = int(os.getenv("EMAIL_CHECK_INTERVAL", "300"))
    mark_non_important: bool = os.getenv("MARK_NON_IMPORTANT_AS_READ", "true").lower() == "true"
    
    # Gmail credentials
    gmail_creds_file: Path = Path(os.getenv("GMAIL_CREDENTIALS_FILE", "data/credentials/gmail_credentials.json"))
    gmail_token_file: Path = Path(os.getenv("GMAIL_TOKEN_FILE", "data/credentials/gmail_token.json"))
    
    # Logging
    log_level: str = os.getenv("LOG_LEVEL", "INFO")
    log_file: Path = Path(os.getenv("LOG_FILE", "./logs/ai_agent.log"))
    
    def __post_init__(self):
        # Create necessary directories
        for folder in [self.notes_input, self.notes_output, self.receipts_folder, 
                       self.expenses_csv.parent, self.gmail_creds_file.parent, self.log_file.parent]:
            folder.mkdir(parents=True, exist_ok=True)

config = Config()

