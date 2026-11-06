from __future__ import annotations

import io
import sys

from utils import secrets_vault as sv


def test_password_comes_from_parent_env(monkeypatch):
    monkeypatch.setenv(sv.KEYRING_PASSWORD_ENV, "s3cret")
    assert sv._obtain_password() == "s3cret"


def test_no_terminal_never_prompts(monkeypatch):
    monkeypatch.delenv(sv.KEYRING_PASSWORD_ENV, raising=False)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))  # not a tty, like the MCP child
    monkeypatch.setattr("getpass.getpass", lambda *a, **k: (_ for _ in ()).throw(AssertionError("prompted")))
    assert sv._obtain_password() is None
