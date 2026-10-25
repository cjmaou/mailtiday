from __future__ import annotations
"""Migration script: dry-run writes nothing, --apply patches both files idempotently."""
import os
import sys
from pathlib import Path

import yaml
from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _setup(tmp_path, monkeypatch):
    key = Fernet.generate_key()
    monkeypatch.setenv("ENCRYPTION_KEY", key.decode())
    f = Fernet(key)
    cfg = tmp_path / "config"; cfg.mkdir()
    legacy = {"categories": {
        "MARKETING": {"default_action": "READ", "requires_action": False},
        "HEALTHCARE": {"default_action": "READ", "requires_action": False},   # wrongly READ
    }, "overrides": {"force_read": ["MARKETING", "HEALTHCARE"], "force_keep": ["PERSONAL"]}}
    (cfg / "categories.enc").write_bytes(f.encrypt(yaml.safe_dump(legacy).encode()))
    (cfg / "fallback.enc").write_bytes(f.encrypt(b"Classify this email.\nFrom: {sender}\nBody: {body}\n"))
    return f, cfg


def _read(f, p):
    return f.decrypt(p.read_bytes()).decode()


def test_dry_run_writes_nothing(tmp_path, monkeypatch):
    import migrate_never_read_categories as m
    f, cfg = _setup(tmp_path, monkeypatch)
    before = {p.name: p.read_bytes() for p in cfg.iterdir()}
    assert m.main(["--config-dir", str(cfg)]) == 0
    assert {p.name: p.read_bytes() for p in cfg.iterdir()} == before


def test_apply_patches_idempotently_and_keeps_user_settings(tmp_path, monkeypatch):
    import migrate_never_read_categories as m
    f, cfg = _setup(tmp_path, monkeypatch)
    assert m.main(["--config-dir", str(cfg), "--apply"]) == 0
    data = yaml.safe_load(_read(f, cfg / "categories.enc"))
    for c in ("HEALTHCARE", "GOVERNMENT_HEALTH", "IDENTITY_CREDIT", "GOVERNMENT_LEGAL", "FINANCE_TAX"):
        assert data["categories"][c]["default_action"] == "KEEP", c
        assert c in data["overrides"]["never_read"] and c in data["overrides"]["force_keep"]
    assert data["overrides"]["force_read"] == ["MARKETING"]            # HEALTHCARE removed, MARKETING kept
    assert "PERSONAL" in data["overrides"]["force_keep"]               # pre-existing entry preserved
    assert data["categories"]["MARKETING"]["default_action"] == "READ"  # untouched
    fb = _read(f, cfg / "fallback.enc")
    assert fb.startswith(m.MARKER) and "From: {sender}" in fb         # placeholders intact
    assert len(list(cfg.glob("*.bak-*"))) == 2

    after = {p.name: p.read_bytes() for p in cfg.glob("*.enc")}
    assert m.main(["--config-dir", str(cfg), "--apply"]) == 0          # second run: no-op
    assert {p.name: p.read_bytes() for p in cfg.glob("*.enc")} == after
    assert len(list(cfg.glob("*.bak-*"))) == 2
