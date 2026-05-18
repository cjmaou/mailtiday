# test_settings.py - Test your settings

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))

# new — change to this everywhere
from config.settings import get_settings
settings = get_settings()

def test_settings():
    """Test all settings are loaded correctly"""
    settings = Settings()
    
    print("=" * 50)
    print("SETTINGS VERIFICATION")
    print("=" * 50)
    
    print(f"\n📡 LLM Settings:")
    print(f"  Host: {settings.llm_host}")
    print(f"  Port: {settings.llm_port}")
    print(f"  Model: {settings.llm_model}")
    print(f"  URL: {settings.llm_url}")
    print(f"  Timeout: {settings.llm_timeout}s")
    print(f"  Max Retries: {settings.llm_max_retries}")
    
    print(f"\n📁 Paths:")
    print(f"  Notes Input: {settings.notes_input_dir}")
    print(f"  Notes Output: {settings.notes_output_dir}")
    print(f"  Receipts Dir: {settings.receipts_dir}")
    print(f"  Expenses CSV: {settings.expenses_csv}")
    
    print(f"\n🤖 Telegram:")
    print(f"  Token: {'✅ Configured' if settings.telegram_token else '❌ Not configured'}")
    
    print(f"\n📧 Gmail:")
    print(f"  Credentials: {settings.gmail_credentials}")
    print(f"  Token: {settings.gmail_token}")
    
    print("\n" + "=" * 50)
    
    # Verify directories exist
    from pathlib import Path
    print("\n📂 Directory Verification:")
    for name, path in [
        ("Notes Input", settings.notes_input_dir),
        ("Notes Output", settings.notes_output_dir),
        ("Receipts", settings.receipts_dir),
        ("Expenses CSV parent", str(Path(settings.expenses_csv).parent))
    ]:
        p = Path(path)
        if p.exists():
            print(f"  ✅ {name}: {path}")
        else:
            print(f"  ❌ {name}: {path} (missing)")

if __name__ == "__main__":
    test_settings()