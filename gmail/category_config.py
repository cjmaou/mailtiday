from __future__ import annotations
# gmail/category_config.py

import os
import yaml
import logging
from pathlib import Path
from typing import Dict, Optional, List, Any

logger = logging.getLogger(__name__)


class CategoryConfig:
    """
    Category configuration manager.
    
    Priority (HIGHEST to LOWEST):
    1. config/categories.enc (encrypted - SOURCE OF TRUTH when available)
    2. config/categories.yaml (plain text - fallback if .enc not available)
    3. Hardcoded defaults (ultimate fallback)
    """
    
    def __init__(self, config_dir: str = "config"):
        """Initialize category config."""
        self.config_dir = Path(config_dir)
        self.config = {}
        self._loaded_from = None
        self._load_config()
    
    def _load_config(self):
        """Load configuration from best available source.

        Priority (runtime — categories.yaml is BUILD-TIME ONLY):
          1. categories.enc  — encrypted, source of truth for production
          2. categories.yaml — plain text, development / bootstrap only
          3. Hardcoded defaults — last resort, always warns
        """

        # ── Try 1: categories.enc (encrypted — production source of truth) ──
        enc_filename = os.getenv("GMAIL_PROJ_CONFIG_CATEGORIES", "categories.enc")
        categories_enc_path = self.config_dir / enc_filename

        if categories_enc_path.exists():
            try:
                from cryptography.fernet import Fernet
                from utils.env_loader import load_project_env
                from utils.secrets_vault import get_secret

                load_project_env()
                key_str = get_secret("ENCRYPTION_KEY")  # vault → config.env fallback

                if key_str:
                    cipher    = Fernet(
                        key_str.encode() if isinstance(key_str, str) else key_str
                    )
                    encrypted = categories_enc_path.read_bytes()
                    content   = cipher.decrypt(encrypted).decode("utf-8")
                    self.config       = yaml.safe_load(content) or {}
                    self._loaded_from = f"categories.enc (encrypted) @ {categories_enc_path}"
                    logger.info(
                        f"✅ Loaded {len(self.get_categories())} categories "
                        f"from {categories_enc_path}"
                    )
                    return
                else:
                    logger.warning(
                        "categories.enc found but ENCRYPTION_KEY unavailable — "
                        "trying categories.yaml fallback."
                    )
            except Exception as exc:
                logger.warning(
                    f"Failed to decrypt categories.enc: {exc} — "
                    "trying categories.yaml fallback."
                )

        # ── Try 2: categories.yaml (plain text — build-time / dev only) ──────
        yaml_path = self.config_dir / "categories.yaml"
        if yaml_path.exists():
            try:
                self.config       = yaml.safe_load(yaml_path.read_text()) or {}
                self._loaded_from = f"categories.yaml (plain text) @ {yaml_path}"
                logger.warning(
                    f"⚠️ Loaded categories from plain-text {yaml_path} — "
                    "run scripts/encrypt_category.py to generate categories.enc "
                    "for production use."
                )
                return
            except Exception as exc:
                logger.warning(f"Failed to load categories.yaml: {exc}")

        # ── Try 3: Hardcoded defaults (last resort) ───────────────────────────
        self._load_defaults()
        self._loaded_from = "hardcoded defaults"
    
    def _load_defaults(self):
        """Load hardcoded default category configuration (ULTIMATE FALLBACK)."""
        self.config = {
            "categories": {
                "PERSONAL": {
                    "description": "Personal communication from friends, family, or personal contacts",
                    "default_action": "KEEP",
                    "requires_action": True,
                    "is_purchase": False
                },
                "PERSONAL_FAMILY": {
                    "description": "Family communications, updates, and messages",
                    "default_action": "KEEP",
                    "requires_action": True,
                    "is_purchase": False
                },
                "PERSONAL_FRIENDS": {
                    "description": "Friends reaching out, social plans, casual conversations",
                    "default_action": "KEEP",
                    "requires_action": True,
                    "is_purchase": False
                },
                "PERSONAL_APPOINTMENT": {
                    "description": "Personal appointments, reminders, and confirmations",
                    "default_action": "KEEP",
                    "requires_action": True,
                    "is_purchase": False
                },
                "FINANCE_TRANSACTION": {
                    "description": "Completed consumer purchases and financial transactions",
                    "default_action": "GENERATE",
                    "requires_action": False,
                    "is_purchase": True
                },
                "FINANCE_STATEMENT": {
                    "description": "Periodic statements and reports",
                    "default_action": "READ",
                    "requires_action": False,
                    "is_purchase": False
                },
                "FINANCE_BILL_DUE": {
                    "description": "Bills requiring payment",
                    "default_action": "KEEP",
                    "requires_action": True,
                    "is_purchase": False
                },
                "FINANCE_INVESTMENT_ALERT": {
                    "description": "Investment and brokerage alerts",
                    "default_action": "READ",
                    "requires_action": False,
                    "is_purchase": False
                },
                "WORK_IMPORTANT": {
                    "description": "Important work communication",
                    "default_action": "KEEP",
                    "requires_action": True,
                    "is_purchase": False
                },
                "WORK_NOTIFICATION": {
                    "description": "Automated work notifications",
                    "default_action": "READ",
                    "requires_action": False,
                    "is_purchase": False
                },
                "MARKETING": {
                    "description": "Promotional and advertising content",
                    "default_action": "READ",
                    "requires_action": False,
                    "is_purchase": False
                },
                "PRODUCT_SUPPORT": {
                    "description": "Customer/product support replies addressing a specific ticket, order, or question - troubleshooting, warranty claims, return/repair assistance",
                    "default_action": "KEEP",
                    "requires_action": True,
                    "is_purchase": False
                },
                "SOCIAL_MEDIA": {
                    "description": "Social media notifications",
                    "default_action": "READ",
                    "requires_action": False,
                    "is_purchase": False
                },
                "ACCOUNT_SECURITY": {
                    "description": "Security alerts and authentication",
                    "default_action": "KEEP",
                    "requires_action": True,
                    "is_purchase": False
                },
                "URGENT_ACTION_REQUIRED": {
                    "description": "Urgent actions needed",
                    "default_action": "KEEP",
                    "requires_action": True,
                    "is_purchase": False
                },
                "ORDER_CONFIRMATION": {
                    "description": "Order and purchase confirmations",
                    "default_action": "GENERATE",
                    "requires_action": False,
                    "is_purchase": True
                },
                "SHIPPING_UPDATE": {
                    "description": "Shipment tracking updates",
                    "default_action": "READ",
                    "requires_action": False,
                    "is_purchase": False
                },
                "RETURNS_REFUNDS": {
                    "description": "Returns and refunds",
                    "default_action": "GENERATE",
                    "requires_action": False,
                    "is_purchase": True
                },
                "TRAVEL_BOOKING": {
                    "description": "Travel reservations",
                    "default_action": "KEEP",
                    "requires_action": True,
                    "is_purchase": False
                },
                "TRAVEL_STATUS": {
                    "description": "Travel status updates",
                    "default_action": "KEEP",
                    "requires_action": True,
                    "is_purchase": False
                },
                "HEALTHCARE": {
                    "description": "Healthcare and medical: patient portals (e.g. MyChart / AHS Connect Care), clinics, labs, pharmacies - appointments, test results, referrals, prescriptions. NEVER auto-read.",
                    "default_action": "KEEP",
                    "requires_action": True,
                    "is_purchase": False
                },
                "GOVERNMENT_HEALTH": {
                    "description": "Government health notices (e.g. Government of Alberta / Alberta Health, public health, health-card, immunization records). NEVER auto-read.",
                    "default_action": "KEEP",
                    "requires_action": True,
                    "is_purchase": False
                },
                "GOVERNMENT_LEGAL": {
                    "description": "Government and legal notices: federal / provincial / municipal agencies, courts, licences, immigration, benefits. NEVER auto-read.",
                    "default_action": "KEEP",
                    "requires_action": True,
                    "is_purchase": False
                },
                "IDENTITY_CREDIT": {
                    "description": "Identity and credit-bureau mail (TransUnion, Equifax, Experian, ID-verification and identity-monitoring services): credit report / score changes, fraud alerts, new inquiries, identity verification. NEVER auto-read.",
                    "default_action": "KEEP",
                    "requires_action": True,
                    "is_purchase": False
                },
                "FINANCE_TAX": {
                    "description": "Tax notices, assessments, slips and refunds (CRA, IRS, ...). NEVER auto-read.",
                    "default_action": "KEEP",
                    "requires_action": True,
                    "is_purchase": False
                },
                "HOME_SERVICES": {
                    "description": "Home services",
                    "default_action": "KEEP",
                    "requires_action": True,
                    "is_purchase": False
                },
                "STREAMING_SUBSCRIPTIONS": {
                    "description": "Streaming subscriptions",
                    "default_action": "READ",
                    "requires_action": False,
                    "is_purchase": False
                },
                "SOFTWARE_SUBSCRIPTIONS": {
                    "description": "Software subscriptions",
                    "default_action": "READ",
                    "requires_action": False,
                    "is_purchase": False
                },
                "NEWS_DIGESTS": {
                    "description": "News and digest newsletters",
                    "default_action": "READ",
                    "requires_action": False,
                    "is_purchase": False
                },
                "REFERENCE_ARCHIVE": {
                    "description": "Reference documents",
                    "default_action": "READ",
                    "requires_action": False,
                    "is_purchase": False
                },
                "SPAM_LOW_VALUE": {
                    "description": "Spam and low-value messages",
                    "default_action": "READ",
                    "requires_action": False,
                    "is_purchase": False
                },
                "OTHER": {
                    "description": "Uncategorized emails",
                    "default_action": "KEEP",
                    "requires_action": True,
                    "is_purchase": False
                }
            },
            "overrides": {
                "force_read": ["SPAM_LOW_VALUE", "SOCIAL_MEDIA", "NEWS_DIGESTS", "MARKETING"],
                "force_keep": [
                    "ACCOUNT_SECURITY", 
                    "URGENT_ACTION_REQUIRED",
                    "PERSONAL",
                    "PERSONAL_FAMILY",
                    "PERSONAL_FRIENDS",
                    "PERSONAL_APPOINTMENT",
                    "HEALTHCARE",
                    "GOVERNMENT_HEALTH",
                    "GOVERNMENT_LEGAL",
                    "IDENTITY_CREDIT",
                    "FINANCE_TAX",
                    "HOME_SERVICES",
                    "PRODUCT_SUPPORT"
                ],
                # Categories that must NEVER be auto-marked read, whatever any
                # classifier / rule / cache says (enforced by gmail/safety.py,
                # which unions this list with its own hardcoded set - so editing
                # this list can only ADD protection, never remove it).
                "never_read": [
                    "GOVERNMENT_LEGAL",
                    "GOVERNMENT_HEALTH",
                    "HEALTHCARE",
                    "IDENTITY_CREDIT",
                    "FINANCE_TAX",
                    "FINANCE_BILL_DUE",
                    "ACCOUNT_SECURITY",
                    "URGENT_ACTION_REQUIRED"
                ],
                "purchase_categories": ["FINANCE_TRANSACTION", "ORDER_CONFIRMATION", "RETURNS_REFUNDS"],
                "generate_categories": ["FINANCE_TRANSACTION", "ORDER_CONFIRMATION", "RETURNS_REFUNDS"]
            }
        }
        logger.warning(f"Using hardcoded default categories ({len(self.get_categories())} categories)")
    
    def get_loaded_from(self) -> str:
        """Return where the config was loaded from."""
        return self._loaded_from or "unknown"
    
    def get_categories(self) -> Dict[str, dict]:
        """Get all categories."""
        return self.config.get('categories', {})
    
    def get_category(self, category_name: str) -> Optional[dict]:
        """Get a specific category configuration."""
        categories = self.get_categories()
        return categories.get(category_name)
    
    def get_default_action(self, category_name: str) -> str:
        """Get default action for a category."""
        cat = self.get_category(category_name)
        if cat:
            return cat.get('default_action', 'KEEP')
        return 'KEEP'
    
    def get_requires_action(self, category_name: str) -> bool:
        """Check if a category requires action."""
        cat = self.get_category(category_name)
        if cat:
            return cat.get('requires_action', True)
        return True
    
    def get_is_purchase(self, category_name: str) -> bool:
        """Check if a category is a purchase."""
        cat = self.get_category(category_name)
        if cat:
            return cat.get('is_purchase', False)
        return False
    
    def get_force_read_categories(self) -> List[str]:
        """Get categories that should be force-read."""
        overrides = self.config.get('overrides', {})
        return overrides.get('force_read', [])
    
    def get_force_keep_categories(self) -> List[str]:
        """Get categories that should be force-kept."""
        overrides = self.config.get('overrides', {})
        return overrides.get('force_keep', [])
    
    def get_never_read_categories(self) -> List[str]:
        """Categories that must never be auto-marked read (see gmail/safety.py)."""
        overrides = self.config.get('overrides', {})
        return overrides.get('never_read') or []

    def get_purchase_categories(self) -> List[str]:
        """Get categories that are purchases."""
        overrides = self.config.get('overrides', {})
        return overrides.get('purchase_categories', [])
    
    def get_generate_categories(self) -> List[str]:
        """Get categories that should generate receipts."""
        overrides = self.config.get('overrides', {})
        return overrides.get('generate_categories', [])
    
    def get_categories_with_action(self, action: str) -> List[str]:
        """Get all categories that have a specific default action."""
        result = []
        for name, config in self.get_categories().items():
            if config.get('default_action') == action:
                result.append(name)
        return result
    
    def get_overrides(self) -> Dict[str, Any]:
        """Get all override rules."""
        return self.config.get('overrides', {})
    
    def reload(self):
        """Reload configuration from disk."""
        self._load_config()


# ─── SINGLETON ───────────────────────────────────────────────────────────────

_category_config: Optional[CategoryConfig] = None


def get_category_config(config_dir: str = "config") -> CategoryConfig:
    """Get or create the global CategoryConfig instance."""
    global _category_config
    if _category_config is None:
        _category_config = CategoryConfig(config_dir=config_dir)
    return _category_config


def invalidate_category_config() -> None:
    """
    Discard the singleton so the next call to get_category_config()
    reloads from disk. Call this after re-encrypting categories.enc.
    """
    global _category_config
    _category_config = None
    logger.debug("🔄 CategoryConfig singleton invalidated — will reload on next access")