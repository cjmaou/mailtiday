from __future__ import annotations
# ai_agent/gmail/prompt_learner.py
"""
Self-learning prompt builder.
Learns from classified emails and builds bank-specific prompts.
"""

import os
import json
import re
import logging
from pathlib import Path
from datetime import datetime
from typing import Dict, Optional, List, Any
from collections import defaultdict
from cryptography.fernet import Fernet
from pathlib import Path

logger = logging.getLogger(__name__)


def get_template_dir() -> Path:
    """Get the template directory (~/.gmail_agent/templates/)."""
    home = Path.home()
    template_dir = home / ".gmail_agent" / "templates"
    template_dir.mkdir(parents=True, exist_ok=True)
    return template_dir


def get_backup_dir() -> Path:
    """Get the backup directory (~/.gmail_agent/backups/)."""
    home = Path.home()
    backup_dir = home / ".gmail_agent" / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    return backup_dir


class PromptLearner:
    """
    Self-learning prompt builder.
    Learns from classified emails and builds bank-specific prompts.
    """
    
    def __init__(self, encryption_key: Optional[bytes] = None):
        self.template_dir = get_template_dir()
        self.backup_dir = get_backup_dir()
        
        # Encryption
        if encryption_key is None:
            from cryptography.fernet import Fernet
            encryption_key = Fernet.generate_key()
        self.cipher = Fernet(encryption_key)
        
        # Learning data
        self.learning_data: Dict[str, Dict] = {}
        self._load_learning_data()
        
        # Stats
        self._stats = {
            "total_learned": 0,
            "last_learning": None,
            "templates_created": 0,
        }
    
    def _load_learning_data(self):
        """Load learning data from cache."""
        
        _cache_dir = Path.home() / ".gmail_agent" / "cache"
        _cache_dir.mkdir(parents=True, exist_ok=True)
        learning_file = _cache_dir / os.getenv("GMAIL_LEARN_JSON", "learning_data.json")
        if learning_file.exists():
            try:
                with open(learning_file, 'r') as f:
                    self.learning_data = json.load(f)
                logger.info(f"📚 Loaded learning data for {len(self.learning_data)} senders")
            except Exception as e:
                logger.warning(f"Failed to load learning data: {e}")
                self.learning_data = {}
    
    def _save_learning_data(self):
        """Save learning data to cache."""
        learning_file = self.template_dir / os.getenv("GMAIL_LEARN_JSON", "learning_data.json")
        try:
            with open(learning_file, 'w') as f:
                json.dump(self.learning_data, f, indent=2)
        except Exception as e:
            logger.warning(f"Failed to save learning data: {e}")
    
    def _create_backup(self, file_path: Path) -> Path:
        """Create a backup of a file."""
        backup_path = self.backup_dir / f"{file_path.name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.backup"
        if file_path.exists():
            import shutil
            shutil.copy2(file_path, backup_path)
            logger.debug(f"📦 Backup created: {backup_path}")
        return backup_path
    
    def _restore_from_backup(self, file_path: Path) -> bool:
        """Restore a file from the latest backup."""
        backups = sorted(self.backup_dir.glob(f"{file_path.name}_*.backup"), reverse=True)
        if backups:
            import shutil
            shutil.copy2(backups[0], file_path)
            logger.info(f"🔄 Restored {file_path.name} from backup: {backups[0]}")
            return True
        return False
    
    def learn_from_email(self, sender: str, category: str, action: str, 
                         amount: float, vendor: str, date: str,
                         subject: str, body: str) -> None:
        """
        Learn from a classified email.
        Builds bank-specific patterns and prompts.
        """
        domain = self._extract_domain(sender)
        action_key = str(action).strip().upper()
        category_key = str(category).strip().upper()

        # 🛡️ DEFENSIVE CACHE GUARDRAIL: Do not generate patterns or .enc templates for Generate actions
        if action_key == "GENERATE" or category_key == "FINANCE_TRANSACTION":
            logger.info(f"🔮 Bypassing pattern/template compilation for {domain} (Forcing pure LLM pipeline for GENERATE actions).")
            return

        # Initialize domain data
        if domain not in self.learning_data:
            self.learning_data[domain] = {
                "first_seen": datetime.now().isoformat(),
                "total_emails": 0,
                "categories": {},
                "actions": {},
                "patterns": {
                    "amount": [],
                    "vendor": [],
                    "date": [],
                    "card_last4": [],
                },
                "sample_subjects": [],
                "sample_bodies": [],
                "last_updated": datetime.now().isoformat(),
            }
        
        data = self.learning_data[domain]
        data["total_emails"] += 1
        
        # Ensure dictionaries are clean and ready (resilient against JSON flat-load conversion)
        if "categories" not in data or data["categories"] is None:
            data["categories"] = {}
        if "actions" not in data or data["actions"] is None:
            data["actions"] = {}

        if category_key not in data["categories"]:
            data["categories"][category_key] = 0
        data["categories"][category_key] += 1
        
        if action_key not in data["actions"]:
            data["actions"][action_key] = 0
        data["actions"][action_key] += 1
        
        data["last_updated"] = datetime.now().isoformat()
        
        # Store samples (limit to last 10)
        if "sample_subjects" not in data or data["sample_subjects"] is None:
            data["sample_subjects"] = []
        if "sample_bodies" not in data or data["sample_bodies"] is None:
            data["sample_bodies"] = []

        if len(data["sample_subjects"]) < 10:
            data["sample_subjects"].append(subject)
        if len(data["sample_bodies"]) < 10:
            data["sample_bodies"].append(body[:500])
        
        if "patterns" not in data or not isinstance(data["patterns"], dict):
            data["patterns"] = {"amount": [], "vendor": [], "date": [], "card_last4": []}
        for k in ["amount", "vendor", "date", "card_last4"]:
            if k not in data["patterns"]:
                data["patterns"][k] = []

        # Extract patterns from amount/vendor/date
        if amount > 0:
            pattern = self._extract_amount_pattern(body, amount)
            if pattern and pattern not in data["patterns"]["amount"]:
                data["patterns"]["amount"].append(pattern)
        
        if vendor:
            pattern = self._extract_vendor_pattern(body, vendor)
            if pattern and pattern not in data["patterns"]["vendor"]:
                data["patterns"]["vendor"].append(pattern)
        
        if date:
            pattern = self._extract_date_pattern(body, date)
            if pattern and pattern not in data["patterns"]["date"]:
                data["patterns"]["date"].append(pattern)
        
        # Save learning data
        self._save_learning_data()
        
        # Check if we should build a template
        if data["total_emails"] >= 3 and len(data["patterns"]["amount"]) > 0:
            self._build_template(domain)
        
        logger.info(f"📚 Learned from {domain}: {category_key}/{action_key} (total: {data['total_emails']})")
    
    def _extract_domain(self, sender: str) -> str:
        """Extract domain from sender email."""
        match = re.search(r"@([\w.-]+)", sender.lower())
        if not match:
            return sender.lower().replace('@', '_').replace('.', '_')[:20]
        return match.group(1)
    
    def _extract_amount_pattern(self, body: str, amount: float) -> Optional[str]:
        """Extract regex pattern for amount."""
        amount_str = f"{amount:.2f}"
        if amount_str not in body:
            return None
        
        # Find context around amount
        idx = body.find(amount_str)
        start = max(0, idx - 40)
        end = min(len(body), idx + 40)
        context = body[start:end]
        
        # Look for patterns
        patterns = [
            (r'Purchase Amount:\s*\$?(\d+\.\d{2})', 'Purchase Amount:'),
            (r'charged\s*\$?(\d+\.\d{2})', 'charged'),
            (r'Total:\s*\$?(\d+\.\d{2})', 'Total:'),
            (r'purchase of\s*\$?(\d+\.\d{2})', 'purchase of'),
            (r'amount:\s*\$?(\d+\.\d{2})', 'amount:'),
            (r'\$\s*(\d+\.\d{2})', '$'),
        ]
        
        for pattern, keyword in patterns:
            if keyword.lower() in context.lower():
                return pattern
        
        return r'\$\s*(\d+\.\d{2})'
    
    def _extract_vendor_pattern(self, body: str, vendor: str) -> Optional[str]:
        """Extract regex pattern for vendor."""
        if vendor not in body:
            return None
        
        idx = body.find(vendor)
        start = max(0, idx - 50)
        end = min(len(body), idx + len(vendor) + 30)
        context = body[start:end]
        
        patterns = [
            (r'Transaction Description:\s*(.+?)(?:\n|$)', 'Transaction Description:'),
            (r'Merchant:\s*(.+?)(?:\n|$)', 'Merchant:'),
            (r'vendor:\s*(.+?)(?:\n|$)', 'vendor:'),
            (r'towards\s+(.+?)(?:\.|\n|$)', 'towards'),
            (r'at\s+([A-Z][A-Za-z0-9\-\& ]+?)(?:\s+on\s|\.|$)', 'at'),
        ]
        
        for pattern, keyword in patterns:
            if keyword.lower() in context.lower():
                return pattern
        
        return None
    
    def _extract_date_pattern(self, body: str, date: str) -> Optional[str]:
        """Extract regex pattern for date."""
        if date not in body:
            return None
        
        patterns = [
            r'Transaction Date:\s*(.+?)(?:\n|$)',
            r'Date:\s*(\d{4}-\d{2}-\d{2})',
            r'(\d{4}-\d{2}-\d{2})',
        ]
        
        for pattern in patterns:
            if re.search(pattern, body, re.IGNORECASE):
                return pattern
        
        return None
    
    def _build_template(self, domain: str) -> bool:
        """Build a template for a domain."""
        data = self.learning_data.get(domain)
        if not data:
            return False
        
        # Determine primary category
        primary_category = max(data["categories"].items(), key=lambda x: x[1])[0] if data["categories"] else "FINANCE_TRANSACTION"
        primary_action = max(data["actions"].items(), key=lambda x: x[1])[0] if data["actions"] else "GENERATE"
        
        # Build template
        template = {
            "name": domain.upper(),
            "targets": ["amount", "vendor", "date", "card_last4"],
            "guardrail": f"Primary category: {primary_category}, Action: {primary_action}",
            "classification_rules": [
                f"Emails from {domain} are typically {primary_category}",
                f"Default action should be {primary_action}",
            ],
            "default_action": primary_action,
            "override_rules": [],
            "learned_patterns": data["patterns"],
            "sample_subjects": data["sample_subjects"][:5],
            "total_learned": data["total_emails"],
            "last_updated": datetime.now().isoformat(),
        }
        
        # Add override rules based on categories
        for cat, count in data["categories"].items():
            if count > 1 and cat != primary_category:
                template["override_rules"].append(f"If {cat} detected → use {cat} instead of {primary_category}")
        
        # Save template
        template_id = f"{domain.replace('.', '_')}_{datetime.now().strftime('%Y%m%d')}"
        template_file = self.template_dir / f"{template_id}.enc"
        
        # Create backup of existing template
        if template_file.exists():
            self._create_backup(template_file)
        
        # Encrypt and save
        encrypted = self.cipher.encrypt(json.dumps(template).encode())
        template_file.write_bytes(encrypted)
        
        self._stats["templates_created"] += 1
        self._stats["last_learning"] = datetime.now().isoformat()
        
        logger.info(f"✅ Template created for {domain}: {template_file.name}")
        return True
    
    def get_template(self, domain: str) -> Optional[Dict]:
        """Get template for a domain."""
        # Try to find by domain
        for template_file in self.template_dir.glob("*.enc"):
            if template_file.name.startswith(domain.replace('.', '_')):
                try:
                    encrypted = template_file.read_bytes()
                    decrypted = self.cipher.decrypt(encrypted)
                    return json.loads(decrypted.decode())
                except Exception as e:
                    logger.warning(f"Failed to decrypt template {template_file}: {e}")
                    # Try to restore from backup
                    if self._restore_from_backup(template_file):
                        continue
        return None
    
    def get_or_create_template(self, domain: str, sender: str, body: str = "") -> Dict:
        """Get or create a template for a domain."""
        template = self.get_template(domain)
        if template:
            return template
        
        # Create default template
        default_template = {
            "name": domain.upper(),
            "targets": ["amount", "vendor", "date", "card_last4"],
            "guardrail": "Default classification",
            "classification_rules": [
                f"Classify emails from {domain} appropriately",
            ],
            "default_action": "READ",
            "override_rules": [],
            "learned_patterns": {},
            "sample_subjects": [],
            "total_learned": 0,
            "last_updated": datetime.now().isoformat(),
        }
        
        # Save default template
        template_id = f"{domain.replace('.', '_')}_{datetime.now().strftime('%Y%m%d')}"
        template_file = self.template_dir / f"{template_id}.enc"
        encrypted = self.cipher.encrypt(json.dumps(default_template).encode())
        template_file.write_bytes(encrypted)
        
        logger.info(f"📝 Created default template for {domain}")
        return default_template
    
    def get_stats(self) -> Dict:
        """Get learning statistics."""
        return {
            "total_domains": len(self.learning_data),
            "total_emails_learned": sum(d.get("total_emails", 0) for d in self.learning_data.values()) if self.learning_data else 0,
            "templates_created": self._stats["templates_created"],
            "last_learning": self._stats["last_learning"],
            "template_dir": str(self.template_dir),
            "backup_dir": str(self.backup_dir),
        }
    
    def clear_learning_data(self):
        """Clear all learning data and templates."""
        self.learning_data = {}
        self._save_learning_data()
        
        # Clear templates
        for f in self.template_dir.glob("*.enc"):
            self._create_backup(f)
            f.unlink()
        
        logger.info("🗑️ Cleared all learning data and templates")


# ─── Singleton ──────────────────────────────────────────────────────────────

_prompt_learner = None


def get_prompt_learner(encryption_key: Optional[bytes] = None) -> PromptLearner:
    """Get the global prompt learner instance."""
    global _prompt_learner
    if _prompt_learner is None:
        _prompt_learner = PromptLearner(encryption_key)
    return _prompt_learner