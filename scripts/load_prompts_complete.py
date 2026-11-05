from __future__ import annotations
# scripts/load_prompts_complete.py
"""
Complete script to load prompts from file with verification.
Usage: python scripts/load_prompts_complete.py [prompt_file.txt]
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

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


def get_prompt_file() -> Path:
    """Get the prompt file path (with fallbacks)."""
    if len(sys.argv) > 1:
        file_path = Path(sys.argv[1])
        if file_path.exists():
            return file_path
    
    default_locations = [
        Path(__file__).parent.parent / "ai_agent" / "gmail" / "prompt_new.txt",
        Path(__file__).parent.parent / "ai_agent" / "gmail" / "prompt.txt",
        Path.cwd() / "prompt_new.txt",
        Path.cwd() / "prompt.txt",
    ]
    
    for loc in default_locations:
        if loc.exists():
            return loc
    
    return None


def load_prompt_from_file(file_path: Path) -> str:
    """Load prompt content from file."""
    logger.info(f"Loading prompt from: {file_path}")
    with open(file_path, 'r', encoding='utf-8') as f:
        return f.read()


def get_examples_file() -> Path:
    """Get the examples file if it exists."""
    default_locations = [
        Path(__file__).parent.parent / "ai_agent" / "gmail" / "prompt_examples.json",
        Path.cwd() / "prompt_examples.json",
    ]
    
    for loc in default_locations:
        if loc.exists():
            return loc
    
    return None


def load_examples_from_file(file_path: Path) -> list:
    """Load examples from JSON file."""
    logger.info(f"Loading examples from: {file_path}")
    with open(file_path, 'r', encoding='utf-8') as f:
        return json.load(f)


def main():
    print("=" * 60)
    print("🔐 PROMPT LOADER - Secure Encrypted Prompts")
    print("=" * 60)
    
    # Get prompt file
    prompt_file = get_prompt_file()
    
    if prompt_file:
        prompt_content = load_prompt_from_file(prompt_file)
        logger.info(f"✅ Prompt loaded ({len(prompt_content)} characters)")
    else:
        logger.error(
            "No prompt file found and there is no built-in default prompt. "
            "Build config/fallback.enc with scripts/encrypt_category.py instead."
        )
        sys.exit(1)
    
    # Check for examples file
    examples_file = get_examples_file()
    examples_data = None
    
    if examples_file:
        try:
            examples_data = load_examples_from_file(examples_file)
            logger.info(f"✅ Examples loaded ({len(examples_data)} examples)")
        except Exception as e:
            logger.warning(f"Failed to load examples: {e}")
    
    # Initialize cache
    cache = PromptSecureCache()
    
    # Load prompts
    prompt_data = {
        "system_prompt": prompt_content,
        "version": "3.0",
        "last_updated": datetime.now().isoformat()
    }
    
    cache.load_prompts(prompt_data)
    logger.info("✅ Prompts saved to encrypted cache")
    
    # Load examples if available
    if examples_data:
        cache._save_examples({
            "examples": examples_data,
            "last_updated": datetime.now().isoformat(),
            "count": len(examples_data)
        })
        logger.info(f"✅ Examples saved to encrypted cache ({len(examples_data)} examples)")
    
    # Verify
    print("\n" + "=" * 60)
    print("📊 VERIFICATION")
    print("=" * 60)
    
    stats = cache.get_stats()
    print(f"Version:        {stats['version']}")
    print(f"Last Updated:   {stats['last_updated']}")
    print(f"Prompt Length:  {stats['prompt_length']} characters")
    print(f"Examples Count: {stats['examples_count']}")
    print(f"Cache File:     {stats['cache_file']}")
    print(f"Machine ID:     {stats['machine_id']}")
    
    # Verify prompt content
    loaded_prompt = cache.get_prompt()
    if loaded_prompt == prompt_content:
        print("\n✅ VERIFICATION PASSED: Prompt content matches")
    else:
        print("\n❌ VERIFICATION FAILED: Prompt content mismatch")
        sys.exit(1)
    
    print("\n✅ Setup complete! Your prompts are now encrypted and ready to use.")


if __name__ == "__main__":
    main()