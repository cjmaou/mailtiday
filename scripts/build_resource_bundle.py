from __future__ import annotations

import argparse
from pathlib import Path
import sys
import tempfile

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from utils.resource_bundle import RESOURCE_NAMES, build_resource_bundle
from scripts.license_tool import DEFAULT_KEY_DIR, load_private_key
from utils.license import _public_key_hex


def build_free_bundle(output: Path, version: str, signing_key: Ed25519PrivateKey) -> Path:
    from scripts.build_prompts import setup
    with tempfile.TemporaryDirectory(prefix="mailtiday-free-resources-") as directory:
        source = Path(directory)
        setup(str(ROOT / "secret" / "categories.yaml"), output_dir=source)
        return build_resource_bundle(source, output, version, signing_key)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Build a signed plaintext Free or Pro MailTiday resource bundle",
    )
    parser.add_argument("--edition", choices=("free", "pro"), required=True)
    parser.add_argument("--version", required=True, help="Resource bundle version, e.g. 2026.11.09.1")
    parser.add_argument("--source-dir", type=Path,
                        help="Plaintext Pro source directory (default: config)")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--key-dir", type=Path, default=DEFAULT_KEY_DIR,
                        help="Directory holding the release Ed25519 signing key")
    args = parser.parse_args(argv)
    if args.edition == "free" and args.source_dir is not None:
        parser.error("--source-dir is only used for a Pro bundle")
    signing_key = load_private_key(args.key_dir)
    public_key = signing_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw,
    ).hex()
    if public_key != _public_key_hex():
        parser.error("Signing key does not match the application's verification key")
    if args.edition == "free":
        bundle = build_free_bundle(args.output, args.version, signing_key)
    else:
        bundle = build_resource_bundle(
            args.source_dir or ROOT / "config", args.output, args.version, signing_key, RESOURCE_NAMES,
        )
    print(f"Created resource bundle {bundle} (version {args.version})")


if __name__ == "__main__":
    main()
