from __future__ import annotations
# ai_agent/gmail/prompt_learner.py
"""
Self-learning prompt builder.
Learns from classified emails and builds bank-specific prompts.
"""

import re
import logging
import threading
from contextlib import contextmanager
from datetime import datetime
from typing import Dict, Iterator, Optional
from learning.memory_store import MemoryStore

logger = logging.getLogger(__name__)


class PromptLearner:
    """
    Self-learning prompt builder.
    Learns from classified emails and builds bank-specific prompts.
    """
    
    def __init__(self, *, account_id: str = "profile"):
        self._lock = threading.RLock()
        self._memory = MemoryStore(account_id=account_id)
        self.cache_file = self._memory.path
        self.learning_data = self._memory.read("observations")
        self._templates: Dict[str, Dict] = {}
        
        # Stats
        self._stats = self._memory.read("learner_stats").get("counts", {
            "total_learned": 0,
            "last_learning": None,
            "templates_created": 0,
        })
    
    @contextmanager
    def _edit(self) -> Iterator[None]:
        with self._lock, self._memory.edit("observations", "templates", "learner_stats") as groups:
            self.learning_data = groups["observations"]
            self._templates = groups["templates"]
            self._stats = groups["learner_stats"].get(
                "counts", {"total_learned": 0, "last_learning": None, "templates_created": 0},
            )
            yield
            groups["learner_stats"]["counts"] = self._stats
    
    def learn_from_email(self, sender: str, category: str, action: str, 
                         amount: float, vendor: str, date: str,
                         subject: str, body: str) -> None:
        with self._edit():
            self._learn_from_email(sender, category, action, amount, vendor, date, subject, body)

    def _learn_from_email(self, sender: str, category: str, action: str,
                          amount: float, vendor: str, date: str,
                          subject: str, body: str) -> None:
        """
        Learn from a classified email.
        Builds bank-specific patterns and prompts.
        """
        domain = self._extract_domain(sender)
        action_key = str(action).strip().upper()
        category_key = str(category).strip().upper()

        # Generate actions must continue through the pure LLM pipeline.
        if action_key == "GENERATE":
            logger.debug(f"🔮 Bypassing pattern/template compilation for {domain} (Forcing pure LLM pipeline for GENERATE actions).")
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
                "last_updated": datetime.now().isoformat(),
                "source": "model_observation",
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
        if len(data["sample_subjects"]) < 10:
            data["sample_subjects"].append(subject)
        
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
        
        # Check if we should build a template
        if data["total_emails"] >= 3 and len(data["patterns"]["amount"]) > 0:
            self._build_template(domain)
        
        logger.debug(f"📚 Learned from {domain}: {category_key}/{action_key} (total: {data['total_emails']})")
    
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
        primary_category = max(data["categories"].items(), key=lambda x: x[1])[0] if data["categories"] else "NEEDS_REVIEW"
        primary_action = max(data["actions"].items(), key=lambda x: x[1])[0] if data["actions"] else "KEEP"
        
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
        
        self._templates[domain] = template
        
        self._stats["templates_created"] += 1
        self._stats["last_learning"] = datetime.now().isoformat()
        
        logger.debug("Learning template saved for %s", domain)
        return True
    
    def get_template(self, domain: str) -> Optional[Dict]:
        """Get template for a domain."""
        return self._memory.read("templates").get(domain)
    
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
        
        with self._edit():
            default_template = self._templates.setdefault(domain, default_template)
        
        logger.debug(f"📝 Created default template for {domain}")
        return default_template
    
    def get_stats(self) -> Dict:
        """Get learning statistics."""
        data = self._memory.read("observations")
        stats = self._memory.read("learner_stats").get("counts", {})
        return {
            "total_domains": len(data),
            "total_emails_learned": sum(d.get("total_emails", 0) for d in data.values()),
            "templates_created": stats.get("templates_created", 0),
            "last_learning": stats.get("last_learning"),
            "memory_file": str(self._memory.path),
        }

    def export_data(self) -> Dict:
        with self._edit():
            return {"observations": self.learning_data, "templates": self._templates}
    
    def clear_learning_data(self):
        """Clear all learning data and templates."""
        with self._lock:
            self._memory.clear("observations", "templates", "learner_stats")
            self.learning_data = {}
            self._templates = {}
        
        logger.debug("🗑️ Cleared all learning data and templates")


# ─── Singleton ──────────────────────────────────────────────────────────────

_prompt_learner = None


def get_prompt_learner() -> PromptLearner:
    """Get the global prompt learner instance."""
    global _prompt_learner
    if _prompt_learner is None:
        _prompt_learner = PromptLearner()
    return _prompt_learner