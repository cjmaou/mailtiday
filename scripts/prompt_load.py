from __future__ import annotations
# scripts/prompt_load.py
"""
Load new prompts into encrypted cache.
Usage: python scripts/prompt_load.py
"""

import os
import sys
import json
import logging
from pathlib import Path
from datetime import datetime
from dotenv import load_dotenv

# Load .env (still used for base system configurations, but not credentials)
load_dotenv()

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

# ✅ Import from gmail.prompt_secure and the local secrets_vault helper
from gmail.prompt_secure import get_prompt_cache

# Dynamically resolve import names from utils/secrets_vault.py
try:
    from utils.secrets_vault import SecretsVault as Vault
except ImportError:
    try:
        from utils.secrets_vault import Vault
    except ImportError:
        try:
            from utils.secrets_vault import get_secret
            class Vault:
                def get(self, key: str) -> str:
                    return get_secret(key)
        except ImportError:
            raise ImportError(
                "❌ Could not import SecretsVault, Vault, or get_secret from utils.secrets_vault"
            )

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def load_prompts_from_file(prompt_file_path: Path) -> dict:
    """Load prompts from a text file."""
    if not prompt_file_path.exists():
        raise FileNotFoundError(f"Prompt file not found: {prompt_file_path}")
    
    with open(prompt_file_path, 'r', encoding='utf-8') as f:
        content = f.read()
    
    return {
        "system_prompt": content,
        "version": "3.0",
        "last_updated": datetime.now().isoformat()
    }


def save_to_config(prompt_data: dict, config_dir: Path) -> bool:
    """Save prompt to config/fallback.enc using key retrieved from Secrets Vault."""
    try:
        from cryptography.fernet import Fernet
        
        # Instantiate the vault client
        vault = Vault()
        
        # Resilient secret extraction logic matching standard dict or client method designs
        key_str = None
        if hasattr(vault, "get"):
            key_str = vault.get("ENCRYPTION_KEY")
        elif hasattr(vault, "get_secret"):
            key_str = vault.get_secret("ENCRYPTION_KEY")
        else:
            try:
                key_str = vault["ENCRYPTION_KEY"]
            except Exception:
                pass
        
        if not key_str:
            logger.error("❌ Encryption key not found in secrets vault.")
            return False
            
        # Ensure the key is in bytes format
        key_bytes = key_str.encode() if isinstance(key_str, str) else key_str
        fernet = Fernet(key_bytes)
        
        raw_data = json.dumps(prompt_data).encode('utf-8')
        encrypted_data = fernet.encrypt(raw_data)
        
        fallback_file = config_dir / "fallback.enc"
        with open(fallback_file, 'wb') as f:
            f.write(encrypted_data)
            
        return True
    except Exception as e:
        logger.error(f"❌ Failed to encrypt and save prompts: {e}")
        return False


def main():
    # ✅ Only use config/ directory
    config_dir = project_root / "config"
    prompt_file = config_dir / "prompt_new.txt"
    
    # ✅ Ensure config directory exists
    config_dir.mkdir(parents=True, exist_ok=True)
    
    print(f"📁 Config directory: {config_dir}")
    print(f"📄 Prompt file: {prompt_file}")
    
    if not prompt_file.exists():
        logger.error(
            f"❌ Prompt file not found: {prompt_file}. There is no built-in default prompt; "
            "build config/fallback.enc with scripts/encrypt_category.py instead."
        )
        sys.exit(1)
    else:
        logger.info(f"📝 Loading prompts from: {prompt_file}")
        prompt_data = load_prompts_from_file(prompt_file)
        logger.info(f"   Prompt size: {len(prompt_data['system_prompt'])} characters")
    
    # ✅ Save ONLY to config/fallback.enc (not to home directory)
    if save_to_config(prompt_data, config_dir):
        print("\n" + "=" * 60)
        print("    ✅ PROMPT LOAD COMPLETE")
        print("=" * 60)
        print(f"\n📁 Prompt saved to: {config_dir / 'fallback.enc'}")
        print(f"📊 Version: {prompt_data.get('version', 'unknown')}")
        print(f"⏰ Updated: {prompt_data.get('last_updated', 'unknown')}\n")
    else:
        print("\n❌ FAILED TO WRITE PROMPT TO CACHE\n")
        sys.exit(1)


if __name__ == "__main__":
    main()