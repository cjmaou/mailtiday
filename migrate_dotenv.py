#!/usr/bin/env python3
"""
migrate_dotenv.py — Replace all load_dotenv() call sites with
                    `from utils.env_loader import load_project_env`
                    and update all .env string references to config.env.

Usage:
    python migrate_dotenv.py           # dry-run (shows diffs, no changes)
    python migrate_dotenv.py --apply   # execute for real
"""
from __future__ import annotations

import argparse
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

# ── Constants ─────────────────────────────────────────────────────────────────
PROJECT_ROOT  = Path(__file__).resolve().parent
BACKUP_SUFFIX = f".bak_{datetime.now().strftime('%Y%m%d_%H%M%S')}"

# ── Replacement building blocks ───────────────────────────────────────────────

# Side-effect import (for files that just called load_dotenv() at module level)
SIDE_EFFECT_IMPORT = "from utils.env_loader import load_project_env  # noqa: F401\n"

# Active import (for files that call load_project_env() explicitly in a function)
ACTIVE_IMPORT = "from utils.env_loader import load_project_env\n"

# For gmail/settings.py which also needs ENV_FILE_PATH
SETTINGS_IMPORT = "from utils.env_loader import load_project_env, ENV_FILE_PATH\n"

# For scripts/encrypt_category.py
ENCRYPT_IMPORT = "from utils.env_loader import load_project_env, ENV_FILE_PATH\n"


# ── Per-file patch specification ──────────────────────────────────────────────

@dataclass
class Patch:
    """One atomic search-and-replace operation on a file."""
    description: str
    old: str        # exact string to find (multiline-safe)
    new: str        # replacement string


@dataclass
class FileMigration:
    path: Path
    patches: list[Patch] = field(default_factory=list)


def build_migrations() -> list[FileMigration]:
    r = PROJECT_ROOT
    return [

        # ── run_ui.py ─────────────────────────────────────────────────────────
        FileMigration(r / "run_ui.py", [
            Patch(
                "Replace load_dotenv import + call",
                old="from dotenv import load_dotenv\nload_dotenv()",
                new="from utils.env_loader import load_project_env  # noqa: F401",
            ),
        ]),

        # ── scripts/prompt_load.py ────────────────────────────────────────────
        FileMigration(r / "scripts/prompt_load.py", [
            Patch(
                "Replace load_dotenv import + comment + call",
                old=(
                    "from dotenv import load_dotenv\n"
                    "# Load .env (still used for base system configurations, but not credentials)\n"
                    "load_dotenv()"
                ),
                new="from utils.env_loader import load_project_env  # noqa: F401",
            ),
        ]),

        # ── scripts/encrypt_category.py ───────────────────────────────────────
        FileMigration(r / "scripts/encrypt_category.py", [
            Patch(
                "Replace try/except load_dotenv block",
                old=(
                    "try:\n"
                    "    from dotenv import load_dotenv\n"
                    "    env_path = project_root / \".env\"\n"
                    "    if env_path.exists():\n"
                    "        load_dotenv(env_path)\n"
                    "        print(f\"✅ Loaded .env from {env_path}\")\n"
                    "    else:\n"
                    "        print(f\"⚠️  .env not found at {env_path}\")\n"
                    "except ImportError:\n"
                    "    print(\"⚠️  Warning: python-dotenv not installed. Skipping .env loading.\")"
                ),
                new=(
                    "from utils.env_loader import load_project_env, ENV_FILE_PATH\n"
                    "_loaded_path = load_project_env()\n"
                    "if _loaded_path:\n"
                    "    print(f\"✅ Loaded config.env from {_loaded_path}\")\n"
                    "else:\n"
                    "    print(f\"⚠️  config.env not found at {ENV_FILE_PATH}\")"
                ),
            ),
            Patch(
                "String literal: .env key source",
                old="3. ENCRYPTION_KEY environment variable (.env)",
                new="3. ENCRYPTION_KEY environment variable (config.env)",
            ),
            Patch(
                "String literal: Using ENCRYPTION_KEY from .env",
                old='print("🔑 Using ENCRYPTION_KEY from environment variable (.env)")',
                new='print("🔑 Using ENCRYPTION_KEY from environment variable (config.env)")',
            ),
            Patch(
                "String literal: Put ENCRYPTION_KEY in .env",
                old='print("     • Put ENCRYPTION_KEY=<fernet-key> in your .env, or")',
                new='print("     • Put ENCRYPTION_KEY=<fernet-key> in your config.env, or")',
            ),
            Patch(
                "String literal: supplying --key or ENCRYPTION_KEY in .env",
                old="\"You can still proceed by supplying --key or ENCRYPTION_KEY in .env.\")",
                new="\"You can still proceed by supplying --key or ENCRYPTION_KEY in config.env.\")",
            ),
        ]),

        # ── gmail/imap_client.py ──────────────────────────────────────────────
        FileMigration(r / "gmail/imap_client.py", [
            Patch(
                "Replace load_dotenv import + call",
                old="from dotenv import load_dotenv\n\nload_dotenv()",
                new="from utils.env_loader import load_project_env  # noqa: F401",
            ),
            Patch(
                "String literal: reading from .env/environment",
                old="reading {name} from .env/environment instead of the OS vault",
                new="reading {name} from config.env/environment instead of the OS vault",
            ),
            Patch(
                "String literal: not set in .env",
                old='"⚠️ GMAIL_EMAIL or GMAIL_APP_PASSWORD not set in .env"',
                new='"⚠️ GMAIL_EMAIL or GMAIL_APP_PASSWORD not set in config.env"',
            ),
            Patch(
                "String literal: configured in .env",
                old="f\"⚠️ {len(emails)} Gmail account(s) configured in .env, but your current \"",
                new="f\"⚠️ {len(emails)} Gmail account(s) configured in config.env, but your current \"",
            ),
            Patch(
                "Docstring: comma-separated accounts from .env",
                old="\"\"\"Parse one or more comma-separated Gmail accounts from .env.",
                new="\"\"\"Parse one or more comma-separated Gmail accounts from config.env.",
            ),
            Patch(
                "Docstring: keeping first N in .env order",
                old="dropped with a warning, keeping the first N in .env order.",
                new="dropped with a warning, keeping the first N in config.env order.",
            ),
            Patch(
                "Docstring: ignoring N accounts in .env order",
                old="{max_accounts} account(s) in .env order; ignoring",
                new="{max_accounts} account(s) in config.env order; ignoring",
            ),
        ]),

        # ── gmail/cache_sender.py ─────────────────────────────────────────────
        FileMigration(r / "gmail/cache_sender.py", [
            Patch(
                "Replace load_dotenv import + call",
                old="from dotenv import load_dotenv\n\nload_dotenv()",
                new="from utils.env_loader import load_project_env  # noqa: F401",
            ),
        ]),

        # ── gmail/cache_pattern.py ────────────────────────────────────────────
        FileMigration(r / "gmail/cache_pattern.py", [
            Patch(
                "Replace load_dotenv import + call",
                old="from dotenv import load_dotenv\n\nload_dotenv()",
                new="from utils.env_loader import load_project_env  # noqa: F401",
            ),
        ]),

        # ── gmail/prompt_secure.py ────────────────────────────────────────────
        FileMigration(r / "gmail/prompt_secure.py", [
            Patch(
                "Replace load_dotenv import + call",
                old="from dotenv import load_dotenv\n\nload_dotenv()",
                new="from utils.env_loader import load_project_env  # noqa: F401",
            ),
        ]),

        # ── gmail/prompt_manager.py ───────────────────────────────────────────
        FileMigration(r / "gmail/prompt_manager.py", [
            Patch(
                "Replace load_dotenv import + comment + call",
                old=(
                    "from dotenv import load_dotenv\n"
                    "# Load .env file\n"
                    "load_dotenv()"
                ),
                new="from utils.env_loader import load_project_env  # noqa: F401",
            ),
            Patch(
                "String literal: No encryption key found in vault or .env",
                old='"⚠️ No encryption key found in vault or .env - using a freshly generated key"',
                new='"⚠️ No encryption key found in vault or config.env - using a freshly generated key"',
            ),
        ]),

        # ── gmail/prompt_loader.py ────────────────────────────────────────────
        FileMigration(r / "gmail/prompt_loader.py", [
            Patch(
                "Replace load_dotenv import",
                old="from dotenv import load_dotenv",
                new="from utils.env_loader import load_project_env  # noqa: F401",
            ),
            Patch(
                "Path: parent / '.env'",
                old="env_file = parent / '.env'",
                new="env_file = parent / 'config.env'",
            ),
            Patch(
                "Comment: Check if .env exists",
                old="# Check if .env exists (might be decrypted version)",
                new="# Check if config.env exists (might be decrypted version)",
            ),
            Patch(
                "Print: Associated .env file",
                old='print(f"\\n📄 Associated .env file: {env_path}")',
                new='print(f"\\n📄 Associated config.env file: {env_path}")',
            ),
            Patch(
                "Print: No associated .env file found",
                old='print("\\n📄 No associated .env file found")',
                new='print("\\n📄 No associated config.env file found")',
            ),
            Patch(
                "Comment: Load from .env if exists",
                old="# Load from .env if exists (decrypted content)",
                new="# Load from config.env if exists (decrypted content)",
            ),
            Patch(
                "Print: SYSTEM PROMPT from .env",
                old='print("\\n📋 SYSTEM PROMPT (from .env / decrypted):")',
                new='print("\\n📋 SYSTEM PROMPT (from config.env / decrypted):")',
            ),
            Patch(
                "Print: EXAMPLES from .env",
                old='print("\\n\\n📚 EXAMPLES (from .env / decrypted):")',
                new='print("\\n\\n📚 EXAMPLES (from config.env / decrypted):")',
            ),
            Patch(
                "Print: EXAMPLES .env parse error",
                old='print("\\n\\n📚 EXAMPLES (using default - .env parse error):")',
                new='print("\\n\\n📚 EXAMPLES (using default - config.env parse error):")',
            ),
            Patch(
                "Comment: No .env found",
                old="# No .env found, print defaults",
                new="# No config.env found, print defaults",
            ),
            Patch(
                "load_dotenv(env_path) call",
                old="load_dotenv(env_path)",
                new="load_project_env()",
            ),
        ]),

        # ── gmail/settings.py ─────────────────────────────────────────────────
        FileMigration(r / "gmail/settings.py", [
            Patch(
                "Module docstring: Load from .env file",
                old='"""Settings - Load from .env file and Secure Vault."""',
                new='"""Settings - Load from config.env file and Secure Vault."""',
            ),
            Patch(
                "Replace load_dotenv import",
                old="from dotenv import load_dotenv",
                new="from utils.env_loader import load_project_env, ENV_FILE_PATH",
            ),
            Patch(
                "Pydantic env_file= .env",
                old='        env_file=".env",',
                new="        env_file=str(ENV_FILE_PATH),",
            ),
            Patch(
                "Comment: First ingest standard .env variables",
                old="        # 1. First ingest standard .env variables",
                new="        # 1. First ingest config.env variables",
            ),
            Patch(
                "Replace load_dotenv() call in function",
                old="        load_dotenv()",
                new="        load_project_env()",
            ),
        ]),

        # ── gmail/category_config.py ──────────────────────────────────────────
        FileMigration(r / "gmail/category_config.py", [
            Patch(
                "Replace try/except load_dotenv block",
                old=(
                    "                from dotenv import load_dotenv\n"
                    "\n"
                    "                load_dotenv()"
                ),
                new="                from utils.env_loader import load_project_env\n"
                    "                load_project_env()",
            ),
        ]),

        # ── service/core.py ───────────────────────────────────────────────────
        FileMigration(r / "service/core.py", [
            Patch(
                "Replace load_dotenv import",
                old="from dotenv import load_dotenv",
                new="from utils.env_loader import load_project_env",
            ),
            Patch(
                "Replace load_dotenv() call",
                old="        load_dotenv()",
                new="        load_project_env()",
            ),
        ]),

        # ── migrate_never_read_categories.py ──────────────────────────────────
        FileMigration(r / "migrate_never_read_categories.py", [
            Patch(
                "Replace try/except load_dotenv block",
                old=(
                    "        from dotenv import load_dotenv\n"
                    "        load_dotenv()"
                ),
                new=(
                    "        from utils.env_loader import load_project_env\n"
                    "        load_project_env()"
                ),
            ),
            Patch(
                "Module docstring: from .env",
                old="from the secrets vault / environment / .env.",
                new="from the secrets vault / environment / config.env.",
            ),
            Patch(
                "sys.exit: vault, environment or .env",
                old='"ERROR: no ENCRYPTION_KEY / PROMPT_ENCRYPTION_KEY found (vault, environment or .env)."',
                new='"ERROR: no ENCRYPTION_KEY / PROMPT_ENCRYPTION_KEY found (vault, environment or config.env)."',
            ),
        ]),

        # ── tests/test_enhanced_agent.py ──────────────────────────────────────
        FileMigration(r / "tests/test_enhanced_agent.py", [
            Patch(
                "Replace load_dotenv import",
                old="from dotenv import load_dotenv",
                new="from utils.env_loader import load_project_env",
            ),
            Patch(
                "Replace explicit .env path load",
                old=(
                    "    # Load environment - look for .env in parent directory\n"
                    "    env_path = Path(__file__).parent.parent / '.env'\n"
                    "    load_dotenv(env_path)"
                ),
                new=(
                    "    # Load environment from config.env in project root\n"
                    "    load_project_env(force=True)"
                ),
            ),
        ]),

        # ── tests/test_llm_resp.py ────────────────────────────────────────────
        FileMigration(r / "tests/test_llm_resp.py", [
            Patch(
                "Replace try/except load_dotenv block",
                old=(
                    "                from dotenv import load_dotenv\n"
                    "                load_dotenv()"
                ),
                new=(
                    "                from utils.env_loader import load_project_env\n"
                    "                load_project_env()"
                ),
            ),
            Patch(
                "Comment: Settings from .env",
                old='print("✅ Settings from .env")',
                new='print("✅ Settings from config.env")',
            ),
            Patch(
                "Print: Make sure .env is configured",
                old='print("   - Make sure .env is configured")',
                new='print("   - Make sure config.env is configured")',
            ),
        ]),

        # ── tests/clean_conf.py ───────────────────────────────────────────────
        FileMigration(r / "tests/clean_conf.py", [
            Patch(
                "env_path string literal",
                old='    env_path = ".env"',
                new='    env_path = "config.env"',
            ),
            Patch(
                "Print: Removed from .env",
                old='        print("✅ Removed LLM_CONTEXT_LENGTH from .env")',
                new='        print("✅ Removed LLM_CONTEXT_LENGTH from config.env")',
            ),
        ]),

        # ── utils/secrets_vault.py ────────────────────────────────────────────
        FileMigration(r / "utils/secrets_vault.py", [
            Patch(
                "Comment: of a plaintext .env file",
                old="# of a plaintext .env file:",
                new="# of a plaintext config.env file:",
            ),
            Patch(
                "Warning: loaded from .env/environment",
                old="f\"⚠️ {name} loaded from .env/environment, not the OS vault. \"",
                new="f\"⚠️ {name} loaded from config.env/environment, not the OS vault. \"",
            ),
            Patch(
                "Print: remove from .env file",
                old='print("You can now remove these values from your .env file.")',
                new='print("You can now remove these values from your config.env file.")',
            ),
        ]),

        # ── utils/privacy.py ──────────────────────────────────────────────────
        FileMigration(r / "utils/privacy.py", [
            Patch(
                "Comment: from environment variables (.env)",
                old="# Load the custom mask name from environment variables (.env)",
                new="# Load the custom mask name from environment variables (config.env)",
            ),
            Patch(
                "Comment: Dynamically mask custom name loaded from .env",
                old="# ✅ Dynamically mask custom name loaded from .env (case-insensitive)",
                new="# ✅ Dynamically mask custom name loaded from config.env (case-insensitive)",
            ),
        ]),

        # ── gmail/gmail_agent.py ──────────────────────────────────────────────
        FileMigration(r / "gmail/gmail_agent.py", [
            Patch(
                "Comment: .env-driven via",
                old="# Receipts drop folder — read from Settings (.env-driven via",
                new="# Receipts drop folder — read from Settings (config.env-driven via",
            ),
            Patch(
                "String: Set AI_AGENT_DATA_DIR in .env",
                old='"Set AI_AGENT_DATA_DIR in .env to control this explicitly."',
                new='"Set AI_AGENT_DATA_DIR in config.env to control this explicitly."',
            ),
        ]),

        # ── gmail/cache_manager.py ────────────────────────────────────────────
        FileMigration(r / "gmail/cache_manager.py", [
            Patch(
                "Module comment: settings.py and .env",
                old="Uses settings from settings.py and .env",
                new="Uses settings from settings.py and config.env",
            ),
        ]),

        # ── ui/ui_server.py ───────────────────────────────────────────────────
        FileMigration(r / "ui/ui_server.py", [
            Patch(
                "Module comment: from .env via settings.py",
                old="All configuration comes from .env via settings.py",
                new="All configuration comes from config.env via settings.py",
            ),
        ]),

        # ── env_template.txt ──────────────────────────────────────────────────
        FileMigration(r / "env_template.txt", [
            Patch(
                "Telegram token comment",
                old="# Set this in your environment variables or .env file",
                new="# Set this in your environment variables or config.env file",
            ),
            Patch(
                "Malformed USER_ID line",
                old="TELEGRAM_USER_ID=your_telegram_user_id.env file  # Set this in your environment variables or .env file",
                new="TELEGRAM_USER_ID=your_telegram_user_id           # Set this in your environment variables or config.env file",
            ),
            Patch(
                "Section comment: .env (optional overrides)",
                old="# .env  (optional overrides)",
                new="# config.env  (optional overrides)",
            ),
            Patch(
                "Section comment: .env - IMAP IDLE Configuration",
                old="# .env - IMAP IDLE Configuration",
                new="# config.env - IMAP IDLE Configuration",
            ),
        ]),

        # ── docs/readme-agent.txt ─────────────────────────────────────────────
        FileMigration(r / "docs/readme-agent.txt", [
            Patch(
                "Doc: .env - Configuration with encryption key",
                old="- `.env` - Configuration with encryption key",
                new="- `config.env` - Configuration with encryption key",
            ),
        ]),

        # ── .gitignore ────────────────────────────────────────────────────────
        FileMigration(r / ".gitignore", [
            Patch(
                "Replace ##.env entry",
                old="##.env",
                new="config.env\n*.env\n!config.env.template",
            ),
        ]),

    ]


# ── Engine ────────────────────────────────────────────────────────────────────

def apply_migration(migration: FileMigration, *, apply: bool) -> tuple[int, int]:
    """
    Apply all patches to a single file.
    Returns (patches_applied, patches_missed).
    """
    if not migration.path.exists():
        print(f"  ⏭️  SKIP  {migration.path.relative_to(PROJECT_ROOT)}  (file not found)")
        return 0, 0

    original = migration.path.read_text(encoding="utf-8")
    content  = original
    applied  = 0
    missed   = 0

    for patch in migration.patches:
        if patch.old in content:
            content = content.replace(patch.old, patch.new, 1)
            applied += 1
            print(f"  ✅  {patch.description}")
        else:
            missed += 1
            print(f"  ⚠️  NOT FOUND  {patch.description}")

    if content != original:
        if apply:
            backup = migration.path.with_suffix(migration.path.suffix + BACKUP_SUFFIX)
            shutil.copy2(migration.path, backup)
            migration.path.write_text(content, encoding="utf-8")
            print(f"  💾  Written  (backup → {backup.name})")
        else:
            _print_diff(original, content, migration.path)

    return applied, missed


def _print_diff(old: str, new: str, path: Path) -> None:
    """Print a compact unified diff for dry-run mode."""
    import difflib
    old_lines = old.splitlines(keepends=True)
    new_lines = new.splitlines(keepends=True)
    diff = list(difflib.unified_diff(
        old_lines, new_lines,
        fromfile=f"a/{path.name}",
        tofile=f"b/{path.name}",
        n=2,
    ))
    if diff:
        print("  " + "  ".join(diff[:60]))  # cap at 60 lines per file


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Migrate all load_dotenv() call sites to utils.env_loader."
    )
    parser.add_argument(
        "--apply", action="store_true",
        help="Apply changes to disk (default: dry-run only)",
    )
    args = parser.parse_args()
    apply = args.apply

    print("=" * 65)
    print("🔄  DOTENV → ENV_LOADER MIGRATION")
    print(f"    Mode : {'APPLY ⚡' if apply else 'DRY-RUN 🔍  (pass --apply to execute)'}")
    print(f"    Root : {PROJECT_ROOT}")
    print("=" * 65)

    migrations   = build_migrations()
    total_ok     = 0
    total_missed = 0

    for migration in migrations:
        rel = migration.path.relative_to(PROJECT_ROOT)
        print(f"\n📄  {rel}")
        ok, missed = apply_migration(migration, apply=apply)
        total_ok     += ok
        total_missed += missed

    print("\n" + "=" * 65)
    print(f"✅  Patches applied : {total_ok}")
    if total_missed:
        print(f"⚠️   Not found      : {total_missed}  ← already patched, or line changed")
    print()
    if apply:
        print(f"💾  All changes written.  Backups carry suffix: {BACKUP_SUFFIX}")
        print("    Next: create utils/env_loader.py if not already done.")
    else:
        print("    Re-run with --apply when ready.")
    print("=" * 65)


if __name__ == "__main__":
    main()