from __future__ import annotations
# gmail/prompt_manager.py

import os
import json
import re
import yaml
import logging
from pathlib import Path
from typing import Optional, Dict, Any
from cryptography.fernet import Fernet
from dotenv import load_dotenv

# Load .env file
load_dotenv()

logger = logging.getLogger(__name__)

DEFAULT_TEMPLATE_CATEGORIES = ["FINANCE_TRANSACTION"]


class _TemplateNotApplicable(Exception):
    pass

# 🧪 DEBUG SWITCH: Regex pattern matching template IDs to skip loading (e.g., r'^[1-9]00$' matches 100 to 900)
# Set to None to load all templates normally.
# NOTE: this was left active in production and was silently disabling the
# TD Bank (100), Chase (200), and American Express (300) templates, forcing
# every email from those banks through the generic fallback prompt instead
# of their dedicated extraction template. Confirmed root cause of TD Bank
# ACH alerts picking up stale example data (e.g. "20 20 BLIND INSTALLATI").
SKIP_TEMPLATES_PATTERN = None

class PromptManager:
    """
    Secure prompt manager with ALL data encrypted in project/config/
    All encrypted files are directly in config/ (no subfolders)
    """
    
    def __init__(self, config_dir: str = "config", encryption_key: bytes = None):
        """Initialize the PromptManager."""
        if not encryption_key:
            raise ValueError("Encryption key required for secure storage")
        
        self.cipher = Fernet(encryption_key)
        
        # Setup directories - all files directly in config_dir
        self.config_dir = Path(config_dir)
        
        self._ensure_directories()
        
        # In-memory caches (all decrypted)
        self._categories: Dict[str, dict] = {}
        self._lookup_table: Dict[str, str] = {}  # domain → template_id
        self._bank_prompt_cache: Dict[str, dict] = {}  # template_id → template_data
        self._fallback_prompt: Optional[str] = None
        
        # Load all data into memory
        self._load_all_data()
        
        logger.info(f"✅ PromptManager initialized (ALL DATA ENCRYPTED)")
        logger.info(f"   Config directory (as given): {self.config_dir}")
        logger.info(f"   Config directory (resolved): {self.config_dir.resolve()}")
        logger.info(f"   Categories: {len(self._categories)} loaded")
        logger.info(f"   Lookup table: {len(self._lookup_table)} domain mappings")
        logger.info(f"   Bank templates: {len(self._bank_prompt_cache)} cached")
        logger.info(f"   Fallback prompt: {'loaded' if self._fallback_prompt else 'not found'}")
    
    def _ensure_directories(self):
        """Create necessary directories if they don't exist."""
        try:
            self.config_dir.mkdir(parents=True, exist_ok=True)
            logger.debug(f"📁 Ensured config directory exists: {self.config_dir}")
        except Exception as e:
            logger.error(f"Failed to create directories: {e}")
            raise
    
    def _load_all_data(self):
        """Load all encrypted data into memory."""
        self._load_categories()
        self._load_lookup_table()
        self._load_all_bank_templates()
        self._load_fallback_prompt()
    
    def _decrypt_file(self, file_path: Path) -> str:
        """Decrypt a file and return its contents as string."""
        if not file_path.exists():
            return None
        
        try:
            with open(file_path, 'rb') as f:
                encrypted_data = f.read()
            
            decrypted = self.cipher.decrypt(encrypted_data)
            return decrypted.decode('utf-8')
        except Exception as e:
            logger.error(f"Failed to decrypt {file_path}: {e}")
            return None
    
    def _encrypt_file(self, file_path: Path, data: str):
        """Encrypt and save data to a file."""
        try:
            encrypted = self.cipher.encrypt(data.encode('utf-8'))
            with open(file_path, 'wb') as f:
                f.write(encrypted)
            logger.debug(f"💾 Encrypted: {file_path}")
        except Exception as e:
            logger.error(f"Failed to encrypt {file_path}: {e}")
            raise
    
    def _load_categories(self):
        """Load and decrypt categories from categories.enc."""
        categories_path = self.config_dir / "categories.enc"
        
        if not categories_path.exists():
            logger.warning(f"⚠️ categories.enc not found: {categories_path}")
            logger.info(f"   Creating default categories.enc...")
            self._save_categories(self._get_default_categories())
            return
        
        decrypted = self._decrypt_file(categories_path)
        if decrypted:
            try:
                self._categories = yaml.safe_load(decrypted) or {}
                logger.debug(f"✅ Loaded {len(self._categories)} categories")
            except Exception as e:
                logger.error(f"Failed to parse categories: {e}")
                self._categories = {}
    
    def _get_default_categories(self) -> dict:
        """Get default categories configuration."""
        return {
            "categories": {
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
                "PERSONAL": {
                    "description": "Personal communication",
                    "default_action": "KEEP",
                    "requires_action": True,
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
                "OTHER": {
                    "description": "Uncategorized emails",
                    "default_action": "KEEP",
                    "requires_action": True,
                    "is_purchase": False
                },
                # Protected categories: never auto-marked read (see gmail/safety.py)
                "HEALTHCARE": {
                    "description": "Patient portals (MyChart / AHS), clinics, labs, pharmacies: appointments, results, referrals",
                    "default_action": "KEEP",
                    "requires_action": True,
                    "is_purchase": False
                },
                "GOVERNMENT_HEALTH": {
                    "description": "Government health notices (Alberta Health, public health, health card)",
                    "default_action": "KEEP",
                    "requires_action": True,
                    "is_purchase": False
                },
                "GOVERNMENT_LEGAL": {
                    "description": "Government and legal notices (federal, provincial, municipal, courts, licences)",
                    "default_action": "KEEP",
                    "requires_action": True,
                    "is_purchase": False
                },
                "IDENTITY_CREDIT": {
                    "description": "Credit bureaus and identity services (TransUnion, Equifax, Experian): reports, alerts, verification",
                    "default_action": "KEEP",
                    "requires_action": True,
                    "is_purchase": False
                },
                "FINANCE_TAX": {
                    "description": "Tax notices, assessments, slips and refunds",
                    "default_action": "KEEP",
                    "requires_action": True,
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
                }
            }
        }
    
    def _save_categories(self, categories_data: dict):
        """Save and encrypt categories."""
        categories_path = self.config_dir / "categories.enc"
        yaml_data = yaml.dump(categories_data, default_flow_style=False)
        self._encrypt_file(categories_path, yaml_data)
        self._categories = categories_data
        logger.info(f"💾 Saved categories.enc ({len(self._categories)} categories)")
    
    def _load_lookup_table(self):
        """Load and decrypt the domain lookup table."""
        lookup_path = self.config_dir / "lookup.enc"
        
        if not lookup_path.exists():
            logger.warning(f"⚠️ lookup.enc not found: {lookup_path}")
            logger.info(f"   Creating empty lookup.enc...")
            self._save_lookup_table({})
            return
        
        decrypted = self._decrypt_file(lookup_path)
        if decrypted:
            try:
                self._lookup_table = json.loads(decrypted)
                logger.debug(f"✅ Loaded lookup table: {len(self._lookup_table)} mappings")
            except Exception as e:
                logger.error(f"Failed to parse lookup table: {e}")
                self._lookup_table = {}
    
    def _save_lookup_table(self, lookup_data: Dict[str, str]):
        """Save and encrypt the lookup table."""
        lookup_path = self.config_dir / "lookup.enc"
        json_data = json.dumps(lookup_data, indent=2)
        self._encrypt_file(lookup_path, json_data)
        self._lookup_table = lookup_data
        logger.debug(f"💾 Saved lookup.enc ({len(lookup_data)} mappings)")
    
    def _load_all_bank_templates(self):
            """Load and decrypt all bank templates from config/*.enc (except special files)."""
            special_files = {"categories.enc", "lookup.enc", "fallback.enc", "prompt_template.enc", "categories.yaml", "prompt_new.txt"}
            enc_files = list(self.config_dir.glob("*.enc"))
            
            # Compile debug exclusion switch if active
            skip_regex = re.compile(SKIP_TEMPLATES_PATTERN) if SKIP_TEMPLATES_PATTERN else None
            if skip_regex:
                logger.warning(
                    f"🧪⚠️ SKIP_TEMPLATES_PATTERN is ACTIVE ('{SKIP_TEMPLATES_PATTERN}') — this is a debug "
                    f"switch and should be None in production. Any bank template whose ID matches this "
                    f"pattern will silently fall back to the generic prompt for every email from that bank."
                )
            skipped = []
            
            for enc_path in enc_files:
                if enc_path.name in special_files:
                    continue
                
                template_id = enc_path.stem
                
                # 🛡️ Debug Guardrail: Check if the template falls into the disabled range
                if skip_regex and skip_regex.match(template_id):
                    skipped.append(template_id)
                    logger.warning(f"⏭️ Debug Guardrail: Skipping loading disabled template layer '{template_id}.enc'")
                    continue
                
                decrypted = self._decrypt_file(enc_path)
                if decrypted:
                    try:
                        template_data = json.loads(decrypted)
                        self._bank_prompt_cache[template_id] = template_data
                        logger.debug(f"💾 Cached bank template: {template_id} ({template_data.get('name', 'Unknown')})")
                    except Exception as e:
                        logger.error(f"Failed to parse template {enc_path.name}: {e}")

            if skipped:
                logger.warning(
                    f"🧪⚠️ {len(skipped)} bank template(s) were NOT loaded due to the debug switch: {skipped}. "
                    f"Every email routed to one of these templates is being misclassified with the generic "
                    f"fallback prompt instead."
                )
    
    def _is_valid_fallback_template(self, text: Optional[str]) -> bool:
        if not text or not text.strip():
            return False

        stripped = text.strip()
        if stripped.startswith("{"):
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, dict) and ("prompts" in parsed or "patterns" in parsed or "priority" in parsed):
                    logger.error(
                        "❌ Fallback prompt looks like a JSON rules/template catalog entry, "
                        "not a natural-language prompt. Refusing to use it as-is: "
                        f"{stripped[:200]!r}"
                    )
                    return False
            except (json.JSONDecodeError, ValueError):
                pass

        return True

    def _load_fallback_prompt(self):
        """Load the fallback prompt from fallback.enc (encrypted)."""
        fallback_path = self.config_dir / "fallback.enc"
        resolved_path = fallback_path.resolve()
        logger.info(f"📂 Loading fallback prompt from: {resolved_path}")

        if fallback_path.exists():
            decrypted = self._decrypt_file(fallback_path)
            if decrypted:
                if self._is_valid_fallback_template(decrypted):
                    self._fallback_prompt = decrypted
                    logger.info(f"📝 Loaded fallback prompt from {resolved_path} ({len(self._fallback_prompt)} chars, {len(self._fallback_prompt.splitlines())} lines)")
                    return
                else:
                    logger.error(
                        f"❌ {resolved_path} contains an invalid/corrupted prompt (see above). "
                        "Using the built-in default in memory instead so classification "
                        f"keeps working, but {resolved_path} is NOT being overwritten."
                    )
                    self._fallback_prompt = self._get_default_fallback()
                    return
            else:
                logger.error(
                    f"❌ {resolved_path} EXISTS but failed to decrypt - key mismatch. "
                    "Using the built-in default in memory for now so classification keeps working."
                )
                self._fallback_prompt = self._get_default_fallback()
                return
        
        logger.warning(f"⚠️ {resolved_path} not found, creating default...")
        self._save_fallback_prompt(self._get_default_fallback())
    
    def _save_fallback_prompt(self, prompt_text: str):
        """Save and encrypt the fallback prompt."""
        fallback_path = self.config_dir / "fallback.enc"
        self._encrypt_file(fallback_path, prompt_text)
        self._fallback_prompt = prompt_text
        logger.info(f"💾 Saved {fallback_path.resolve()} ({len(prompt_text)} chars, {len(prompt_text.splitlines())} lines)")
    
    def _get_default_fallback(self) -> str:
        """Hardcoded default fallback prompt (minimal)."""
        return """You are an email classification AI.

Classify this email into one category.

SENSITIVE MAIL - classify it into its own category, never into MARKETING or any
auto-read category, even when it looks promotional:
- Government mail of any level (e.g. "Government of Alberta <noreply@health.alberta.ca>")
  -> GOVERNMENT_HEALTH or GOVERNMENT_LEGAL
- Credit bureaus / identity services (e.g. TransUnion, Equifax, Experian)
  -> IDENTITY_CREDIT
- Patient portals, clinics, labs, health authorities (e.g. MyChart via ahs.ca)
  -> HEALTHCARE
- Tax, legal and security notices -> FINANCE_TAX, GOVERNMENT_LEGAL, ACCOUNT_SECURITY
Be conservative with "confidence": report below 0.85 whenever you are not clearly
sure the email is harmless. When unsure, prefer OTHER (kept for the user to review).

For every field, scan the email body for the value before defaulting to empty —
do not leave a field blank just because it wasn't obvious at a glance.

Field-by-field extraction rules:
- amount: the transaction/purchase total, digits only, no currency symbol (e.g. 45.20).
- vendor: the merchant or company name the money was paid to.
- date: the transaction date, converted to YYYY-MM-DD. Look for phrases like
  "Date:", "Transaction Date:", "Posted on", or a date near the amount. If the
  email gives a date in another format (e.g. "Jul 18, 2026" or "18/07/2026"),
  convert it to YYYY-MM-DD yourself. If truly no date appears anywhere in the
  email, use "".
- card_last4: the last 4 digits of the card/account used. Look for phrases like
  "ending in 1234", "card ending 1234", "x1234", "****1234", or "account ending
  in 1234". Return just the 4 digits (e.g. "1234"). If no card/account number
  appears anywhere in the email, use "0000".

Only leave date or card_last4 empty/"0000" after you have actually searched the
whole body for the patterns above — most bank and purchase emails contain both.

Example (for a FINANCE_TRANSACTION email containing "Purchase Amount: $45.20"
and "Card ending in 4321" and "Date: Jul 18, 2026"):
{"category": "FINANCE_TRANSACTION", "confidence": 0.95, "reason": "purchase confirmation", "amount": 45.20, "vendor": "CO-OP", "date": "2026-07-18", "card_last4": "4321"}

Return JSON with exactly these keys: category, confidence, reason, amount, vendor, date, card_last4.

From: {sender}
Subject: {subject}
Body: {body}
"""

    def _extract_domain(self, email_address: str) -> Optional[str]:
        """Safely extract domain from an email address without triggering error logs or crashes."""
        if not email_address or not isinstance(email_address, str):
            return None
            
        match = re.search(r"@([\w.-]+)", email_address.lower())
        return match.group(1) if match else None

    def _get_bank_template(self, template_id: str) -> dict:
        """Get a bank template (from memory cache)."""
        if template_id not in self._bank_prompt_cache:
            raise KeyError(f"Bank template '{template_id}' not found in cache")
        return self._bank_prompt_cache[template_id]

    # ─── PUBLIC METHODS ──────────────────────────────────────────────────

    @staticmethod
    def template_applies(template: dict, category: Optional[str]) -> bool:
        """A bank template only covers the categories it lists (default FINANCE_TRANSACTION).

        category=None means "not classified yet": the template is used for the first pass.
        """
        allowed = template.get("categories") or DEFAULT_TEMPLATE_CATEGORIES
        if isinstance(allowed, str):
            allowed = [allowed]
        if category is None:
            return True
        return str(category).strip().upper() in {str(c).strip().upper() for c in allowed}

    def template_for_sender(self, sender_email: str) -> Optional[dict]:
        domain = self._extract_domain(sender_email.strip()) if isinstance(sender_email, str) else None
        template_id = self._lookup_table.get(domain) if domain else None
        return self._bank_prompt_cache.get(template_id) if template_id else None

    def compose_prompt(self, sender_email: str, email_body: str, subject: str = "",
                       category: Optional[str] = None) -> dict:
        """Compose prompt using bank template or fallback seamlessly.

        When `category` is known, bank templates are used only if it is in the template's `categories`.
        """
        # Clean down any raw header data to insulate from extraction artifacts
        sender_email = sender_email.strip() if isinstance(sender_email, str) else ""
        
        if sender_email:
            domain = self._extract_domain(sender_email)
            if domain:
                template_id = self._lookup_table.get(domain)
                if template_id:
                    try:
                        template = self._get_bank_template(template_id)
                        if not self.template_applies(template, category):
                            raise _TemplateNotApplicable(category)
                        system_prompt, user_prompt = self._build_bank_prompt(template, domain, email_body)
                        logger.info(f"🏦 Using bank template: {template.get('name', template_id)}")
                        return {
                            "system": system_prompt,
                            "user": user_prompt,
                            "source": "bank",
                            "bank_name": template.get('name', template_id),
                            "template_id": template_id
                        }
                    except _TemplateNotApplicable:
                        logger.debug("Bank template %s skipped for category %s", template_id, category)
                    except Exception as e:
                        # This used to fail silently (`except Exception: pass`),
                        # which is how a missing/skipped bank template (e.g. TD
                        # Bank's "100" template) went undetected: every email
                        # from that domain quietly fell through to the generic
                        # fallback prompt with no trace in the logs. Always log
                        # this — a domain mapped to a template_id that can't
                        # actually be loaded means every email from that sender
                        # is being classified with the wrong prompt.
                        logger.warning(
                            f"⚠️ Domain '{domain}' is mapped to template_id '{template_id}' but it "
                            f"could not be loaded/used ({e}). Falling back to generic prompt — "
                            f"this sender is NOT getting its bank-specific extraction rules."
                        )
        
        # Safe structural fallback sequence without firing system alerts
        system_prompt, user_prompt = self._build_fallback_prompt(sender_email, subject, email_body)
        return {
            "system": system_prompt,
            "user": user_prompt,
            "source": "fallback"
        }

    def _build_bank_prompt(self, template: dict, domain: str, email_body: str) -> tuple:
        """Build system and user prompts from bank template."""
        system_prompt = (
            f"You are the data parsing engine for {template.get('name', domain.upper())}.\n"
            f"Extract targets strictly: {', '.join(template.get('targets', ['amount', 'vendor', 'date']))}\n"
            f"Guardrail Constraints: {template.get('guardrail', 'No specific constraints')}\n"
            f"Always extract: amount, vendor, date, card_last4\n\n"
            f"date: search the whole body for the transaction/posting date "
            f"(look for \"Date:\", \"Transaction Date:\", \"Posted on\", or a date "
            f"sitting near the amount) and convert it to YYYY-MM-DD. Only use \"\" "
            f"if no date appears anywhere in the body.\n"
            f"card_last4: search the whole body for the last 4 digits of the card "
            f"or account (look for \"ending in 1234\", \"x1234\", \"****1234\", "
            f"\"account ending in 1234\") and return just those 4 digits. Only use "
            f"\"0000\" if no card/account number appears anywhere in the body.\n"
            f"Example: body contains \"Purchase Amount: $85.64\", \"Card ending in "
            f"9021\", \"Date: Jul 18, 2026\" -> "
            f"{{\"amount\": 85.64, \"vendor\": \"...\", \"date\": \"2026-07-18\", \"card_last4\": \"9021\"}}"
        )
        
        user_prompt = (
            f"SOURCE: {domain.upper()} Alert Stream\n"
            f"RAW EMAIL TRANSACTION BUFFER:\n"
            f"\"\"\"\n{email_body}\n\"\"\"\n\n"
            f"Process the payload directly into a verified structured format.\n"
            f"Return JSON with: category, confidence, reason, amount, vendor, date, card_last4"
        )
        
        return system_prompt, user_prompt

    def _fill_template_placeholders(self, template: str, sender: str, subject: str, body: str) -> str:
        """Substitute placeholders without using str.format() to avoid brace conflicts."""
        if not body or not body.strip():
            body = "No email body content was found in this message."
            
        return (
            template
            .replace("{sender}", sender if sender else "unknown@domain.com")
            .replace("{subject}", subject if subject else "(No Subject)")
            .replace("{body}", body)
        )

    def _build_fallback_prompt(self, sender: str, subject: str, body: str) -> tuple:
        """Build prompts from fallback template."""
        template = self._fallback_prompt or self._get_default_fallback()
        if not self._is_valid_fallback_template(template):
            template = self._get_default_fallback()
        
        system_prompt = self._fill_template_placeholders(
            template, 
            sender=sender, 
            subject=subject, 
            body=body[:1500] if body else "No email body content was found in this message."
        )
        
        user_prompt = "Return JSON only."
        return system_prompt, user_prompt

    # ─── CATEGORY METHODS ──────────────────────────────────────────────────

    def get_categories(self) -> Dict[str, dict]:
        """Get all categories."""
        return self._categories.get('categories', {})
    
    def get_category(self, category_name: str) -> Optional[dict]:
        """Get a specific category configuration."""
        categories = self.get_categories()
        return categories.get(category_name)
    
    def get_default_action(self, category_name: str) -> str:
        """Get default action for a category."""
        cat = self.get_category(category_name)
        return cat.get('default_action', 'KEEP') if cat else 'KEEP'
    
    def get_requires_action(self, category_name: str) -> bool:
        """Check if category requires action."""
        cat = self.get_category(category_name)
        return cat.get('requires_action', True) if cat else True
    
    def reload_categories(self):
        """Reload categories from categories.enc."""
        self._load_categories()
        logger.info(f"🔄 Reloaded {len(self.get_categories())} categories")

    # ─── MANAGEMENT METHODS ──────────────────────────────────────────────

    def add_mapping(self, domain: str, template_id: str) -> bool:
        """Add a domain → template_id mapping."""
        try:
            self._lookup_table[domain.lower()] = template_id
            self._save_lookup_table(self._lookup_table)
            logger.info(f"✅ Added mapping: {domain} → {template_id}")
            return True
        except Exception as e:
            logger.error(f"Failed to add mapping: {e}")
            return False

    def remove_mapping(self, domain: str) -> bool:
        """Remove a domain mapping."""
        try:
            domain = domain.lower()
            if domain in self._lookup_table:
                del self._lookup_table[domain]
                self._save_lookup_table(self._lookup_table)
                logger.info(f"✅ Removed mapping: {domain}")
                return True
            return False
        except Exception as e:
            logger.error(f"Failed to remove mapping: {e}")
            return False

    def add_template(self, template_id: str, template_data: dict) -> bool:
        """Add or update a bank template."""
        try:
            template_path = self.config_dir / f"{template_id}.enc"
            json_data = json.dumps(template_data, indent=2)
            self._encrypt_file(template_path, json_data)
            
            self._bank_prompt_cache[template_id] = template_data
            logger.info(f"✅ Added/updated template: {template_id}")
            return True
        except Exception as e:
            logger.error(f"Failed to add template: {e}")
            return False

    def delete_template(self, template_id: str) -> bool:
        """Delete a bank template."""
        try:
            template_path = self.config_dir / f"{template_id}.enc"
            if template_path.exists():
                template_path.unlink()
            
            if template_id in self._bank_prompt_cache:
                del self._bank_prompt_cache[template_id]
            
            to_remove = [d for d, tid in self._lookup_table.items() if tid == template_id]
            for domain in to_remove:
                del self._lookup_table[domain]
            if to_remove:
                self._save_lookup_table(self._lookup_table)
            
            logger.info(f"✅ Deleted template: {template_id}")
            return True
        except Exception as e:
            logger.error(f"Failed to delete template: {e}")
            return False

    def get_template(self, template_id: str) -> Optional[dict]:
        """Get a bank template by ID."""
        return self._bank_prompt_cache.get(template_id)

    def get_all_templates(self) -> Dict[str, dict]:
        """Get all bank templates."""
        return self._bank_prompt_cache.copy()
    
    def get_fallback_prompt(self) -> Optional[str]:
        """Get the fallback prompt."""
        return self._fallback_prompt
    
    def set_fallback_prompt(self, prompt_text: str) -> bool:
        """Update the fallback prompt."""
        if not self._is_valid_fallback_template(prompt_text):
            logger.error("❌ Refusing to save invalid fallback prompt")
            return False
        try:
            self._save_fallback_prompt(prompt_text)
            logger.info(f"✅ Updated fallback prompt")
            return True
        except Exception as e:
            logger.error(f"Failed to update fallback prompt: {e}")
            return False

    def get_stats(self) -> dict:
        """Get statistics about the prompt manager."""
        return {
            "lookup_size": len(self._lookup_table),
            "template_cache_size": len(self._bank_prompt_cache),
            "categories_count": len(self.get_categories()),
            "has_fallback": bool(self._fallback_prompt),
            "fallback_chars": len(self._fallback_prompt) if self._fallback_prompt else 0,
            "fallback_lines": len(self._fallback_prompt.splitlines()) if self._fallback_prompt else 0,
            "config_dir": str(self.config_dir),
        }

    def reload(self):
        """Reload all data from disk."""
        self._load_all_data()
        logger.info("🔄 Reloaded all prompt data")


# ─── SINGLETON ──────────────────────────────────────────────────────────────

_prompt_manager = None


def _resolve_encryption_key() -> bytes:
    """The single key for every config/*.enc file: ENCRYPTION_KEY from the vault
    (environment as a fallback). Fails loudly when it is missing - generating a
    throwaway key would make existing .enc files unreadable and new ones
    unrecoverable after a restart."""
    try:
        from utils.secrets_vault import get_secret
    except ImportError:
        def get_secret(name, default=None):
            return os.getenv(name, default)

    key_str = get_secret('ENCRYPTION_KEY')
    if not key_str:
        raise RuntimeError(
            "ENCRYPTION_KEY not found in the vault or environment. "
            "Run: python -m utils.secrets_vault setup"
        )
    logger.info("🔑 Using ENCRYPTION_KEY from vault/environment")
    return key_str.encode()


def get_prompt_manager(config_dir: str = "config", encryption_key: bytes = None) -> PromptManager:
    """Get or create the global PromptManager instance."""
    global _prompt_manager
    
    if _prompt_manager is None:
        if encryption_key is None:
            encryption_key = _resolve_encryption_key()

        _prompt_manager = PromptManager(
            config_dir=config_dir,
            encryption_key=encryption_key
        )
    
    return _prompt_manager


# ─── INITIALIZATION HELPER ──────────────────────────────────────────────

def init_prompt_manager(config_dir: str = "config", encryption_key: bytes = None):
    """Initialize the prompt manager with default encrypted data."""
    if encryption_key is None:
        encryption_key = _resolve_encryption_key()

    manager = get_prompt_manager(config_dir, encryption_key)
    stats = manager.get_stats()
    
    if stats['template_cache_size'] == 0:
        logger.info("📝 Creating default templates...")
        
        default_templates = {
            "100": {
                "name": "TD Bank",
                "targets": ["amount", "vendor", "date", "card_last4"],
                "guardrail": "Verify amount is positive"
            },
            "200": {
                "name": "Chase Bank",
                "targets": ["amount", "vendor", "date", "card_last4"],
                "guardrail": "Validate transaction date"
            },
            "300": {
                "name": "American Express",
                "targets": ["amount", "vendor", "date", "card_last4"],
                "guardrail": "Check for fraud indicators"
            }
        }
        
        for template_id, template_data in default_templates.items():
            manager.add_template(template_id, template_data)
        
    return manager