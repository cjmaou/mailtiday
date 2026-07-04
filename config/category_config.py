# ai_agent/config/category_config.py
"""
Category configuration - single source of truth.
Loads from YAML file and provides access to category rules.
"""

import os
import yaml
import logging
from pathlib import Path
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from functools import lru_cache

logger = logging.getLogger(__name__)


@dataclass
class CategoryRule:
    """Rule for a single category."""
    name: str
    description: str
    default_action: str
    requires_action: bool
    is_purchase: bool
    examples: List[str] = field(default_factory=list)


class CategoryConfig:
    """Category configuration manager."""
    
    def __init__(self, config_path: Optional[Path] = None):
        if config_path is None:
            config_path = Path(__file__).parent / "categories.yaml"
        
        self.config_path = config_path
        self._data: Dict[str, Any] = {}
        self._rules: Dict[str, CategoryRule] = {}
        self._purchase_categories: List[str] = []
        self._force_read: List[str] = []
        self._force_keep: List[str] = []
        
        self._load()
    
    def _load(self):
        """Load configuration from YAML file."""
        if not self.config_path.exists():
            logger.warning(f"Config file not found: {self.config_path}, using defaults")
            self._load_defaults()
            return
        
        try:
            with open(self.config_path, 'r', encoding='utf-8') as f:
                self._data = yaml.safe_load(f) or {}
            
            # Parse categories
            categories = self._data.get('categories', {})
            for name, data in categories.items():
                self._rules[name] = CategoryRule(
                    name=name,
                    description=data.get('description', ''),
                    default_action=data.get('default_action', 'READ'),
                    requires_action=data.get('requires_action', False),
                    is_purchase=data.get('is_purchase', False),
                    examples=data.get('examples', []),
                )
            
            # Parse overrides
            overrides = self._data.get('overrides', {})
            self._purchase_categories = overrides.get('purchase_categories', [])
            self._force_read = overrides.get('force_read', [])
            self._force_keep = overrides.get('force_keep', [])
            
            logger.info(f"✅ Loaded {len(self._rules)} categories from {self.config_path}")
            
        except Exception as e:
            logger.error(f"Failed to load config: {e}")
            self._load_defaults()
    
    def _load_defaults(self):
        """Load default configuration."""
        # Basic defaults if YAML is missing
        defaults = {
            "FINANCE_TRANSACTION": CategoryRule(
                name="FINANCE_TRANSACTION",
                description="Financial transactions",
                default_action="GENERATE",
                requires_action=False,
                is_purchase=True,
            ),
            "ACCOUNT_SECURITY": CategoryRule(
                name="ACCOUNT_SECURITY",
                description="Security alerts",
                default_action="KEEP",
                requires_action=True,
                is_purchase=False,
            ),
            "MARKETING": CategoryRule(
                name="MARKETING",
                description="Marketing emails",
                default_action="READ",
                requires_action=False,
                is_purchase=False,
            ),
            "OTHER": CategoryRule(
                name="OTHER",
                description="Uncategorized",
                default_action="KEEP",
                requires_action=True,
                is_purchase=False,
            ),
        }
        self._rules = defaults
        self._purchase_categories = ["FINANCE_TRANSACTION"]
        self._force_read = ["SPAM_LOW_VALUE"]
        self._force_keep = ["ACCOUNT_SECURITY", "URGENT_ACTION_REQUIRED"]
        logger.warning("Using default category configuration")
    
    def get_rule(self, category: str) -> Optional[CategoryRule]:
        """Get the rule for a category."""
        return self._rules.get(category)
    
    def get_default_action(self, category: str) -> str:
        """Get the default action for a category."""
        rule = self.get_rule(category)
        if rule:
            action = rule.default_action
            # Apply force overrides
            if category in self._force_read:
                return "READ"
            if category in self._force_keep:
                return "KEEP"
            return action
        return "READ"  # Default fallback
    
    def get_requires_action(self, category: str) -> bool:
        """Get whether the category requires action."""
        rule = self.get_rule(category)
        if rule:
            return rule.requires_action
        return False
    
    def is_purchase_category(self, category: str) -> bool:
        """Check if category is a purchase category."""
        return category in self._purchase_categories
    
    def get_purchase_categories(self) -> List[str]:
        """Get all purchase categories."""
        return self._purchase_categories.copy()
    
    def get_all_categories(self) -> List[str]:
        """Get all category names."""
        return list(self._rules.keys())
    
    def get_category_description(self, category: str) -> str:
        """Get the description for a category."""
        rule = self.get_rule(category)
        return rule.description if rule else ""
    
    def get_prompt_categories(self) -> str:
        """Get categories formatted for LLM prompt."""
        lines = []
        for name, rule in self._rules.items():
            lines.append(f"{name}: {rule.description}")
            if rule.examples:
                lines.append(f"  Examples: {', '.join(rule.examples[:3])}")
        return "\n".join(lines)
    
    def get_prompt_actions(self) -> str:
        """Get actions formatted for LLM prompt."""
        return "KEEP | READ | GENERATE"


# Singleton instance
_config: Optional[CategoryConfig] = None


def get_category_config() -> CategoryConfig:
    """Get the global category configuration instance."""
    global _config
    if _config is None:
        _config = CategoryConfig()
    return _config