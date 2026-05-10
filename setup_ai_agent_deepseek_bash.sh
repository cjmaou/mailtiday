#!/bin/bash

# AI Agent System Setup Script for Ubuntu
# This script creates the folder structure and organizes files

set -e  # Exit on error

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Print colored output
print_info() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

print_success() {
    echo -e "${GREEN}[SUCCESS]${NC} $1"
}

print_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $1"
}

print_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# Get the directory where this script is located
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$SCRIPT_DIR"

print_info "Setting up AI Agent System in: $PROJECT_ROOT"

# Create main directory structure
print_info "Creating directory structure..."

# Core directories
directories=(
    "src/core"
    "src/modules"
    "src/utils"
    "data/credentials"
    "notes_review"
    "output"
    "receipts"
    "logs"
    "backups"
)

for dir in "${directories[@]}"; do
    mkdir -p "$PROJECT_ROOT/$dir"
    print_info "Created: $dir"
done

# Create __init__.py files for Python packages
print_info "Creating Python package files..."

init_files=(
    "src/__init__.py"
    "src/core/__init__.py"
    "src/modules/__init__.py"
    "src/utils/__init__.py"
)

for init_file in "${init_files[@]}"; do
    touch "$PROJECT_ROOT/$init_file"
    print_info "Created: $init_file"
done

# Function to create a file with content
create_file() {
    local filepath="$1"
    local content="$2"
    
    # Create directory if it doesn't exist
    mkdir -p "$(dirname "$filepath")"
    
    # Write content to file
    echo "$content" > "$filepath"
    print_info "Created: $filepath"
}

# Create configuration files
print_info "Creating configuration files..."

# requirements.txt
create_file "requirements.txt" '# Core dependencies
ollama>=0.1.0
google-auth>=2.23.0
google-auth-oauthlib>=1.0.0
google-auth-httplib2>=0.1.0
google-api-python-client>=2.108.0
watchdog>=3.0.0
pydantic>=2.4.0
python-dotenv>=1.0.0
pytz>=2023.3

# Optional: for better PDF receipt parsing
pdfplumber>=0.10.0
pytesseract>=0.3.10
Pillow>=10.0.0
'

# .env.example
create_file ".env.example" '# Gmail API
GMAIL_CREDENTIALS_FILE=data/credentials/gmail_credentials.json
GMAIL_TOKEN_FILE=data/credentials/gmail_token.json

# Local LLM Configuration
LLM_URL=http://localhost:11434  # Ollama default
LLM_MODEL=llama2  # or mistral, codellama, etc.

# Folders
NOTES_INPUT_FOLDER=./notes_review
NOTES_OUTPUT_FOLDER=./output
RECEIPTS_FOLDER=./receipts
EXPENSES_CSV=./data/expenses.csv

# Email settings
EMAIL_CHECK_INTERVAL=300  # seconds
MARK_NON_IMPORTANT_AS_READ=true

# Logging
LOG_LEVEL=INFO
LOG_FILE=./logs/ai_agent.log
'

# .gitignore
create_file ".gitignore" '# Python
__pycache__/
*.py[cod]
*$py.class
*.so
.Python
env/
venv/
ENV/
build/
develop-eggs/
dist/
downloads/
eggs/
.eggs/
lib/
lib64/
parts/
sdist/
var/
wheels/
*.egg-info/
.installed.cfg
*.egg

# Virtual environments
venv/
.env/
.venv/

# IDE
.vscode/
.idea/
*.swp
*.swo
*~

# Project specific
data/credentials/*.json
!data/credentials/*.example.json
logs/
*.log
backups/
*.csv
!data/expenses.csv.example

# OS
.DS_Store
Thumbs.db
'

# Create core Python files
print_info "Creating core Python modules..."

# src/core/config.py
create_file "src/core/config.py" 'import os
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
'

# src/core/llm_client.py
create_file "src/core/llm_client.py" 'import requests
import json
from typing import Optional, Dict, Any
from .config import config

class LocalLLMClient:
    def __init__(self):
        self.url = config.llm_url
        self.model = config.llm_model
        
    def generate(self, prompt: str, system_prompt: Optional[str] = None) -> str:
        """Generate response from local LLM"""
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        
        try:
            response = requests.post(
                f"{self.url}/api/chat",
                json={
                    "model": self.model,
                    "messages": messages,
                    "stream": False
                },
                timeout=60
            )
            response.raise_for_status()
            return response.json()["message"]["content"]
        except Exception as e:
            print(f"LLM Error: {e}")
            return ""
    
    def extract_json(self, text: str) -> Dict[str, Any]:
        """Extract JSON from LLM response"""
        try:
            # Find JSON in response
            start = text.find("{")
            end = text.rfind("}") + 1
            if start != -1 and end != 0:
                json_str = text[start:end]
                return json.loads(json_str)
        except:
            pass
        return {}
'

# src/core/agent.py
create_file "src/core/agent.py" 'from typing import List, Dict
from src.core.llm_client import LocalLLMClient
from src.modules.base_module import BaseModule
from src.modules.email_processor import EmailProcessor
from src.modules.notes_processor import NotesProcessor
from src.modules.expense_tracker import ExpenseTracker
from src.utils.logger import get_logger

logger = get_logger(__name__)

class AIAgent:
    def __init__(self):
        self.llm = LocalLLMClient()
        self.modules: List[BaseModule] = []
        self._register_modules()
    
    def _register_modules(self):
        """Register all available modules"""
        self.modules = [
            EmailProcessor(self.llm),
            NotesProcessor(self.llm),
            ExpenseTracker(self.llm)
        ]
    
    def run_module(self, module_name: str) -> Dict:
        """Run a specific module"""
        for module in self.modules:
            if module.name().lower() == module_name.lower():
                logger.info(f"Running module: {module.name()}")
                result = module.process()
                logger.info(f"Result: {result}")
                return result
        return {"success": False, "error": f"Module {module_name} not found"}
    
    def run_all(self) -> Dict[str, Dict]:
        """Run all modules"""
        results = {}
        for module in self.modules:
            try:
                results[module.name()] = module.process()
            except Exception as e:
                results[module.name()] = {"success": False, "error": str(e)}
        return results
    
    def list_modules(self) -> List[str]:
        """List available modules"""
        return [module.name() for module in self.modules]
'

# src/modules/base_module.py
create_file "src/modules/base_module.py" 'from abc import ABC, abstractmethod
from src.core.llm_client import LocalLLMClient

class BaseModule(ABC):
    """Base class for all agent modules"""
    
    def __init__(self, llm_client: LocalLLMClient):
        self.llm = llm_client
    
    @abstractmethod
    def process(self) -> dict:
        """Process module task and return results"""
        pass
    
    @abstractmethod
    def name(self) -> str:
        """Return module name"""
        pass
'

# src/modules/email_processor.py
create_file "src/modules/email_processor.py" 'import pickle
import os
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from .base_module import BaseModule
from src.core.config import config

class EmailProcessor(BaseModule):
    SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]
    
    def name(self) -> str:
        return "Email Processor"
    
    def _get_gmail_service(self):
        """Authenticate and get Gmail service"""
        creds = None
        if os.path.exists(config.gmail_token_file):
            with open(config.gmail_token_file, "rb") as token:
                creds = pickle.load(token)
        
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                flow = InstalledAppFlow.from_client_secrets_file(
                    config.gmail_creds_file, self.SCOPES)
                creds = flow.run_local_server(port=0)
            
            with open(config.gmail_token_file, "wb") as token:
                pickle.dump(creds, token)
        
        return build("gmail", "v1", credentials=creds)
    
    def _is_important_email(self, subject: str, snippet: str) -> bool:
        """Use LLM to determine if email is important"""
        prompt = f"""Analyze if this email is important. Return ONLY "important" or "not_important".

Subject: {subject}
Preview: {snippet}

Examples of important: work deadlines, bills, personal messages from known contacts, security alerts
Examples of not important: newsletters, promotions, automated notifications, social media updates

Decision:"""
        
        response = self.llm.generate(prompt).strip().lower()
        return "important" in response and "not_important" not in response
    
    def process(self) -> dict:
        """Process unread emails and mark non-important as read"""
        try:
            service = self._get_gmail_service()
            results = service.users().messages().list(
                userId="me", 
                labelIds=["INBOX"], 
                q="is:unread"
            ).execute()
            
            messages = results.get("messages", [])
            processed = 0
            marked_read = 0
            
            for msg in messages:
                msg_data = service.users().messages().get(
                    userId="me", 
                    id=msg["id"], 
                    format="metadata",
                    metadataHeaders=["Subject"]
                ).execute()
                
                subject = next((h["value"] for h in msg_data.get("payload", {}).get("headers", []) 
                               if h["name"] == "Subject"), "No Subject")
                snippet = msg_data.get("snippet", "")
                
                if config.mark_non_important and not self._is_important_email(subject, snippet):
                    # Mark as read
                    service.users().messages().modify(
                        userId="me", 
                        id=msg["id"], 
                        body={"removeLabelIds": ["UNREAD"]}
                    ).execute()
                    marked_read += 1
                
                processed += 1
            
            return {"success": True, "processed": processed, "marked_read": marked_read}
        
        except Exception as e:
            return {"success": False, "error": str(e)}
'

# src/modules/notes_processor.py
create_file "src/modules/notes_processor.py" 'from pathlib import Path
from datetime import datetime
from .base_module import BaseModule
from src.core.config import config

class NotesProcessor(BaseModule):
    def name(self) -> str:
        return "Notes Processor"
    
    def _read_note(self, filepath: Path) -> str:
        """Read note content"""
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                return f.read()
        except Exception as e:
            print(f"Error reading {filepath}: {e}")
            return ""
    
    def _summarize_note(self, content: str, filename: str) -> str:
        """Use LLM to summarize and reorganize note"""
        prompt = f"""Summarize and reorganize this note into clear, actionable sections.

Filename: {filename}

Content:
{content[:3000]}  # Limit to 3000 chars for performance

Please provide output in this format:
# SUMMARY
[One paragraph summary]

# KEY POINTS
- Point 1
- Point 2

# ACTION ITEMS
- Action 1
- Action 2

# ADDITIONAL NOTES
[Any important details not covered]

Output:"""
        
        return self.llm.generate(prompt)
    
    def process(self) -> dict:
        """Process all notes in input folder"""
        processed_files = []
        errors = []
        
        for filepath in config.notes_input.glob("*.*"):
            if filepath.suffix.lower() in [".txt", ".md", ".json", ".rst"]:
                content = self._read_note(filepath)
                if content:
                    summary = self._summarize_note(content, filepath.name)
                    
                    # Save to output folder
                    output_file = config.notes_output / f"{filepath.stem}_summarized_{datetime.now().strftime("%Y%m%d")}.md"
                    with open(output_file, "w", encoding="utf-8") as f:
                        f.write(f"# Original: {filepath.name}\n")
                        f.write(f"# Processed: {datetime.now()}\n\n")
                        f.write(summary)
                    
                    processed_files.append(str(output_file))
                else:
                    errors.append(f"Empty or unreadable: {filepath.name}")
        
        return {
            "success": len(errors) == 0,
            "processed_count": len(processed_files),
            "files": processed_files,
            "errors": errors
        }
'

# src/modules/expense_tracker.py
create_file "src/modules/expense_tracker.py" 'import csv
from pathlib import Path
from datetime import datetime
from .base_module import BaseModule
from src.core.config import config
import re

class ExpenseTracker(BaseModule):
    def name(self) -> str:
        return "Expense Tracker"
    
    def _extract_from_text(self, text: str) -> dict:
        """Use LLM to extract expense data from text"""
        prompt = f"""Extract expense information from this receipt text. Return ONLY valid JSON.

Text: {text[:2000]}

Extract: vendor, total_amount, tax_amount, date (if present)

Example output: {{"vendor": "Starbucks", "total_amount": 5.45, "tax_amount": 0.45, "date": "2024-01-15"}}

JSON:"""
        
        response = self.llm.generate(prompt)
        return self.llm.extract_json(response)
    
    def _read_receipt_file(self, filepath: Path) -> str:
        """Read receipt file (text, PDF, image)"""
        if filepath.suffix.lower() == ".txt":
            with open(filepath, "r", encoding="utf-8") as f:
                return f.read()
        elif filepath.suffix.lower() == ".pdf":
            try:
                import pdfplumber
                with pdfplumber.open(filepath) as pdf:
                    return " ".join(page.extract_text() for page in pdf.pages)
            except ImportError:
                return ""
        elif filepath.suffix.lower() in [".png", ".jpg", ".jpeg"]:
            try:
                import pytesseract
                from PIL import Image
                image = Image.open(filepath)
                return pytesseract.image_to_string(image)
            except ImportError:
                return ""
        return ""
    
    def _save_to_csv(self, expense_data: dict, filepath: Path):
        """Save expense to CSV"""
        file_exists = filepath.exists()
        
        with open(filepath, "a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            if not file_exists:
                writer.writerow(["Date", "Vendor", "Total", "Tax", "Source File", "Timestamp"])
            
            writer.writerow([
                expense_data.get("date", datetime.now().strftime("%Y-%m-%d")),
                expense_data.get("vendor", "Unknown"),
                expense_data.get("total_amount", 0),
                expense_data.get("tax_amount", 0),
                expense_data.get("source_file", ""),
                datetime.now().isoformat()
            ])
    
    def process(self) -> dict:
        """Process all new receipts in folder"""
        processed = []
        errors = []
        
        for filepath in config.receipts_folder.glob("*"):
            if filepath.is_file():
                text = self._read_receipt_file(filepath)
                if text:
                    extracted = self._extract_from_text(text)
                    if extracted:
                        extracted["source_file"] = filepath.name
                        self._save_to_csv(extracted, config.expenses_csv)
                        processed.append(filepath.name)
                        
                        # Optionally move processed file
                        # filepath.rename(config.receipts_folder / "processed" / filepath.name)
                    else:
                        errors.append(f"Could not extract: {filepath.name}")
                else:
                    errors.append(f"Could not read: {filepath.name}")
        
        return {
            "success": True,
            "processed": processed,
            "errors": errors,
            "csv_path": str(config.expenses_csv)
        }
'

# src/utils/logger.py
create_file "src/utils/logger.py" 'import logging
import sys
from datetime import datetime
from src.core.config import config

def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    logger.setLevel(getattr(logging, config.log_level))
    
    if not logger.handlers:
        # Console handler
        console_handler = logging.StreamHandler(sys.stdout)
        console_formatter = logging.Formatter(
            "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S"
        )
        console_handler.setFormatter(console_formatter)
        logger.addHandler(console_handler)
        
        # File handler
        file_handler = logging.FileHandler(config.log_file)
        file_formatter = logging.Formatter(
            "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
        )
        file_handler.setFormatter(file_formatter)
        logger.addHandler(file_handler)
    
    return logger
'

# main.py
create_file "main.py" '#!/usr/bin/env python3
import sys
import time
from pathlib import Path
from src.core.agent import AIAgent
from src.core.config import config
from src.utils.logger import get_logger

logger = get_logger(__name__)

def interactive_mode():
    """Interactive CLI for the AI agent"""
    agent = AIAgent()
    
    print("\n🤖 AI Agent System Started")
    print(f"📁 Notes folder: {config.notes_input}")
    print(f"📁 Output folder: {config.notes_output}")
    print(f"📁 Receipts folder: {config.receipts_folder}")
    print(f"📧 Email auto-marking: {"ON" if config.mark_non_important else "OFF"}")
    
    while True:
        print("\n" + "="*50)
        print("Available modules:")
        modules = agent.list_modules()
        for i, module in enumerate(modules, 1):
            print(f"  {i}. {module}")
        print("  a. Run ALL modules")
        print("  q. Quit")
        
        choice = input("\nSelect option: ").strip().lower()
        
        if choice == "q":
            print("Goodbye!")
            break
        elif choice == "a":
            print("\nRunning all modules...")
            results = agent.run_all()
            for name, result in results.items():
                print(f"\n✅ {name}: {result}")
        elif choice.isdigit():
            idx = int(choice) - 1
            if 0 <= idx < len(modules):
                print(f"\nRunning {modules[idx]}...")
                result = agent.run_module(modules[idx])
                print(f"Result: {result}")
            else:
                print("Invalid module number")
        else:
            print("Invalid choice")

def watch_mode():
    """Watch folders and process automatically"""
    agent = AIAgent()
    logger.info("Starting watch mode...")
    
    from watchdog.observers import Observer
    from watchdog.events import FileSystemEventHandler
    
    class NotesHandler(FileSystemEventHandler):
        def on_created(self, event):
            if not event.is_directory:
                logger.info(f"New note detected: {event.src_path}")
                agent.run_module("Notes Processor")
    
    class ReceiptsHandler(FileSystemEventHandler):
        def on_created(self, event):
            if not event.is_directory:
                logger.info(f"New receipt detected: {event.src_path}")
                agent.run_module("Expense Tracker")
    
    # Setup watchers
    observer = Observer()
    observer.schedule(NotesHandler(), str(config.notes_input), recursive=False)
    observer.schedule(ReceiptsHandler(), str(config.receipts_folder), recursive=False)
    observer.start()
    
    logger.info(f"Watching {config.notes_input} and {config.receipts_folder}")
    
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        observer.stop()
    observer.join()

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--watch":
        watch_mode()
    else:
        interactive_mode()
'

# Create example files
print_info "Creating example files..."

# Example note
create_file "notes_review/example_note.txt" '# Meeting Notes - Project Alpha

Today we discussed the new AI agent project. Key points:
- Need to implement email filtering
- Should use local LLM for privacy
- Budget: $5000 for infrastructure

Action items:
1. Setup development environment
2. Research LLM options
3. Create database schema

Additional notes: Consider using Ollama for local deployment. The team prefers Python for implementation.
'

# Example receipt
create_file "receipts/example_receipt.txt" "Store: Amazon
Date: 2024-01-15
Items:
- USB Cable: $12.99
- Mouse: $24.99
Subtotal: $37.98
Tax (8%): $3.04
Total: $41.02"

# Create a sample expenses CSV header
create_file "data/expenses.csv" "Date,Vendor,Total,Tax,Source File,Timestamp\n2024-01-15,Amazon,41.02,3.04,example_receipt.txt,2024-01-15T10:30:00\n"

# Create README
create_file "README.md" '# AI Agent System

## Installation

1. Install Python dependencies:
```bash
pip install -r requirements.txt