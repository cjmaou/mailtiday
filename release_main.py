from __future__ import annotations

import argparse
import importlib
import json
import os
from http.client import HTTPException
from pathlib import Path
import shutil
import uuid

from cryptography.fernet import Fernet, InvalidToken
from utils.content_key import current_content_key
from utils.resource_bundle import RESOURCE_NAMES, install_resource_bundle
from utils.runtime_paths import resolve_data_dir


def configure_runtime(*, install: bool = False) -> Path:
    config_path = Path(os.getenv(
        "GMAIL_AGENT_CONFIG_FILE", str(resolve_data_dir() / "config.env"),
    )).expanduser().resolve()
    if install and not config_path.exists():
        config_path.parent.mkdir(parents=True, exist_ok=True)
        template = Path(__file__).resolve().parent / "config_env_template.txt"
        contents = template.read_text(encoding="utf-8")
        with config_path.open("x", encoding="utf-8") as output:
            output.write(contents)
    os.environ["GMAIL_AGENT_CONFIG_FILE"] = str(config_path)
    from utils.env_loader import load_project_env
    load_project_env(force=True)
    data_dir = resolve_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    os.environ["GMAIL_AGENT_DATA_DIR"] = str(data_dir)
    if os.getenv("GMAIL_LICENSE_FILE"):
        os.environ["GMAIL_LICENSE_FILE"] = str(Path(os.environ["GMAIL_LICENSE_FILE"]).expanduser().resolve())
    os.environ.setdefault("GMAIL_AGENT_CONFIG_FILE", str(data_dir / "config.env"))
    os.environ.setdefault("LLM_BACKEND", "local")
    if "__compiled__" in globals():
        os.environ["GMAIL_AGENT_COMPILED"] = "1"
    return data_dir


def stage_prompts(data_dir: Path) -> None:
    target = data_dir / "config"
    target.mkdir(parents=True, exist_ok=True)
    if os.getenv("GMAIL_AGENT_COMPILED") == "1":
        return
    bundle = Path(__file__).resolve().parent / "resources.bundle"
    if bundle.is_file():
        install_resource_bundle(bundle, target, only_missing=True)
        return

    # Keep compatibility with older standalone distributions.
    resources = Path(__file__).resolve().parent / "resources" / "config"
    for source in resources.glob("*.enc"):
        destination = target / source.name
        if not destination.exists():
            shutil.copy2(source, destination)


def validate_release_resources(data_dir: Path) -> None:
    cipher = Fernet(current_content_key())
    for name in RESOURCE_NAMES:
        path = data_dir / "config" / name
        if not path.is_file():
            raise RuntimeError(f"Missing licensed resource {path}; install your personalized bundle.")
        try:
            cipher.decrypt(path.read_bytes())
        except InvalidToken as exc:
            raise RuntimeError(f"Resource does not match the installed license: {path}") from exc


def main() -> None:
    parser = argparse.ArgumentParser(description="MailTiday - local AI email assistant")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--setup", action="store_true", help="Configure the credential vault")
    mode.add_argument("--install", action="store_true",
                      help="Initialize user data/config, download a missing model, verify inference and set up the vault")
    mode.add_argument("--verify-model", action="store_true", help="Check the configured GGUF and run real inference")
    mode.add_argument("--device-id", action="store_true", help="Show the device ID for requesting a trial")
    mode.add_argument("--smoke-test", action="store_true", help="Check packaged dependencies without credentials")
    mode.add_argument("--mcp-server", action="store_true", help=argparse.SUPPRESS)
    mode.add_argument("--install-resource-bundle", type=Path, metavar="FILE",
                      help="Install encrypted prompt resources from a bundle")
    args, remaining = parser.parse_known_args()
    if remaining and not args.mcp_server:
        parser.error("unrecognized arguments: " + " ".join(remaining))
    data_dir = configure_runtime(install=args.install)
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
            from utils.secrets_vault import setup_vault
            setup_vault()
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
        for module in ("llama_cpp", "keyring", "keyrings.alt.file", "imapclient", "telegram", "mcp"):
            importlib.import_module(module)
        from utils.license import _public_key_hex
        if len(bytes.fromhex(_public_key_hex())) != 32:
            raise RuntimeError("A valid Ed25519 verification key must be included")
        print(json.dumps({
            "status": "ok", "backend": "local",
            "resource_bundle": "delivered separately",
        }))
        return
    if args.install_resource_bundle:
        backup_dir = data_dir / "resource-backups" / uuid.uuid4().hex
        version, installed = install_resource_bundle(
            args.install_resource_bundle, data_dir / "config",
            content_key=current_content_key(), require_complete=True, backup_dir=backup_dir,
        )
        print(f"Installed resource bundle {version}: {', '.join(installed) or 'no changes'}")
        if backup_dir.exists():
            print(f"Previous resources backed up to {backup_dir}")
        return
    stage_prompts(data_dir)
    if os.getenv("GMAIL_AGENT_COMPILED") == "1" and not args.setup:
        validate_release_resources(data_dir)
    os.chdir(data_dir)
    if args.setup:
        from utils.secrets_vault import setup_vault
        setup_vault()
    elif args.mcp_server:
        from mcp_servers.gmail_server import main as server_main
        server_main(remaining)
    else:
        from main import main as agent_main
        agent_main()


if __name__ == "__main__":
    main()