#!/usr/bin/env python3
from __future__ import annotations
# scripts/encrypt_category.py
"""Initialize encrypted configuration files using ENCRYPTION_KEY from the Vault."""

import os
import sys
import re
import json
import logging
import yaml
import argparse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, List, Optional, Tuple


# ─── PROJECT ROOT ──────────────────────────────────────────────────────
project_root = Path(__file__).resolve().parent.parent

if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

os.chdir(project_root)

print(f"📁 Project root: {project_root}")
print(f"📂 Working directory: {os.getcwd()}")

# ─── DEFAULT CONFIG PATH ───────────────────────────────────────────────
DEFAULT_CONFIG_REL = "secret/categories.yaml"


# ─── LOGGING (mirrors main.py's _configure_logging, simplified) ────────
# Enabling INFO logs makes secrets_vault's "🔐 Loaded N credential(s)"
# diagnostic visible. Without this, logging defaults to WARNING and you
# never see whether the vault blob actually loaded.
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").strip().upper(),
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)


# ─── CRYPTOGRAPHY ──────────────────────────────────────────────────────
try:
    from cryptography.fernet import Fernet
    print("✅ cryptography imported")
except ImportError as e:
    print(f"❌ cryptography not installed: {e}")
    print("   Run: pip install cryptography")
    sys.exit(1)


# ─── DOTENV (loaded BEFORE vault import so vault can pick up env vars) ─
from utils.env_loader import load_project_env, ENV_FILE_PATH
_loaded_path = load_project_env()
if _loaded_path:
    print(f"✅ Loaded config.env from {_loaded_path}")
else:
    print(f"⚠️  config.env not found at {ENV_FILE_PATH}")


# ─── VAULT IMPORT ──────────────────────────────────────────────────────
# utils.secrets_vault.get_secret() returns a plain str (or None), never a
# dict — the vault stores ONE JSON blob under service "gmail_agent" and
# get_secret looks up a single key inside it.
try:
    from utils.secrets_vault import get_secret as _vault_getter
    print("✅ utils.secrets_vault imported successfully")
except ImportError:
    try:
        import utils.secrets_vault as _vault_mod
        for _attr in ("get_secret", "get_vault_secret", "read_secret", "get_key", "get"):
            if hasattr(_vault_mod, _attr):
                _vault_getter = getattr(_vault_mod, _attr)
                break
        else:
            raise AttributeError("No getter found in utils.secrets_vault")
        print("✅ utils.secrets_vault resolved via fallback binding")
    except ImportError as e:
        print(f"❌ Failed to import Vault module: {e}")
        print(f"   Looking for: {project_root / 'utils' / 'secrets_vault.py'}")
        sys.exit(1)


# ─── VAULT UNLOCK (mirrors main.py's get_settings() side effect) ───────
# main.py triggers the OS-vault unlock prompt as a side effect of calling
# get_settings() -> secrets_vault._ensure_usable_backend(). We reproduce
# that here so the password prompt fires BEFORE we ask the user for a
# file path, matching main.py's startup UX.
def unlock_vault_like_main() -> bool:
    """Poke utils.secrets_vault so its lazy backend unlock fires.

    Returns True if the backend is usable afterwards, False otherwise.
    We never call getpass ourselves — the prompt is owned entirely by
    secrets_vault._ensure_usable_backend().
    """
    try:
        import utils.secrets_vault as sv
    except ImportError as e:
        print(f"⚠️  Could not import utils.secrets_vault for unlock: {e}")
        return False

    # 1) Force backend init. On EncryptedKeyring backends (WSL/headless
    #    Linux) this is where the getpass prompt fires.
    if hasattr(sv, "_ensure_usable_backend"):
        try:
            if sv._ensure_usable_backend():
                return True
        except Exception as e:
            print(f"⚠️  Vault backend init raised: {e}")

    # 2) Fallback: call the getter once with a harmless key. This also
    #    forces _load_vault_blob() -> _ensure_usable_backend().
    if _vault_getter is not None:
        try:
            _vault_getter("ENCRYPTION_KEY")
        except Exception:
            pass
        if hasattr(sv, "_ensure_usable_backend"):
            try:
                return bool(sv._ensure_usable_backend())
            except Exception:
                return False

    return False


# ─── VAULT DIAGNOSTICS ─────────────────────────────────────────────────
def _probe_vault_state() -> dict:
    """Return a small diagnostic dict describing the vault state."""
    import importlib
    state = {
        "backend": "unknown",
        "blob_ok": False,
        "blob_keys": [],
        "error": None,
    }

    try:
        vault_mod = importlib.import_module("utils.secrets_vault")
    except Exception as e:
        state["error"] = f"could not import utils.secrets_vault: {e}"
        return state

    if hasattr(vault_mod, "_backend_name"):
        try:
            state["backend"] = vault_mod._backend_name()
        except Exception as e:
            state["backend"] = f"<error: {e}>"

    if hasattr(vault_mod, "_load_vault_blob"):
        try:
            blob = vault_mod._load_vault_blob(force_reload=True) or {}
            state["blob_ok"] = True
            state["blob_keys"] = sorted(blob.keys())
        except Exception as e:
            state["error"] = f"_load_vault_blob failed: {e}"

    return state


# ─── KEY RESOLUTION ────────────────────────────────────────────────────
def resolve_encryption_key(cli_key: str | None) -> str:
    """Resolve ENCRYPTION_KEY from (in order):
        1. --key CLI flag
        2. OS vault via utils.secrets_vault.get_secret("ENCRYPTION_KEY")
        3. ENCRYPTION_KEY environment variable (config.env)
        4. interactive paste
    On failure, prints a precise diagnostic of what's wrong with the vault.
    """

    # 1) CLI override
    if cli_key and cli_key.strip():
        print("🔑 Using ENCRYPTION_KEY from --key CLI argument")
        return cli_key.strip()

    # 2) Vault (already-unlocked backend returns a plain string)
    key_from_vault = None
    if _vault_getter is not None:
        try:
            key_from_vault = _vault_getter("ENCRYPTION_KEY")
        except Exception as e:
            print(f"⚠️  Vault getter raised: {e}")
            key_from_vault = None

    if key_from_vault:
        k = str(key_from_vault).strip()
        if k:
            print(f"🔑 Fetched ENCRYPTION_KEY from OS vault: {k[:6]}...************")
            return k

    # 3) Env var fallback
    env_key = (os.environ.get("ENCRYPTION_KEY") or "").strip()
    if env_key:
        print("🔑 Using ENCRYPTION_KEY from environment variable (config.env)")
        return env_key

    # 4) Diagnose why the vault didn't yield a value
    print("\n❌ ENCRYPTION_KEY could not be resolved from --key, vault, or env.")
    print("   Running vault diagnostics...\n")

    diag = _probe_vault_state()
    print(f"   Backend      : {diag['backend']}")
    print(f"   Blob loaded  : {diag['blob_ok']}")
    print(f"   Blob keys    : {diag['blob_keys'] or '(none)'}")
    if diag["error"]:
        print(f"   Error        : {diag['error']}")

    print("\n   Likely cause and fix:")

    if not diag["blob_ok"]:
        print("   • Vault backend could not be reached at all.")
        print("     → Ensure `keyring` and `keyrings.alt` are installed:")
        print("         pip install keyring keyrings.alt")
        print("     → On headless Linux/SSH/WSL, the EncryptedKeyring backend")
        print("       needs a password prompt to unlock. Re-run this script in")
        print("       an interactive TTY (not via nohup / cron / CI).")
    elif not diag["blob_keys"]:
        print("   • Vault backend is reachable but the credential blob is EMPTY")
        print("     (no `credentials` entry under service 'gmail_agent').")
        print("     → Run the one-time setup:")
        print("         python -m utils.secrets_vault setup")
        print("     → When prompted, supply an ENCRYPTION_KEY, or leave it blank")
        print("       to auto-generate a new Fernet key.")
    elif "ENCRYPTION_KEY" not in diag["blob_keys"]:
        print(f"   • Blob exists with keys {diag['blob_keys']} but is MISSING")
        print("     'ENCRYPTION_KEY'.")
        print("     → Re-run setup to add it:")
        print("         python -m utils.secrets_vault setup")
        print("     → Existing values are preserved; just fill in the")
        print("       ENCRYPTION_KEY field.")
    else:
        print("   • Blob contains ENCRYPTION_KEY but get_secret() returned empty.")
        print("     This usually means the stored value is an empty string.")
        print("     → Re-run setup and paste a valid Fernet key:")
        print("         python -m utils.secrets_vault setup")

    print("\n   Alternative unblock (one-off, no vault write):")
    print("     • Put ENCRYPTION_KEY=<fernet-key> in your config.env, or")
    print("     • Pass it directly: python scripts/encrypt_category.py --key <fernet-key>")
    print('     • Generate one: python -c "from cryptography.fernet import Fernet;'
          ' print(Fernet.generate_key().decode())"')

    # 5) Last-resort interactive paste
    print("\n   Or paste the Fernet key now (Enter to abort):")
    try:
        manual = input("ENCRYPTION_KEY: ").strip()
    except (KeyboardInterrupt, EOFError):
        print("\nOperation cancelled.")
        sys.exit(1)
    if not manual:
        print("❌ No key supplied. Aborting.")
        sys.exit(1)
    return manual


# ─── VALIDATION FUNCTIONS ──────────────────────────────────────────────
def validate_encryption_key(key: bytes) -> bool:
    """Validate that the encryption key is properly formatted."""
    try:
        cipher = Fernet(key)
        test_data = b"test"
        encrypted = cipher.encrypt(test_data)
        decrypted = cipher.decrypt(encrypted)
        return decrypted == test_data
    except Exception as e:
        print(f"   ❌ Invalid encryption key: {e}")
        return False


def count_placeholders(text: str) -> dict:
    """Count placeholders in the prompt text."""
    placeholders = ["{sender}", "{subject}", "{body}"]
    return {p: text.count(p) for p in placeholders}


def count_rules(text: str) -> dict:
    """Count various rules and sections in the prompt."""
    rules = {
        "lines": len(text.splitlines()),
        "characters": len(text),
        "words": len(text.split()),
        "sections": len(re.findall(r'^[A-Z][A-Z\s]+:', text, re.MULTILINE)),
        "bullet_points": len(re.findall(r'^[-*]\s+', text, re.MULTILINE)),
        "json_fields": len(re.findall(r'"\w+":', text)),
        "category_mentions": len(re.findall(r'[A-Z_]+:', text)),
    }
    categories = re.findall(r'^#\s+\d+\.\s+([A-Z_]+)\s*$', text, re.MULTILINE)
    if not categories:
        categories = re.findall(r'-\s*([A-Z_]+):', text)
    rules["categories"] = len(categories)
    rules["numbered_rules"] = len(re.findall(r'\d+\.\s+[A-Z_]+:', text))
    return rules


def validate_file_exists(file_path: Path, description: str) -> bool:
    """Validate that a file exists."""
    if not file_path.exists():
        print(f"   ❌ {description} not found: {file_path}")
        return False
    print(f"   ✅ {description} found: {file_path.name} ({file_path.stat().st_size} bytes)")
    return True


# ─── ENCRYPTION HELPERS ────────────────────────────────────────────────
def encrypt_categories_yaml(cipher, config_dir: Path, categories_yaml_path: Path) -> bool:
    """Encrypt specified categories yaml to categories.enc."""
    categories_enc_path = config_dir / "categories.enc"

    if not categories_yaml_path.exists():
        print(f"\n   ❌ ERROR: categories config not found at: {categories_yaml_path}")
        return False

    try:
        with open(categories_yaml_path, 'r', encoding='utf-8') as f:
            yaml_content = f.read()

        print(f"\n   📝 Found {categories_yaml_path.name}: {len(yaml_content)} chars")

        try:
            data = yaml.safe_load(yaml_content)
            from gmail.category_config import CategoryConfig
            policy = CategoryConfig.__new__(CategoryConfig)
            policy.config = data
            policy.validate()
            num_categories = len(data.get('categories', {})) if isinstance(data, dict) else 0
            print(f"   ✅ Valid YAML with {num_categories} categories")
        except (yaml.YAMLError, ValueError) as e:
            print(f"   ❌ Invalid YAML: {e}")
            return False

        encrypted = cipher.encrypt(yaml_content.encode('utf-8'))
        with open(categories_enc_path, 'wb') as f:
            f.write(encrypted)

        print(f"   ✅ Created categories.enc ({len(encrypted)} bytes)")
        return True
    except Exception as e:
        print(f"\n   ❌ Failed to encrypt categories config: {e}")
        return False


def validate_extraction_guidance(prompt_text: str) -> tuple:
    """Guardrail against layout extraction bugs."""
    if all(f'"{key}"' in prompt_text for key in ("category", "confidence", "reason")) \
            and '"amount"' not in prompt_text:
        return (True, [])
    problems = []
    lower = prompt_text.lower()

    has_date_cue = any(cue in lower for cue in ["transaction date", "posted on", "posted date"]) \
        or ("date:" in lower and "yyyy-mm-dd" in lower)
    if not has_date_cue:
        problems.append("No date-extraction cues found.")

    has_card_cue = any(cue in lower for cue in ["ending in", "card ending", "last 4 digit", "account ending"])
    if not has_card_cue:
        problems.append("No card_last4-extraction cues found.")

    blanket_leave_blank = re.search(r'amount/vendor/date/card_last4[^.]*do not guess', lower)
    if blanket_leave_blank:
        problems.append("Found an unqualified 'amount/vendor/date/card_last4 ... do not guess' instruction.")

    return (len(problems) == 0, problems)


PROMPT_TEMPLATE_ENC = "prompt_template.enc"


def read_prompt_template(cipher, config_dir: Path) -> str:
    """Decrypt config/prompt_template.enc (same Fernet key as categories.enc); no plaintext fallback."""
    path = config_dir / PROMPT_TEMPLATE_ENC
    if not path.exists():
        raise FileNotFoundError(f"{PROMPT_TEMPLATE_ENC} not found at: {path}")
    return cipher.decrypt(path.read_bytes()).decode("utf-8")


def validate_prompt_source(cipher, config_dir: Path) -> bool:
    """Verify and validate prompt_template.enc as the canonical source."""
    try:
        prompt_text = read_prompt_template(cipher, config_dir)
    except Exception as e:
        print(f"\n   ❌ ERROR: cannot read {PROMPT_TEMPLATE_ENC}: {e}")
        return False

    print(f"\n   ✅ Canonical template source found: {PROMPT_TEMPLATE_ENC} ({len(prompt_text)} chars)")

    ok, problems = validate_extraction_guidance(prompt_text)
    if not ok:
        print(f"\n   ❌ ERROR: {PROMPT_TEMPLATE_ENC} is missing required extraction guidance:")
        for p in problems:
            print(f"      - {p}")
        return False

    return True


def encrypt_fallback_prompt(cipher, config_dir: Path, categories_yaml_path: Path) -> bool:
    """Compile structured categories from YAML into prompt_template.enc and encrypt to fallback.enc."""
    fallback_path = config_dir / "fallback.enc"

    if not (config_dir / PROMPT_TEMPLATE_ENC).exists():
        print(f"\n   ❌ ERROR: {PROMPT_TEMPLATE_ENC} not found at: {config_dir / PROMPT_TEMPLATE_ENC}")
        return False

    if not categories_yaml_path.exists():
        print(f"\n   ❌ ERROR: categories config not found at: {categories_yaml_path}")
        return False

    try:
        # 1. Parse categories config
        with open(categories_yaml_path, 'r', encoding='utf-8') as f:
            yaml_content = f.read()
        raw_data = yaml.safe_load(yaml_content) or {}
        categories_map = raw_data.get('categories', raw_data)

        # 2. Build structured Markdown list
        dynamic_categories_block = ""
        counter = 1

        for cat_name, cat_meta in categories_map.items():
            if cat_name == "ANTI_HALLUCINATION_AMOUNTS":
                continue
            if not isinstance(cat_meta, dict):
                # Malformed entry — skip rather than crash
                continue

            desc = cat_meta.get('description', 'No explicit description provided.')
            dynamic_categories_block += f"# {counter}. {cat_name}\n"
            dynamic_categories_block += f"{desc.strip()}\n\n"
            counter += 1

        guidance = raw_data.get("classification_guidance", "")
        if not isinstance(guidance, str):
            raise ValueError("classification_guidance must be text")
        if guidance.strip():
            dynamic_categories_block += "\n## CLASSIFICATION GUIDANCE\n\n" + guidance.strip() + "\n"

        # 3. Read prompt template
        prompt_text = read_prompt_template(cipher, config_dir)

        # 4. Inject compiled category rules
        if "{{CATEGORIES}}" in prompt_text:
            prompt_text = prompt_text.replace("{{CATEGORIES}}", dynamic_categories_block.strip())
            print("   ✅ Dynamic category configurations compiled into prompt text context.")
        else:
            print("   ⚠️  WARNING: {{CATEGORIES}} placeholder tag not found in prompt_template.enc.")

        # 5. Encrypt
        encrypted = cipher.encrypt(prompt_text.encode('utf-8'))
        with open(fallback_path, 'wb') as f:
            f.write(encrypted)

        rule_stats = count_rules(prompt_text)
        print("\n   📊 Compiled Content stats:")
        print(f"      Total Categories Discovered: {rule_stats['categories']}")
        print(f"      Numbered rule markers: {rule_stats['numbered_rules']}")
        print(f"      Lines: {rule_stats['lines']}")
        print(f"   ✅ Created fallback.enc ({len(encrypted)} bytes)")
        return True
    except Exception as e:
        print(f"\n   ❌ Failed to compile and encrypt fallback prompt: {e}")
        return False


BANK_TEMPLATE_IDS = ("100", "200", "300", "400", "500", "600", "700")


def load_bank_template_policy(categories_yaml_path: Path) -> tuple[dict, dict]:
    """Validate YAML-owned extraction profiles and exact sender-domain routing."""
    policy = yaml.safe_load(categories_yaml_path.read_text(encoding="utf-8"))
    if not isinstance(policy, dict):
        raise ValueError("Bank template policy must be a YAML mapping")
    templates = policy.get("bank_templates")
    lookup = policy.get("bank_template_lookup")
    if not isinstance(templates, dict) or set(templates) != set(BANK_TEMPLATE_IDS):
        raise ValueError("bank_templates must define the seven supported resource IDs 100-700")
    if not isinstance(lookup, dict):
        raise ValueError("bank_template_lookup must be a domain-to-template mapping")
    for template_id, template in templates.items():
        if not isinstance(template, dict) or type(template.get("schema_version")) is not int \
                or template["schema_version"] != 1:
            raise ValueError(f"Invalid bank template schema: {template_id}")
        if not isinstance(template.get("enabled"), bool):
            raise ValueError(f"Bank template {template_id} requires boolean enabled")
        if template.get("targets") != ["amount", "vendor", "date", "card_last4"]:
            raise ValueError(f"Bank template {template_id} must extract receipt fields only")
        for field in ("name", "guardrail"):
            if not isinstance(template.get(field), str) or not template[field].strip():
                raise ValueError(f"Bank template {template_id} requires {field}")
    for domain, template_id in lookup.items():
        if not isinstance(domain, str) or domain != domain.lower() or not re.fullmatch(
            r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}", domain
        ):
            raise ValueError(f"Invalid bank sender domain: {domain!r}")
        if not isinstance(template_id, str) or template_id not in templates \
                or not templates[template_id]["enabled"]:
            raise ValueError(f"Bank sender {domain} references an unknown/disabled template")
    return templates, lookup


def create_default_templates(cipher, config_dir: Path, categories_yaml_path: Path) -> bool:
    """Create YAML-owned bank extraction templates directly in config/."""
    print("\n   Creating bank extraction templates...")
    try:
        policy = yaml.safe_load(categories_yaml_path.read_text(encoding="utf-8"))
        receipt_categories = policy["overrides"]["generate_categories"]
        if not isinstance(receipt_categories, list) or not receipt_categories:
            raise ValueError("overrides.generate_categories must be a non-empty list")
        templates, _lookup = load_bank_template_policy(categories_yaml_path)
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
        print(f"   ❌ Cannot load receipt categories from {categories_yaml_path}: {exc}")
        return False

    all_success = True
    for template_id, template_data in templates.items():
        try:
            template_path = config_dir / f"{template_id}.enc"
            template = {**template_data, "categories": receipt_categories}
            json_data = json.dumps(template, indent=2)
            encrypted = cipher.encrypt(json_data.encode('utf-8'))
            with open(template_path, 'wb') as f:
                f.write(encrypted)
            print(f"   ✅ Created {template_id}.enc ({template_data['name']}) - {len(encrypted)} bytes")
        except Exception as e:
            print(f"   ❌ Failed to create {template_id}.enc: {e}")
            all_success = False
    return all_success


def validate_all_encrypted_files(config_dir: Path, cipher: Fernet, targets: list) -> bool:
    """Validate that every built target's output exists and decrypts."""
    print("\n🔍 Validating all encrypted files...")
    all_valid = True

    for target in targets:
        for filename in target.outputs:
            file_path = config_dir / filename
            if not file_path.exists():
                print(f"   ❌ {filename} not found! Required for operation.")
                all_valid = False
                continue
            print(f"   ✅ {filename} exists ({file_path.stat().st_size} bytes)")
            try:
                cipher.decrypt(file_path.read_bytes())
                print(f"      ✅ {filename} can be decrypted")
            except Exception as e:
                print(f"      ❌ {filename} decryption failed: {e}")
                all_valid = False

    return all_valid


PROMPT_TEMPLATE_SOURCES = ("secret/prompt_template.txt", "config/prompt_template.txt")


# ─── TARGET REGISTRY ───────────────────────────────────────────────────
# To encrypt another file, write a build(cipher, ctx) -> bool function and add one Target to
# TARGETS (order matters: later targets may read earlier outputs). For a plain text/YAML/JSON
# source, make_text_target() needs no new function at all.
@dataclass
class BuildContext:
    config_dir: Path
    categories_yaml_path: Path


@dataclass
class Target:
    key: str
    outputs: List[str]
    description: str
    build: Callable[[Any, BuildContext], bool]
    cleanup_globs: List[str] = field(default_factory=list)


def make_text_target(
    key: str,
    output: str,
    sources: Iterable[str],
    description: str,
    validator: Optional[Callable[[str], Tuple[bool, List[str]]]] = None,
    keep_existing: bool = False,
) -> Target:
    """Encrypt the first existing plaintext source to config/<output>.

    keep_existing: when no source is present, accept an already-encrypted output instead of failing.
    """
    def build(cipher, ctx: BuildContext) -> bool:
        sources_t = tuple(sources)
        source = next((project_root / s for s in sources_t if (project_root / s).exists()), None)
        out_path = ctx.config_dir / output
        if source is None:
            if keep_existing and out_path.exists():
                print(f"   ℹ️  No plaintext source; keeping existing {output}")
                return True
            print(f"   ❌ No source found for {output}; looked in: {', '.join(sources_t)}")
            return False
        text = source.read_text(encoding="utf-8")
        if validator:
            ok, problems = validator(text)
            if not ok:
                print(f"   ❌ {source.name} failed validation:")
                for p in problems:
                    print(f"      - {p}")
                return False
        encrypted = cipher.encrypt(text.encode("utf-8"))
        out_path.write_bytes(encrypted)
        print(f"   ✅ Created {output} from {source.relative_to(project_root)} ({len(encrypted)} bytes)")
        return True

    return Target(key=key, outputs=[output], description=description, build=build)


_PROMPT_TEXT_TARGET = make_text_target(
    "prompt_template", PROMPT_TEMPLATE_ENC, PROMPT_TEMPLATE_SOURCES, "",
    validator=validate_extraction_guidance, keep_existing=True,
)


def _build_prompt_template(cipher, ctx: BuildContext) -> bool:
    if not _PROMPT_TEXT_TARGET.build(cipher, ctx):
        return False
    return validate_prompt_source(cipher, ctx.config_dir)


def _build_categories(cipher, ctx: BuildContext) -> bool:
    return encrypt_categories_yaml(cipher, ctx.config_dir, ctx.categories_yaml_path)


def _build_fallback(cipher, ctx: BuildContext) -> bool:
    return encrypt_fallback_prompt(cipher, ctx.config_dir, ctx.categories_yaml_path)


def _build_bank_templates(cipher, ctx: BuildContext) -> bool:
    return create_default_templates(cipher, ctx.config_dir, ctx.categories_yaml_path)


def _build_lookup(cipher, ctx: BuildContext) -> bool:
    try:
        _templates, lookup = load_bank_template_policy(ctx.categories_yaml_path)
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
        print(f"   ❌ Cannot load bank sender routing: {exc}")
        return False
    encrypted = cipher.encrypt(json.dumps(lookup, indent=2).encode("utf-8"))
    (ctx.config_dir / "lookup.enc").write_bytes(encrypted)
    print(f"   ✅ Created lookup.enc ({len(encrypted)} bytes)")
    return True


TARGETS: List[Target] = [
    Target("prompt_template", [PROMPT_TEMPLATE_ENC],
           "LLM prompt template (from plaintext source, or kept if already encrypted)", _build_prompt_template),
    Target("categories", ["categories.enc"], "categories config from YAML", _build_categories),
    Target("fallback", ["fallback.enc"], "prompt template + categories compiled", _build_fallback),
    Target("bank_templates", [f"{tid}.enc" for tid in BANK_TEMPLATE_IDS], "YAML bank extraction templates",
           _build_bank_templates, cleanup_globs=["[0-9]*.enc"]),
    Target("lookup", ["lookup.enc"], "domain -> template lookup", _build_lookup),
]


def select_targets(only: Optional[List[str]]) -> List[Target]:
    """Targets to build, in registry order (so dependencies stay ordered)."""
    if not only:
        return list(TARGETS)
    return [t for t in TARGETS if t.key in only]


# ─── MAIN SETUP ────────────────────────────────────────────────────────
def setup(config_path_str: str, cli_key: str | None = None, only: list | None = None):
    """Initialize encrypted configuration using ENCRYPTION_KEY from CLI/env/vault."""
    print("\n🔐 Initializing encrypted configuration...")

    categories_yaml_path = Path(config_path_str)
    if not categories_yaml_path.is_absolute():
        categories_yaml_path = project_root / categories_yaml_path

    print(f"📄 Input configuration file: {categories_yaml_path}")

    # ── Resolve key (CLI → vault → env → interactive) ──
    key_str = resolve_encryption_key(cli_key)
    if not key_str:
        print("\n❌ ENCRYPTION_KEY was returned empty or missing from Vault storage.")
        sys.exit(1)

    key = key_str.encode()
    print("\n🔍 Validating encryption key structural capability...")
    if not validate_encryption_key(key):
        print("❌ Vault Encryption key failed functionality assertion validation tests.")
        sys.exit(1)
    print("   ✅ Vault Encryption key verified cleanly")

    ctx = BuildContext(config_dir=project_root / "config", categories_yaml_path=categories_yaml_path)
    cipher = Fernet(key)

    selected = select_targets(only)
    ctx.config_dir.mkdir(parents=True, exist_ok=True)

    print("\n🔍 Checking for required source files...")
    if not categories_yaml_path.exists():
        print(f"\n❌ ERROR: categories config not found at: {categories_yaml_path}")
        sys.exit(1)
    print(f"   ✅ categories config found: {categories_yaml_path}")

    if any(target.key in ("bank_templates", "lookup") for target in selected):
        try:
            load_bank_template_policy(categories_yaml_path)
        except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
            print(f"\n❌ Invalid bank template policy; existing resources preserved: {exc}")
            sys.exit(1)

    # Flush only what the selected targets regenerate; other .enc files are left alone.
    for target in selected:
        for pattern in target.cleanup_globs:
            for stale in ctx.config_dir.glob(pattern):
                stale.unlink()

    for target in selected:
        print(f"\n📝 Building {', '.join(target.outputs)} ({target.description})...")
        if not target.build(cipher, ctx):
            print(f"\n❌ Target '{target.key}' failed. Exiting.")
            sys.exit(1)

    if not validate_all_encrypted_files(ctx.config_dir, cipher, selected):
        print("\n❌ VALIDATION FAILED! Discrepancies found in compiled structure.")
        sys.exit(1)

    print("\n" + "=" * 60)
    print("✅ INITIALIZATION SECURED AND COMPILED SUCCESSFULLY")
    print("=" * 60)


# ─── INTERACTIVE PATH PROMPT ───────────────────────────────────────────
def prompt_for_config_path(default_rel: str) -> str:
    """Prompt for the categories YAML path, showing the default."""
    default_abs = (project_root / default_rel).resolve()
    print("\n📄 Enter path to categories YAML configuration file")
    print(f"   Default: {default_rel}")
    print(f"   Resolves to: {default_abs}")
    try:
        raw = input(f"Path [{default_rel}]: ").strip()
    except (KeyboardInterrupt, EOFError):
        print("\nOperation cancelled.")
        sys.exit(0)
    # Strip accidental surrounding quotes
    raw = raw.strip().strip('"').strip("'")
    return raw or default_rel


# ─── ENTRY POINT ───────────────────────────────────────────────────────
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Initialize and encrypt configuration files.")
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help=f"Path to the categories configuration YAML file (default: {DEFAULT_CONFIG_REL})",
    )
    parser.add_argument(
        "--key",
        type=str,
        default=None,
        help="ENCRYPTION_KEY Fernet key (overrides env/vault lookup).",
    )
    parser.add_argument(
        "--only",
        action="append",
        default=None,
        choices=[t.key for t in TARGETS],
        help="Rebuild only this target (repeatable). Default: all targets.",
    )
    args = parser.parse_args()

    # ── Mirror main.py: unlock the OS vault BEFORE prompting for paths ──
    print("\n🔐 Initializing secure vault context (same as main.py startup)...")
    if unlock_vault_like_main():
        print("✅ Vault backend is unlocked and ready.")
    else:
        print("⚠️  Vault backend could not be unlocked. "
              "You can still proceed by supplying --key or ENCRYPTION_KEY in config.env.")

    config_path = args.config or prompt_for_config_path(DEFAULT_CONFIG_REL)

    try:
        setup(config_path, cli_key=args.key, only=args.only)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)