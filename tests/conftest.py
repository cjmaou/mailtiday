from __future__ import annotations
"""Test bootstrap: isolate HOME (gmail.* writes caches under ~/.gmail_agent at import
time), put the project root on sys.path."""
import os
import sys
import tempfile
import json
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ["HOME"] = tempfile.mkdtemp(prefix="gmail_test_home_")
for var in ("GMAIL_READ_MIN_CONFIDENCE", "GMAIL_AGENT_PROTECTED_DOMAINS",
            "GMAIL_AGENT_PROTECTED_KEYWORDS", "GMAIL_AGENT_ALLOW_UNVERIFIED_READ"):
    os.environ.pop(var, None)


@pytest.fixture
def oauth_client_file(tmp_path):
    """Synthetic public client metadata, never a working Google credential."""
    path = tmp_path / "google-oauth-client.json"
    path.write_text(json.dumps({"installed": {
        "client_id": "test-desktop.apps.googleusercontent.com",
        "client_secret": "synthetic-public-desktop-value",
        "auth_uri": "https://accounts.google.com/o/oauth2/v2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
        "redirect_uris": ["http://localhost"],
    }}), encoding="utf-8")
    return path
