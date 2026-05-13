import os

def verify_structure():
    # 1. Define required directories
    required_dirs = ["agents", "config", "utils", "tests", "data", "logs"]
    
    # 2. Define required core files
    required_files = [
        "main.py",
        "requirements.txt",
        "agents/master_agent.py",
        "agents/gmail_agent.py",
        "agents/notes_agent.py",
        "agents/expenses_agent.py",
        "agents/telegram_agent.py",
        "config/settings.py",
        "utils/llm_utils.py",
        "utils/file_utils.py",
        "utils/email_utils.py"
    ]

    # 3. Define critical external files (like credentials)
    external_files = ["credentials.json"]

    print("Verifying AI Agent Project Structure...")
    print("=" * 50)

    # Check Directories
    for d in required_dirs:
        if os.path.isdir(d):
            print(f"✅ {d}/ exists")
        else:
            print(f"❌ {d}/ MISSING (Run 'mkdir {d}' to fix)")

    print("\nCore Files:")
    for file_path in required_files:
        if os.path.exists(file_path):
            print(f"  ✅ {file_path}")
        else:
            print(f"  ❌ {file_path} MISSING")

    print("\nExternal Assets:")
    for ext_file in external_files:
        if os.path.exists(ext_file):
            print(f"  ✅ {ext_file}")
        else:
            print(f"  ❌ {ext_file} MISSING (Gmail API will fail!)")

    # 4. Check for legacy files that should be cleaned up
    legacy_files = ["agents/EnhancedMasterAgent.py", "replace_master_agent.sh"]
    
    print("\nCleanup Check:")
    has_legacy = False
    for legacy in legacy_files:
        if os.path.exists(legacy):
            print(f"  ⚠️  {legacy} - Found legacy file. Please delete or merge.")
            has_legacy = True
    
    if not has_legacy:
        print("  ✅ No legacy files found. Clean start!")

    print("=" * 50)
    print("Verification complete!")

if __name__ == "__main__":
    verify_structure()