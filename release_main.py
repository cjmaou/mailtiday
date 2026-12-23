from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib
import json
import os
import tempfile
from http.client import HTTPException
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

from utils.resource_bundle import install_resource_bundle, validate_resource_directory
from utils.runtime_paths import resolve_data_dir, resolve_env_file
from utils.runtime_mode import application_executable, enforce_release_logging
from utils.file_lock import profile_file_lock


def configure_runtime(*, install: bool = False) -> Path:
    enforce_release_logging()
    from utils.profile_lifecycle import ensure_profile_access
    ensure_profile_access(resolve_data_dir())
    config_path = resolve_env_file(resolve_data_dir()).resolve()
    if install and not config_path.exists():
        config_path.parent.mkdir(parents=True, exist_ok=True)
        template = Path(__file__).resolve().parent / ".env.example"
        contents = template.read_text(encoding="utf-8")
        with config_path.open("x", encoding="utf-8") as output:
            output.write(contents)
    os.environ["GMAIL_AGENT_CONFIG_FILE"] = str(config_path)
    from utils.env_loader import load_project_env
    load_project_env(force=True)
    data_dir = resolve_data_dir()
    ensure_profile_access(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    os.environ["GMAIL_AGENT_DATA_DIR"] = str(data_dir)
    if os.getenv("GMAIL_LICENSE_FILE"):
        os.environ["GMAIL_LICENSE_FILE"] = str(Path(os.environ["GMAIL_LICENSE_FILE"]).expanduser().resolve())
    os.environ.setdefault("LLM_BACKEND", "local")
    if "__compiled__" in globals():
        os.environ["GMAIL_AGENT_COMPILED"] = "1"
    return data_dir


def stage_prompts(data_dir: Path) -> None:
    target = data_dir / "config"
    target.mkdir(parents=True, exist_ok=True)
    bundle = Path(__file__).resolve().parent / "resources.bundle"
    if os.getenv("GMAIL_AGENT_COMPILED") != "1":
        if bundle.is_file():
            install_resource_bundle(bundle, target, only_missing=True, require_complete=True)
        return
    with profile_file_lock(data_dir / "resource-install.lock"):
        with bundle.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        marker = data_dir / ".embedded-resources.sha256"
        if marker.is_file() and marker.read_text(encoding="ascii").strip() == digest:
            validate_release_resources(data_dir)
            return
        backup_dir = data_dir / "resource-backups" / uuid.uuid4().hex
        install_resource_bundle(bundle, target, require_complete=True, backup_dir=backup_dir)
        validate_release_resources(data_dir)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="ascii", dir=data_dir, delete=False) as output:
                temporary = Path(output.name)
                output.write(digest + "\n")
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, marker)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def validate_release_resources(data_dir: Path) -> None:
    try:
        validate_resource_directory(data_dir / "config")
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"Invalid prompt resources; install a complete signed resource bundle: {exc}") from exc


def license_destination(data_dir: Path) -> Path:
    configured = os.getenv("GMAIL_LICENSE_FILE")
    return Path(configured).expanduser().resolve() if configured else data_dir / "pro.lic"


def install_license_file(source: Path, data_dir: Path) -> Path:
    from utils.license import load_license

    source = source.expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"License file not found: {source}")
    license_ = load_license(source)
    if not license_.licensed:
        raise ValueError(f"Pro license is invalid for this build: {license_.reason}")

    destination = license_destination(data_dir)
    if source == destination:
        return destination

    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as output:
            temporary_path = Path(output.name)
            with source.open("rb") as input_file:
                shutil.copyfileobj(input_file, output)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(temporary_path, 0o600)
        os.replace(temporary_path, destination)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return destination


def setup_license(data_dir: Path) -> None:
    from utils.license import load_license
    existing = load_license(data_dir=data_dir)
    if existing.licensed:
        print(f"A valid license is already installed ({existing.display_name}).")
    else:
        print("The 30-day Trial starts on first launch. To install Pro later, run:")
        print("mailtiday --install-license /path/to/pro.lic")
    if sys.platform == "win32":
        print(r"To start MailTiday later, run .\mailtiday.exe from the extracted folder.")
    elif sys.platform == "darwin":
        print("To start MailTiday later, run ./mailtiday from the extracted folder.")
    else:
        print("To start MailTiday later, run: mailtiday")


def main() -> None:
    parser = argparse.ArgumentParser(description="MailTiday - local AI email assistant")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--setup", action="store_true", help="Configure the credential vault")
    mode.add_argument("--full-wipe", type=Path, metavar="PROFILE",
                      help="Permanently remove a recognized idle profile after exact-path confirmation")
    mode.add_argument("--connect-gmail", nargs="?", const="", metavar="EMAIL",
                      help="Connect/reconnect one Gmail account (Google browser sign-in by default)")
    mode.add_argument("--connect-imap", metavar="EMAIL",
                      help="Connect/reconnect a standard IMAP mailbox using secure settings")
    mode.add_argument("--connect-outlook", metavar="EMAIL",
                      help="Connect/reconnect a personal Outlook.com mailbox with Microsoft sign-in")
    mode.add_argument("--catalog-profile", choices=("legacy", "core", "canada", "us", "canada-us"),
                      help="Select experimental regional guidance for future scans after restart")
    parser.add_argument("--gmail-auth", choices=("oauth", "app_password"),
                        help="Explicit connection method for --connect-gmail")
    mode.add_argument("--install", action="store_true",
                      help="Initialize user data/config, download a missing model, verify inference and set up the vault")
    mode.add_argument("--setup-license", action="store_true",
                      help="Show Trial and Pro license setup information")
    mode.add_argument("--install-license", type=Path, metavar="FILE",
                      help="Validate and install a received signed license file")
    mode.add_argument("--verify-model", action="store_true", help="Check the configured GGUF and run real inference")
    mode.add_argument("--check-updates", action="store_true", help="Check for updates and deliver pending notifications")
    parser.add_argument("--update-data-dir", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--update-license-file", type=Path, help=argparse.SUPPRESS)
    mode.add_argument("--smoke-test", action="store_true", help="Check packaged dependencies without credentials")
    mode.add_argument("--verify-google-oauth", choices=("enabled", "disabled"), help=argparse.SUPPRESS)
    mode.add_argument("--verify-embedded-resources", action="store_true", help=argparse.SUPPRESS)
    mode.add_argument("--mcp-server", action="store_true", help=argparse.SUPPRESS)
    mode.add_argument("--install-resource-bundle", type=Path, metavar="FILE",
                      help="Install signature-verified plaintext prompt resources")
    args, remaining = parser.parse_known_args()
    if args.gmail_auth and args.connect_gmail is None:
        parser.error("--gmail-auth requires --connect-gmail")
    if (args.update_data_dir or args.update_license_file) and not args.check_updates:
        parser.error("Update task paths require --check-updates")
    if remaining and not args.mcp_server:
        parser.error("unrecognized arguments: " + " ".join(remaining))
    if args.verify_embedded_resources:
        from utils.runtime_mode import is_compiled_release
        if not is_compiled_release():
            parser.exit(1, "Resource verification requires a compiled release.\n")
        try:
            with tempfile.TemporaryDirectory(prefix="mailtiday-verify-resources-") as directory:
                install_resource_bundle(
                    Path(__file__).resolve().parent / "resources.bundle", Path(directory), require_complete=True,
                )
        except (OSError, ValueError) as exc:
            parser.exit(1, f"Invalid embedded resources: {exc}\n")
        return
    if args.verify_google_oauth:
        from gmail import _embedded_oauth
        from gmail.account_auth import AccountAuthError, load_client_config
        from utils.runtime_mode import is_compiled_release
        if not is_compiled_release():
            parser.exit(1, "Google OAuth verification requires a compiled release.\n")
        if (_embedded_oauth.CLIENT_CONFIG is not None) != (args.verify_google_oauth == "enabled"):
            parser.exit(1, "Embedded Google OAuth configuration does not match the expected release mode.\n")
        if _embedded_oauth.CLIENT_CONFIG is not None:
            try:
                client = load_client_config()
            except AccountAuthError as exc:
                parser.exit(1, f"Invalid embedded Google OAuth configuration: {exc}\n")
            if not client["installed"].get("client_secret"):
                parser.exit(1, "Embedded Google OAuth client_secret is missing.\n")
        return
    if args.full_wipe is not None:
        from utils.profile_lifecycle import ProfileError, confirm_full_wipe
        try:
            confirm_full_wipe(args.full_wipe)
        except (ProfileError, OSError, RuntimeError) as exc:
            parser.exit(1, f"Full wipe refused or incomplete: {exc}\n")
        return
    if args.update_data_dir:
        os.environ["GMAIL_AGENT_DATA_DIR"] = str(args.update_data_dir.expanduser().resolve())
    if args.update_license_file:
        os.environ["GMAIL_LICENSE_FILE"] = str(args.update_license_file.expanduser().resolve())
    data_dir = configure_runtime(install=args.install or args.setup_license or args.install_license is not None)
    if args.check_updates:
        from utils.update_check import check_updates
        check_updates()
        return
    if args.connect_gmail is not None:
        from gmail.account_auth import AccountAuthError, setup_account
        try:
            setup_account(args.connect_gmail or None, args.gmail_auth)
        except (AccountAuthError, OSError, EOFError) as exc:
            parser.exit(1, f"Gmail connection failed: {exc}\n")
        except KeyboardInterrupt:
            parser.exit(130, "Gmail connection canceled; existing configuration is unchanged.\n")
        return
    if args.connect_imap is not None:
        from providers.imap.setup import setup_account
        from utils.credential_store import AccountAuthError
        try:
            setup_account(args.connect_imap)
        except (AccountAuthError, OSError, EOFError) as exc:
            parser.exit(1, f"IMAP connection failed: {exc}\n")
        except KeyboardInterrupt:
            parser.exit(130, "IMAP connection canceled; existing configuration is unchanged.\n")
        return
    if args.connect_outlook is not None:
        from providers.outlook.setup import setup_account
        from utils.credential_store import AccountAuthError
        try:
            setup_account(args.connect_outlook)
        except (AccountAuthError, OSError, EOFError) as exc:
            parser.exit(1, f"Outlook connection failed: {exc}\n")
        except KeyboardInterrupt:
            parser.exit(130, "Outlook connection canceled; existing configuration is unchanged.\n")
        return
    if args.setup_license:
        setup_license(data_dir)
        return
    if args.install_license is not None:
        try:
            installed = install_license_file(args.install_license, data_dir)
        except (OSError, ValueError) as exc:
            parser.exit(1, f"License installation failed: {exc}\n")
        print(f"Installed license: {installed}")
        return
    if args.catalog_profile:
        from gmail.prompt_manager import PromptManager
        from gmail.regional_catalog import save_profile
        try:
            stage_prompts(data_dir)
            manager = PromptManager(str(data_dir / "config"), profile=args.catalog_profile)
            save_profile(args.catalog_profile, data_dir)
        except (OSError, ValueError, RuntimeError) as exc:
            parser.exit(1, f"Catalog profile was not changed: {exc}\n")
        print(f"Catalog profile set to {args.catalog_profile}. Restart all running MailTiday processes.")
        if args.catalog_profile != "legacy":
            print("Regional profiles are experimental; unlisted banks use generic receipt extraction.")
            if not manager.get_stats()["lookup_size"]:
                print("No bank templates are enabled for this profile; all banks use generic extraction.")
        return
    if args.install or args.verify_model:
        from utils.model_setup import ensure_model, verify_model
        try:
            if args.install:
                for name in ("data", "cache", "logs", "llm"):
                    (data_dir / name).mkdir(parents=True, exist_ok=True)
                stage_prompts(data_dir)
            ensure_model(data_dir, download=args.install)
            print(json.dumps(verify_model(data_dir)))
        except (OSError, HTTPException, ValueError, RuntimeError) as exc:
            parser.exit(1, f"Model setup failed: {exc}\n")
        if args.install:
            from utils.secrets_vault import VaultError, setup_vault
            try:
                setup_vault(install=True)
            except VaultError as exc:
                parser.exit(1, f"Credential setup failed: {exc}\n")
            if sys.platform == "win32" and "__compiled__" in globals():
                from utils.update_check import register_windows_user_task
                import pywintypes
                task_args = ["--check-updates", "--update-data-dir", str(data_dir)]
                if os.getenv("GMAIL_LICENSE_FILE"):
                    task_args.extend(["--update-license-file", os.environ["GMAIL_LICENSE_FILE"]])
                try:
                    register_windows_user_task(application_executable(), subprocess.list2cmdline(task_args))
                except (ImportError, OSError, RuntimeError, pywintypes.com_error) as exc:
                    parser.exit(1, f"Could not register the update notification task: {exc}\n")
            print(f"Installation complete. User data: {data_dir}")
        return
    if args.smoke_test:
        for module in ("llama_cpp", "keyring", "keyrings.alt.file", "imapclient", "telegram", "mcp",
                       "google_auth_oauthlib.flow", "google.auth.transport.requests", "msal",
                       "providers.imap.client", "providers.outlook.client"):
            importlib.import_module(module)
        from utils.license import _legacy_pro_public_key_hexes, _public_key_hex
        try:
            pro_key = bytes.fromhex(_public_key_hex())
            legacy_keys = tuple(bytes.fromhex(key) for key in _legacy_pro_public_key_hexes())
        except ValueError as exc:
            raise RuntimeError("Valid Pro verification keys must be included") from exc
        if len(pro_key) != 32 or any(len(key) != 32 for key in legacy_keys):
            raise RuntimeError("Valid Pro verification keys must be included")
        print(json.dumps({
            "status": "ok", "backend": "local",
            "resource_bundle": "signed plaintext",
        }))
        return
    if args.install_resource_bundle:
        backup_dir = data_dir / "resource-backups" / uuid.uuid4().hex
        with profile_file_lock(data_dir / "resource-install.lock"):
            version, installed = install_resource_bundle(
                args.install_resource_bundle, data_dir / "config",
                require_complete=True, backup_dir=backup_dir,
            )
        print(f"Installed resource bundle {version}: {', '.join(installed) or 'no changes'}")
        if backup_dir.exists():
            print(f"Previous resources backed up to {backup_dir}")
        return
    stage_prompts(data_dir)
    if os.getenv("GMAIL_AGENT_COMPILED") == "1" and not args.setup:
        validate_release_resources(data_dir)
        from utils.license import get_license
        with contextlib.redirect_stdout(sys.stderr) if args.mcp_server else contextlib.nullcontext():
            license_ = get_license()
        if args.mcp_server and not license_.processing_allowed:
            parser.exit(1, f"No valid license entitlement: {license_.reason}\n")
        if not args.mcp_server:
            print(f"License: {license_.display_name}")
            if not license_.processing_allowed:
                print(f"Processing unavailable: {license_.reason}")
            if license_.local_trial:
                print(f"Trial: {license_.trial_days_remaining} day(s) remaining; ends {license_.trial_ends_utc}")
    os.chdir(data_dir)
    if args.setup:
        from utils.secrets_vault import VaultError, setup_vault
        try:
            setup_vault()
        except VaultError as exc:
            parser.exit(1, f"Credential setup failed: {exc}\n")
    elif args.mcp_server:
        from mcp_servers.gmail_server import main as server_main
        server_main(remaining)
    else:
        from main import main as agent_main
        agent_main()


if __name__ == "__main__":
    main()