"""Check Google OAuth sign-in without saving a Gmail connection."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gmail.account_auth import AccountAuthError, browser_credentials


def main() -> int:
    try:
        browser_credentials(None)
    except AccountAuthError as exc:
        print("Sign-in result:", str(exc))
        cause = exc.__cause__
        if cause:
            print("Underlying error type:", type(cause).__name__)
            code = getattr(cause, "error", None)
            if code in {
                "invalid_client", "invalid_grant", "invalid_request",
                "unauthorized_client", "access_denied", "invalid_scope",
                "server_error", "temporarily_unavailable",
            }:
                print("OAuth error code:", code)
            description = getattr(cause, "description", "")
            if isinstance(description, str):
                mentioned = [
                    name for name in ("client_id", "client_secret", "code_verifier", "redirect_uri", "scope")
                    if name in description.lower()
                ]
                if mentioned:
                    print("Parameters mentioned in error:", ", ".join(mentioned))
                if description.strip().lower().rstrip(".") == "client_secret is missing":
                    print("Google reports: client_secret is missing.")
        return 1
    print("OAuth token exchange succeeded; no connection was saved.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
