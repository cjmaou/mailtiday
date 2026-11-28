from __future__ import annotations

import argparse
import importlib
import json
import os
from pathlib import Path
import shutil

from utils.resource_bundle import install_resource_bundle


def configure_runtime() -> Path:
    data_dir = Path(os.getenv("GMAIL_AGENT_DATA_DIR", "~/.gmail_agent")).expanduser().resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    os.environ["GMAIL_AGENT_DATA_DIR"] = str(data_dir)
    os.environ.setdefault("GMAIL_AGENT_CONFIG_FILE", str(data_dir / "config.env"))
    os.environ.setdefault("LLM_BACKEND", "local")
    if "__compiled__" in globals():
        os.environ["GMAIL_AGENT_COMPILED"] = "1"
    return data_dir


def stage_prompts(data_dir: Path) -> None:
    target = data_dir / "config"
    target.mkdir(parents=True, exist_ok=True)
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


def main() -> None:
    parser = argparse.ArgumentParser(description="MailTiday - local AI email assistant")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--setup", action="store_true", help="Configure the credential vault")
    mode.add_argument("--device-id", action="store_true", help="Show the device ID for requesting a trial")
    mode.add_argument("--smoke-test", action="store_true", help="Check packaged dependencies without credentials")
    mode.add_argument("--mcp-server", action="store_true", help=argparse.SUPPRESS)
    mode.add_argument("--install-resource-bundle", type=Path, metavar="FILE",
                      help="Install encrypted prompt resources from a bundle")
    args, remaining = parser.parse_known_args()
    if remaining and not args.mcp_server:
        parser.error("unrecognized arguments: " + " ".join(remaining))
    data_dir = configure_runtime()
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
        bundle = Path(__file__).resolve().parent / "resources.bundle"
        if not bundle.is_file():
            raise RuntimeError(f"Missing packaged resource bundle: {bundle}")
        resource_version, installed = install_resource_bundle(bundle, data_dir / "config", only_missing=True)
        print(json.dumps({
            "status": "ok", "backend": "local",
            "resource_bundle": resource_version, "resources_checked": len(installed),
        }))
        return
    if args.install_resource_bundle:
        version, installed = install_resource_bundle(
            args.install_resource_bundle, data_dir / "config",
        )
        print(f"Installed resource bundle {version}: {', '.join(installed) or 'no changes'}")
        return
    stage_prompts(data_dir)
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