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

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from ai_agent.gmail.prompt_secure_cache import PromptSecureCache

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
    # Path to the prompt file
    prompt_file = Path(__file__).parent.parent / "ai_agent" / "gmail" / "prompt_new.txt"
    
    if not prompt_file.exists():
        logger.warning(f"Prompt file not found: {prompt_file}")
        logger.info("Using default prompt from prompt_loader.py")
        
        from ai_agent.gmail.prompt_loader import get_default_prompt
        prompt_data = {
            "system_prompt": get_default_prompt(),
            "version": "3.0",
            "last_updated": datetime.now().isoformat()
        }
    else:
        logger.info(f"Loading prompts from: {prompt_file}")
        prompt_data = load_prompts_from_file(prompt_file)
    
    cache = PromptSecureCache()
    cache.load_prompts(prompt_data)
    
    loaded = cache.get_prompt()
    if loaded:
        logger.info("✅ Prompts loaded successfully into encrypted cache")
        logger.info(f"   Version: {cache.get_version()}")
        logger.info(f"   Last Updated: {cache.get_last_updated()}")
        logger.info(f"   Cache Path: {cache.cache_file}")
    else:
        logger.error("❌ Failed to load prompts")
        sys.exit(1)


if __name__ == "__main__":
    main()