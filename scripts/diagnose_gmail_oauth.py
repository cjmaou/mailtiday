#!/usr/bin/env python3
"""Check the environment and Google client file, then run the live Gmail OAuth test.

GMAIL_OAUTH_CLIENT_FILE="/path/to/google-client.json" \\
  .venv/bin/python scripts/diagnose_gmail_oauth.py [--offline] [--email you@gmail.com]
"""
from __future__ import annotations

import argparse
import importlib.metadata
import os
from pathlib import Path
import sys

from gmail_oauth_test_client import load_auth_module, run_flow


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="local checks only")
    parser.add_argument("--email")
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--skip-imap", action="store_true")
    args = parser.parse_args()

    print(f"python {sys.version.split()[0]} ({sys.executable})")
    for package in ("google-auth", "google-auth-oauthlib", "requests-oauthlib", "requests"):
        try:
            print(f"PASS  {package} {importlib.metadata.version(package)}")
        except importlib.metadata.PackageNotFoundError:
            print(f"FAIL  {package} is not installed")
            return 1

    path = os.getenv("GMAIL_OAUTH_CLIENT_FILE")
    if not path:
        print("FAIL  GMAIL_OAUTH_CLIENT_FILE is not set")
        return 1
    if not Path(path).expanduser().is_file():
        print(f"FAIL  no file at {path}")
        return 1

    try:
        aa = load_auth_module()
        client = aa.load_client_config()["installed"]
        print(f"PASS  Desktop client accepted (client_id ...{client['client_id'][-40:]})")
        if not client.get("client_secret"):
            print("WARN  no client_secret: Google usually requires it for Desktop clients, even with PKCE")
        if args.offline:
            print("Offline checks done; no network request was made.")
            return 0
        run_flow(aa, args.email, args.timeout, args.no_browser, not args.skip_imap)
    except Exception as exc:
        print(f"FAIL  {type(exc).__name__}: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
