from __future__ import annotations

import argparse
import contextlib
import importlib
import json
import os
import re
import tempfile
from http.client import HTTPException
from pathlib import Path
import shutil
import sys
import webbrowser
from urllib.parse import quote, urlencode
import uuid

from utils.resource_bundle import install_resource_bundle, validate_resource_directory
from utils.runtime_paths import resolve_data_dir, resolve_env_file
from utils.runtime_mode import enforce_release_logging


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
    if bundle.is_file():
        install_resource_bundle(bundle, target, only_missing=True, require_complete=True)
    if os.getenv("GMAIL_AGENT_COMPILED") == "1":
        validate_release_resources(data_dir)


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
    if not license_.licensed and not license_.trial_valid:
        raise ValueError(f"License is invalid for this build or device: {license_.reason}")

    destination = license_destination(data_dir)
    if license_.edition == "trial" and not os.getenv("GMAIL_LICENSE_FILE"):
        destination = data_dir / "license.lic"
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


def license_request_url(customer_email: str, device_id: str) -> str:
    recipient = os.getenv("LICENSE_REQUEST_EMAIL", "freelicense@cyzm.ca").strip()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", recipient):
        raise ValueError("LICENSE_REQUEST_EMAIL is not a valid email address.")
    body = (
        "Please issue a MailTiday license for this installation.\n\n"
        f"Customer email: {customer_email}\n"
        f"Device ID: {device_id}\n"
    )
    return f"mailto:{recipient}?{urlencode({'subject': 'MailTiday license request', 'body': body}, quote_via=quote)}"


def setup_license(data_dir: Path) -> None:
    from utils.license import LicenseError, current_device_id, load_license, load_free_license

    destination = license_destination(data_dir)
    existing = load_license(data_dir=data_dir)
    if existing.licensed or existing.trial_valid:
        print(f"A valid license is already installed ({existing.display_name}).")
        return
    try:
        load_free_license()
    except LicenseError:
        pass
    else:
        print("Signed Free license is available. The 30-day Pro-feature trial starts when you launch MailTiday.")
        return

    print(f"No valid license found at {destination}.")
    try:
        device_id = current_device_id()
    except LicenseError as exc:
        raise RuntimeError(f"Cannot create a license request: {exc}") from exc

    while True:
        try:
            customer_email = input("Email address for your license request (or Enter to skip): ").strip()
        except EOFError:
            print("No interactive input available. Run --setup-license later to request a license.")
            return
        if not customer_email:
            print("Skipping the license request. Run --setup-license later to request one.")
            return
        if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", customer_email):
            break
        print("Please enter a valid email address.")

    request_url = license_request_url(customer_email, device_id)
    try:
        opened = webbrowser.open(request_url)
    except (OSError, webbrowser.Error) as exc:
        opened = False
        print(f"Could not open an email draft: {exc}")
    if opened:
        print("A license request draft was opened. Review it and press Send in your email app.")
    else:
        recipient = os.getenv("LICENSE_REQUEST_EMAIL", "freelicense@cyzm.ca").strip()
        print(f"Could not open an email app. Send a request to {recipient} with:")
        print(f"Email: {customer_email}")
        print(f"Device ID: {device_id}")

    while True:
        try:
            source_text = input(
                "After downloading the signed license, enter its file path now "
                "(or press Enter to finish installation): "
            ).strip()
        except EOFError:
            source_text = ""
        if not source_text:
            print(f"To install it later, run: mailtiday --install-license /path/to/pro.lic")
            return
        try:
            installed = install_license_file(Path(source_text), data_dir)
        except (OSError, ValueError) as exc:
            print(f"License was not installed: {exc}")
            continue
        print(f"Installed license: {installed}")
        return


def main() -> None:
    parser = argparse.ArgumentParser(description="MailTiday - local AI email assistant")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--setup", action="store_true", help="Configure the credential vault")
    mode.add_argument("--full-wipe", type=Path, metavar="PROFILE",
                      help="Permanently remove a recognized idle profile after exact-path confirmation")
    mode.add_argument("--connect-gmail", nargs="?", const="", metavar="EMAIL",
                      help="Connect/reconnect one Gmail account (Google browser sign-in by default)")
    parser.add_argument("--gmail-auth", choices=("oauth", "app_password"),
                        help="Explicit connection method for --connect-gmail")
    mode.add_argument("--install", action="store_true",
                      help="Initialize user data/config, download a missing model, verify inference and set up the vault")
    mode.add_argument("--setup-license", action="store_true",
                      help="Request a license and install the signed file you receive")
    mode.add_argument("--install-license", type=Path, metavar="FILE",
                      help="Validate and install a received signed license file")
    mode.add_argument("--verify-model", action="store_true", help="Check the configured GGUF and run real inference")
    mode.add_argument("--device-id", action="store_true", help="Show the device ID for requesting a trial")
    mode.add_argument("--smoke-test", action="store_true", help="Check packaged dependencies without credentials")
    mode.add_argument("--mcp-server", action="store_true", help=argparse.SUPPRESS)
    mode.add_argument("--install-resource-bundle", type=Path, metavar="FILE",
                      help="Install signature-verified plaintext prompt resources")
    args, remaining = parser.parse_known_args()
    if args.gmail_auth and args.connect_gmail is None:
        parser.error("--gmail-auth requires --connect-gmail")
    if remaining and not args.mcp_server:
        parser.error("unrecognized arguments: " + " ".join(remaining))
    if args.full_wipe is not None:
        from utils.profile_lifecycle import ProfileError, confirm_full_wipe
        try:
            confirm_full_wipe(args.full_wipe)
        except (ProfileError, OSError, RuntimeError) as exc:
            parser.exit(1, f"Full wipe refused or incomplete: {exc}\n")
        return
    data_dir = configure_runtime(install=args.install or args.setup_license or args.install_license is not None)
    if args.connect_gmail is not None:
        from gmail.account_auth import AccountAuthError, setup_account
        try:
            setup_account(args.connect_gmail or None, args.gmail_auth)
        except (AccountAuthError, OSError, EOFError) as exc:
            parser.exit(1, f"Gmail connection failed: {exc}\n")
        except KeyboardInterrupt:
            parser.exit(130, "Gmail connection canceled; existing configuration is unchanged.\n")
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
                setup_vault()
            except VaultError as exc:
                parser.exit(1, f"Credential setup failed: {exc}\n")
            print(f"Installation complete. User data: {data_dir}")
        return
    if args.device_id:
        from utils.license import LicenseError, current_device_id
        try:
            print(current_device_id())
        except LicenseError as exc:
            parser.exit(1, f"Cannot determine device ID: {exc}\n")
        return
    if args.smoke_test:
        for module in ("llama_cpp", "keyring", "keyrings.alt.file", "imapclient", "telegram", "mcp",
                       "google_auth_oauthlib.flow", "google.auth.transport.requests"):
            importlib.import_module(module)
        from utils.license import _free_public_key_hex, _legacy_pro_public_key_hexes, _public_key_hex
        try:
            pro_key = bytes.fromhex(_public_key_hex())
            free_key = bytes.fromhex(_free_public_key_hex())
            legacy_keys = tuple(bytes.fromhex(key) for key in _legacy_pro_public_key_hexes())
        except ValueError as exc:
            raise RuntimeError("Valid Free and Pro Ed25519 verification keys must be included") from exc
        if (len(pro_key) != 32 or len(free_key) != 32
                or any(len(key) != 32 for key in legacy_keys)
                or free_key in (pro_key, *legacy_keys)):
            raise RuntimeError("Distinct Free and Pro Ed25519 verification keys must be included")
        if "__compiled__" in globals():
            from utils.license import load_free_license
            from gmail.account_auth import load_client_config
            load_free_license()
            load_client_config()
        print(json.dumps({
            "status": "ok", "backend": "local",
            "resource_bundle": "signed plaintext",
        }))
        return
    if args.install_resource_bundle:
        backup_dir = data_dir / "resource-backups" / uuid.uuid4().hex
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
        from utils.license import LicenseError, get_license, load_free_license
        try:
            load_free_license()
        except LicenseError as exc:
            parser.exit(1, f"Bundled Free license validation failed: {exc}\n")
        with contextlib.redirect_stdout(sys.stderr) if args.mcp_server else contextlib.nullcontext():
            license_ = get_license()
        if not license_.processing_allowed:
            parser.exit(1, f"No valid license entitlement: {license_.reason}\n")
        if not args.mcp_server:
            print(f"License: {license_.display_name}")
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