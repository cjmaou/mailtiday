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

# Load .env
load_dotenv()

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

# ✅ Import from gmail.prompt_secure
from gmail.prompt_secure import get_prompt_cache
from gmail.prompt_loader import get_default_prompt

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
    """Save prompt to config/fallback.enc only."""
    try:
        from cryptography.fernet import Fernet
        key_str = os.getenv('ENCRYPTION_KEY')
        
        if not key_str:
            logger.error("❌ ENCRYPTION_KEY not found in .env")
            return False
        
        key = key_str.encode()
        cipher = Fernet(key)
        
        # Save as fallback.enc in config/
        fallback_path = config_dir / "fallback.enc"
        content = prompt_data.get('system_prompt', '')
        encrypted = cipher.encrypt(content.encode('utf-8'))
        
        with open(fallback_path, 'wb') as f:
            f.write(encrypted)
        
        logger.info(f"✅ Saved to: {fallback_path}")
        logger.info(f"   Size: {len(encrypted)} bytes")
        logger.info(f"   Prompt length: {len(content)} characters")
        return True
        
    except Exception as e:
        logger.error(f"❌ Failed to save fallback.enc: {e}")
        return False


def main():
    """Load prompts into encrypted cache."""
    print("=" * 60)
    print("📥 PROMPT LOADER")
    print("=" * 60)
    
    # ✅ Only use config/ directory
    config_dir = project_root / "config"
    prompt_file = config_dir / "prompt_new.txt"
    
    # ✅ Ensure config directory exists
    config_dir.mkdir(parents=True, exist_ok=True)
    
    print(f"📁 Config directory: {config_dir}")
    print(f"📄 Prompt file: {prompt_file}")
    
    if not prompt_file.exists():
        logger.warning(f"⚠️  Prompt file not found: {prompt_file}")
        logger.info("📝 Using default prompt from prompt_loader.py")
        prompt_data = {
            "system_prompt": get_default_prompt(),
            "version": "3.0",
            "last_updated": datetime.now().isoformat()
        }
    else:
        logger.info(f"📝 Loading prompts from: {prompt_file}")
        prompt_data = load_prompts_from_file(prompt_file)
        logger.info(f"   Prompt size: {len(prompt_data['system_prompt'])} characters")
    
    # ✅ Save ONLY to config/fallback.enc (not to home directory)
    if save_to_config(prompt_data, config_dir):
        print("\n" + "=" * 60)
        print("✅ PROMPT LOAD COMPLETE")
        print("=" * 60)
        print(f"\n📁 Prompt saved to: {config_dir / 'fallback.enc'}")
        print(f"📊 Version: {prompt_data.get('version', 'unknown')}")
        print(f"📅 Updated: {prompt_data.get('last_updated', 'unknown')}")
        print(f"📏 Length: {len(prompt_data.get('system_prompt', ''))} characters")
    else:
        logger.error("❌ Failed to save prompt")
        sys.exit(1)


if __name__ == "__main__":
    main()