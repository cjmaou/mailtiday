from __future__ import annotations
# scripts/prompt_update.py
"""
Manually update encrypted prompts and examples.
Usage: python scripts/prompt_update.py [--prompt-file PATH] [--examples-file PATH]
"""

import sys
import json
import logging
import argparse
from pathlib import Path
from datetime import datetime

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from ai_agent.gmail.prompt_secure_cache import PromptSecureCache

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def main():
    parser = argparse.ArgumentParser(description="Update encrypted prompts")
    parser.add_argument("--prompt-file", help="Path to prompt text file")
    parser.add_argument("--examples-file", help="Path to examples JSON file")
    parser.add_argument("--version", default="3.0", help="Version string")
    parser.add_argument("--interactive", action="store_true", help="Interactive mode")
    
    args = parser.parse_args()
    
    cache = PromptSecureCache()
    
    # Interactive mode
    if args.interactive:
        logger.info("🔧 Interactive prompt update mode")
        print("\n" + "=" * 60)
        print("ENTER PROMPT CONTENT (Ctrl+D or Ctrl+Z to finish):")
        print("=" * 60)
        
        lines = []
        try:
            while True:
                line = input()
                lines.append(line)
        except EOFError:
            pass
        
        prompt_content = "\n".join(lines)
        
        if prompt_content.strip():
            cache.load_prompts({
                "system_prompt": prompt_content,
                "version": args.version,
                "last_updated": datetime.now().isoformat()
            })
            logger.info("✅ Prompts updated interactively")
        else:
            logger.error("No prompt content provided")
            sys.exit(1)
        
        print(f"   Version: {cache.get_version()}")
        print(f"   Last Updated: {cache.get_last_updated()}")
        return
    
    # File-based mode
    if args.prompt_file:
        prompt_path = Path(args.prompt_file)
        if not prompt_path.exists():
            logger.error(f"Prompt file not found: {prompt_path}")
            sys.exit(1)
        
        with open(prompt_path, 'r', encoding='utf-8') as f:
            prompt_content = f.read()
        
        cache.load_prompts({
            "system_prompt": prompt_content,
            "version": args.version,
            "last_updated": datetime.now().isoformat()
        })
        logger.info(f"✅ Prompt updated from: {prompt_path}")
    
    if args.examples_file:
        examples_path = Path(args.examples_file)
        if not examples_path.exists():
            logger.error(f"Examples file not found: {examples_path}")
            sys.exit(1)
        
        with open(examples_path, 'r', encoding='utf-8') as f:
            examples = json.load(f)
        
        cache._save_examples({
            "examples": examples,
            "last_updated": datetime.now().isoformat(),
            "count": len(examples)
        })
        logger.info(f"✅ Examples updated from: {examples_path}")
    
    if not args.prompt_file and not args.examples_file and not args.interactive:
        logger.warning("No updates provided. Use --prompt-file, --examples-file, or --interactive")
        sys.exit(1)
    
    # Show stats
    logger.info(f"   Version: {cache.get_version()}")
    logger.info(f"   Last Updated: {cache.get_last_updated()}")


if __name__ == "__main__":
    main()