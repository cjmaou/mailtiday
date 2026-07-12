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
        # Special files that are NOT templates
        special_files = {"categories.enc", "lookup.enc", "fallback.enc", "categories.yaml", "prompt_new.txt"}
        
        # Look for all .enc files in config_dir
        enc_files = list(self.config_dir.glob("*.enc"))
        
        for enc_path in enc_files:
            # Skip special files
            if enc_path.name in special_files:
                continue
            
            template_id = enc_path.stem  # e.g., "100" from "100.enc"
            decrypted = self._decrypt_file(enc_path)
            if decrypted:
                try:
                    template_data = json.loads(decrypted)
                    self._bank_prompt_cache[template_id] = template_data
                    logger.debug(f"💾 Cached bank template: {template_id} ({template_data.get('name', 'Unknown')})")
                except Exception as e:
                    logger.error(f"Failed to parse template {enc_path.name}: {e}")
    
    def _is_valid_fallback_template(self, text: Optional[str]) -> bool:
        """Guard against fallback.enc accidentally holding a JSON rules/catalog
        entry instead of a natural-language prompt (e.g. a stray bank-template
        dict) - if that gets loaded verbatim it gets sent to the LLM as the
        prompt, which produces garbage classifications (the model just echoes
        the JSON structure back).

        Note: this template does NOT need to contain {sender}/{subject}/{body}
        placeholders - those are optional (see _fill_template_placeholders,
        which only substitutes them if present). The actual email content is
        appended separately downstream in classify.py's context_data, so a
        static rules/instructions document with no placeholders at all is
        completely valid here.
        """
        if not text or not text.strip():
            return False

        # Reject anything that parses as JSON with catalog-shaped keys - that's
        # config data, not a prompt.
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
                pass  # not JSON, fine - templates are plain text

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
                        f"keeps working, but {resolved_path} is NOT being overwritten. "
                        "Fix it with: manager.set_fallback_prompt(<correct natural-language template>)"
                    )
                    self._fallback_prompt = self._get_default_fallback()
                    return
            else:
                # File exists but couldn't be decrypted - almost always means the
                # encryption key changed (e.g. ENCRYPTION_KEY not set in .env, so a
                # new random key was generated this run) rather than the file being
                # genuinely absent. DO NOT overwrite it: that would silently and
                # permanently destroy whatever real prompt is encrypted inside it,
                # every single time the key doesn't match. Use the default in
                # memory only, and make noise about it.
                logger.error(
                    f"❌ {resolved_path} EXISTS but failed to decrypt - this almost always "
                    "means the encryption key used to read it doesn't match the key it "
                    "was written with (e.g. ENCRYPTION_KEY/PROMPT_ENCRYPTION_KEY is not "
                    "set in .env, so a new random key is generated on every restart). "
                    f"Refusing to overwrite {resolved_path} - your real prompt may still be "
                    "recoverable if you find the correct key. Using the built-in default "
                    "in memory for now so classification keeps working."
                )
                self._fallback_prompt = self._get_default_fallback()
                return
        
        # fallback.enc genuinely doesn't exist yet - safe to create the default.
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

Return JSON with: category, confidence, reason, amount, vendor, date, card_last4.

From: {sender}
Subject: {subject}
Body: {body}
"""

    def _extract_domain(self, email_address: str) -> str:
        """Extract domain from email address."""
        match = re.search(r"@([\w.-]+)", email_address.lower())
        if not match:
            raise ValueError(f"Malformed sender address: {email_address}")
        return match.group(1)

    def _get_bank_template(self, template_id: str) -> dict:
        """Get a bank template (from memory cache)."""
        if template_id not in self._bank_prompt_cache:
            raise KeyError(f"Bank template '{template_id}' not found in cache")
        return self._bank_prompt_cache[template_id]

    # ─── PUBLIC METHODS ──────────────────────────────────────────────────

    def compose_prompt(self, sender_email: str, email_body: str, subject: str = "") -> dict:
        """Compose prompt using bank template or fallback."""
        # 1. Try bank-specific prompt
        try:
            domain = self._extract_domain(sender_email)
            template_id = self._lookup_table.get(domain)
            
            if template_id:
                template = self._get_bank_template(template_id)
                system_prompt, user_prompt = self._build_bank_prompt(template, domain, email_body)
                logger.info(f"🏦 Using bank template: {template.get('name', template_id)}")
                return {
                    "system": system_prompt,
                    "user": user_prompt,
                    "source": "bank",
                    "bank_name": template.get('name', template_id),
                    "template_id": template_id
                }
        except Exception as e:
            logger.warning(f"Bank prompt failed: {e}")
        
        # 2. Use fallback prompt
        logger.info(f"📝 Using fallback prompt")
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
            f"Always extract: amount, vendor, date, card_last4"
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
            .replace("{sender}", sender)
            .replace("{subject}", subject)
            .replace("{body}", body)
        )

    def _build_fallback_prompt(self, sender: str, subject: str, body: str) -> tuple:
        """Build prompts from fallback template."""
        template = self._fallback_prompt or self._get_default_fallback()
        if not self._is_valid_fallback_template(template):
            logger.error(
                "❌ In-memory fallback prompt is invalid at build time - "
                "using built-in default instead to avoid sending garbage to the LLM."
            )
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
            # Encrypt and save directly in config_dir
            template_path = self.config_dir / f"{template_id}.enc"
            json_data = json.dumps(template_data, indent=2)
            self._encrypt_file(template_path, json_data)
            
            # Update cache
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
            
            # Remove from cache
            if template_id in self._bank_prompt_cache:
                del self._bank_prompt_cache[template_id]
            
            # Remove any mappings that use this template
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
            logger.error("❌ Refusing to save invalid fallback prompt (see validation error above)")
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


def get_prompt_manager(config_dir: str = "config", encryption_key: bytes = None) -> PromptManager:
    """Get or create the global PromptManager instance."""
    global _prompt_manager
    
    if _prompt_manager is None:
        # Get encryption key
        if encryption_key is None:
            try:
                from utils.secrets_vault import get_secret
            except ImportError:
                def get_secret(name, default=None):
                    return os.getenv(name, default)

            key_str = get_secret('ENCRYPTION_KEY')
            if key_str:
                encryption_key = key_str.encode()
                logger.info("🔑 Using ENCRYPTION_KEY from vault/environment")
            else:
                key_str = get_secret('PROMPT_ENCRYPTION_KEY')
                if key_str:
                    encryption_key = key_str.encode()
                    logger.info("🔑 Using PROMPT_ENCRYPTION_KEY from vault/environment")
                else:
                    from cryptography.fernet import Fernet
                    encryption_key = Fernet.generate_key()
                    logger.warning("⚠️ No encryption key found in vault or .env - using a freshly generated key")
                    logger.warning(
                        "   This key is NOT persisted anywhere. Every restart will generate a "
                        "new one, and fallback.enc/categories.enc/etc encrypted under a previous "
                        "key will fail to decrypt (see _load_fallback_prompt's handling of that "
                        "case). Run `python -m utils.secrets_vault setup` to store a permanent key."
                    )
        
        _prompt_manager = PromptManager(
            config_dir=config_dir,
            encryption_key=encryption_key
        )
    
    return _prompt_manager


# ─── INITIALIZATION HELPER ──────────────────────────────────────────────

def init_prompt_manager(config_dir: str = "config", encryption_key: bytes = None):
    """Initialize the prompt manager with default encrypted data."""
    if encryption_key is None:
        try:
            from utils.secrets_vault import get_secret
        except ImportError:
            def get_secret(name, default=None):
                return os.getenv(name, default)

        key_str = get_secret('ENCRYPTION_KEY')
        if key_str:
            encryption_key = key_str.encode()
        else:
            key_str = get_secret('PROMPT_ENCRYPTION_KEY')
            if key_str:
                encryption_key = key_str.encode()
            else:
                from cryptography.fernet import Fernet
                encryption_key = Fernet.generate_key()
                logger.warning("⚠️ Using generated encryption key (not persisted - see get_prompt_manager)")
    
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
        
        logger.info(f"✅ Created {len(default_templates)} default templates")
        logger.info(f"   To add mappings: manager.add_mapping('chase.com', '200')")
    
    logger.info(f"\n📁 Configuration directory: {manager.config_dir}")
    logger.info(f"   - categories.enc: {stats['categories_count']} categories")
    logger.info(f"   - lookup.enc: {stats['lookup_size']} domain mappings")
    logger.info(f"   - templates: {stats['template_cache_size']} bank templates")
    logger.info(f"   - fallback.enc: {'✅' if stats['has_fallback'] else '❌'}")
    if stats['has_fallback']:
        logger.info(f"      📊 {stats['fallback_chars']} chars, {stats['fallback_lines']} lines")
    
    return manager