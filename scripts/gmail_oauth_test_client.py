#!/usr/bin/env python3
"""Run the real Gmail PKCE browser flow once. Nothing is saved; tokens are never printed."""
from __future__ import annotations

import argparse
import importlib
import imaplib
import os
from pathlib import Path
import sys
import types
from urllib.parse import parse_qs, urlsplit
import webbrowser

ROOT = Path(__file__).resolve().parents[1]


def _stub_project_modules() -> None:
    """Stand in for project modules ONLY when the real ones cannot be imported."""
    try:
        importlib.import_module("utils.credential_store")
        return
    except ModuleNotFoundError as exc:
        if exc.name not in ("utils", "utils.credential_store"):
            raise
    print("note: project 'utils' package not found; using minimal test stubs")
    base = type("AccountAuthError", (Exception,), {})
    errors = {n: type(n, (base,), {}) for n in
              ("AuthorizationRevoked", "ReconnectRequired", "TemporaryAuthError")}
    modules = {
        "utils": {},
        "utils.credential_store": {
            "AccountAuthError": base, **errors,
            **{n: type(n, (), {}) for n in ("Account", "CredentialStore", "ResolvedCredential")},
        },
        "utils.runtime_paths": {"resolve_data_dir": lambda: ROOT},
        "utils.runtime_mode": {"is_compiled_release": lambda: False},
        "utils.secrets_vault": {"protected_keyring": lambda: None},
    }
    for name, attributes in modules.items():
        module = types.ModuleType(name)
        module.__dict__.update(attributes)
        sys.modules[name] = module


def load_auth_module():
    skip = {".venv", "venv", "node_modules", "site-packages", ".git"}
    override = os.getenv("ACCOUNT_AUTH_PATH")
    found = [Path(override).resolve()] if override else [
        p for p in ROOT.rglob("account_auth.py") if not skip & set(p.parts)
    ]
    if len(found) != 1:
        raise SystemExit(f"Expected one account_auth.py, found {len(found)}. Set ACCOUNT_AUTH_PATH.")
    sys.path[:0] = [str(ROOT), str(found[0].parent)]
    _stub_project_modules()
    print(f"module under test: {found[0]}")
    return importlib.import_module("account_auth")


def check_imap(email: str, token: str) -> None:
    auth = f"user={email}\x01auth=Bearer {token}\x01\x01".encode()
    with imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=20) as imap:
        imap.authenticate("XOAUTH2", lambda challenge: b"" if challenge else auth)
        status, _ = imap.select("INBOX", readonly=True)
        if status != "OK":
            raise RuntimeError("could not open INBOX")


def run_flow(aa, email: str | None, timeout: float, no_browser: bool, imap: bool) -> None:
    def open_browser(url: str) -> bool:
        query = parse_qs(urlsplit(url).query)
        for key in ("response_type", "redirect_uri", "scope", "code_challenge_method",
                    "access_type", "prompt"):
            print(f"  {key} = {query.get(key, ['<missing>'])[0]}")
        if no_browser:
            print(f"\nOpen this URL on THIS computer:\n{url}\n")
            return True
        return webbrowser.open(url, new=1, autoraise=True)

    print("Starting Google sign-in...")
    credentials = aa.browser_credentials(email, timeout=timeout, open_browser=open_browser)
    print("PASS  token exchange (access and refresh tokens received)")
    address = email or aa._browser_account_email(credentials)
    print(f"PASS  account: {address}")

    credentials.refresh(aa.partial(aa._PublicClientRefreshRequest(aa.Request()), timeout=20))
    print("PASS  refresh token works")
    if imap:
        check_imap(address, credentials.token)
        print("PASS  Gmail IMAP XOAUTH2 login, INBOX opened read-only")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", help="optional login_hint; omit to pick in the browser")
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--no-browser", action="store_true", help="print the URL instead")
    parser.add_argument("--skip-imap", action="store_true")
    args = parser.parse_args()
    aa = load_auth_module()
    try:
        run_flow(aa, args.email, args.timeout, args.no_browser, not args.skip_imap)
    except Exception as exc:
        print(f"FAIL  {type(exc).__name__}: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())