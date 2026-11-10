from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from utils.resource_bundle import RESOURCE_NAMES, build_resource_bundle
from scripts.license_tool import DEFAULT_KEY_DIR, load_private_key


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Build an external bundle of encrypted MailTiday prompt resources",
    )
    parser.add_argument("--version", required=True, help="Resource bundle version, e.g. 2026.11.09.1")
    parser.add_argument("--source-dir", type=Path, default=ROOT / "config")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--key-dir", type=Path, default=DEFAULT_KEY_DIR,
                        help="Directory holding the release Ed25519 signing key")
    parser.add_argument(
        "--include", action="append", choices=RESOURCE_NAMES,
        help="Resource to include; repeat for a partial update (default: all resources)",
    )
    args = parser.parse_args(argv)
    bundle = build_resource_bundle(
        args.source_dir, args.output, args.version, load_private_key(args.key_dir),
        args.include or RESOURCE_NAMES,
    )
    print(f"Created resource bundle {bundle} (version {args.version})")


if __name__ == "__main__":
    main()
