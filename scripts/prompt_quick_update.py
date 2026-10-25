from __future__ import annotations
# scripts/prompt_quick_update.py
"""
Quick update prompts from a text file.
Usage: python scripts/prompt_quick_update.py prompt_new.txt
"""

import sys
from pathlib import Path
from datetime import datetime

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from ai_agent.gmail.prompt_secure_cache import PromptSecureCache


def main():
    if len(sys.argv) < 2:
        print("Usage: python prompt_quick_update.py <prompt_file.txt>")
        sys.exit(1)
    
    prompt_file = Path(sys.argv[1])
    if not prompt_file.exists():
        print(f"Error: File not found: {prompt_file}")
        sys.exit(1)
    
    with open(prompt_file, 'r', encoding='utf-8') as f:
        prompt_content = f.read()
    
    cache = PromptSecureCache()
    cache.load_prompts({
        "system_prompt": prompt_content,
        "version": "3.0",
        "last_updated": datetime.now().isoformat()
    })
    
    print(f"✅ Prompts updated from: {prompt_file}")
    print(f"   Version: {cache.get_version()}")
    print(f"   Last Updated: {cache.get_last_updated()}")
    print(f"   Prompt Length: {len(prompt_content)} characters")


if __name__ == "__main__":
    main()