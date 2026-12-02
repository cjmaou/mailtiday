from __future__ import annotations

import argparse
from pathlib import Path
import sys
from cryptography.hazmat.primitives import serialization

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from utils.resource_bundle import RESOURCE_NAMES, build_resource_bundle
from scripts.license_tool import DEFAULT_KEY_DIR, load_private_key
from utils.content_key import license_content_key, resource_key
from utils.env_loader import load_project_env
from utils.license import _public_key_hex, _read_token


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Build an external bundle of encrypted MailTiday prompt resources",
    )
    parser.add_argument("--version", required=True, help="Resource bundle version, e.g. 2026.11.09.1")
    parser.add_argument("--source-dir", type=Path, default=ROOT / "config")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--license-file", type=Path, required=True,
                        help="Customer's signed license file; keep it private")
    parser.add_argument("--key-dir", type=Path, default=DEFAULT_KEY_DIR,
                        help="Directory holding the release Ed25519 signing key")
    args = parser.parse_args(argv)
    signing_key = load_private_key(args.key_dir)
    public_key = signing_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw,
    ).hex()
    if public_key != _public_key_hex():
        parser.error("Signing key does not match the application's verification key")
    token = _read_token(args.license_file)
    if not token:
        parser.error("License file is empty")
    load_project_env()
    bundle = build_resource_bundle(
        args.source_dir, args.output, args.version, signing_key, RESOURCE_NAMES,
        source_key=resource_key(),
        content_key=license_content_key(token, public_key_hex=public_key, seller=True),
    )
    print(f"Created resource bundle {bundle} (version {args.version})")


if __name__ == "__main__":
    main()
