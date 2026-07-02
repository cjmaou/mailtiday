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
sys.path.insert(0, str(Path(__file__).parent.parent))

# ✅ FIX: Import from prompt_secure (not prompt_secure_cache)
from gmail.prompt_secure import get_prompt_cache
from gmail.prompt_loader import get_default_prompt

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def load_prompts_from_file(prompt_file_path: str) -> dict:
    """Load prompts from a text file."""
    with open(prompt_file_path, 'r', encoding='utf-8') as f:
        content = f.read()
    
    return {
        "system_prompt": content,
        "version": "3.0",
        "last_updated": datetime.now().isoformat()
    }


def main():
    """Load prompts into encrypted cache."""
    print("=" * 60)
    print("📥 PROMPT LOADER")
    print("=" * 60)
    
    # Path to the prompt file
    prompt_file = Path(__file__).parent.parent / "gmail" / "prompt_new.txt"
    
    if not prompt_file.exists():
        logger.warning(f"Prompt file not found: {prompt_file}")
        logger.info("Using default prompt from prompt_loader.py")
        prompt_data = {
            "system_prompt": get_default_prompt(),
            "version": "3.0",
            "last_updated": datetime.now().isoformat()
        }
    else:
        logger.info(f"Loading prompts from: {prompt_file}")
        prompt_data = load_prompts_from_file(prompt_file)
    
    # ✅ Use get_prompt_cache
    cache = get_prompt_cache()
    cache.load_prompts(prompt_data)
    
    loaded = cache.get_prompt()
    if loaded:
        logger.info("✅ Prompts loaded successfully")
        logger.info(f"   Location: {cache.cache_file}")
        logger.info(f"   Version: {cache.get_version()}")
        logger.info(f"   Last Updated: {cache.get_last_updated()}")
        logger.info(f"   Prompt Length: {len(loaded)} characters")
    else:
        logger.error("❌ Failed to load prompts")
        sys.exit(1)


if __name__ == "__main__":
    main()