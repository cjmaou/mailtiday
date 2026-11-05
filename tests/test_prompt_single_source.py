from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

import gmail.prompt_loader as prompt_loader

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def enc_mod():
    spec = importlib.util.spec_from_file_location("encrypt_category_under_test", ROOT / "scripts" / "encrypt_category.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def workspace(enc_mod, tmp_path, monkeypatch):
    (tmp_path / "secret").mkdir()
    (tmp_path / "config").mkdir()
    shutil.copy(ROOT / "secret" / "categories.yaml", tmp_path / "secret" / "categories.yaml")
    (tmp_path / "secret" / "prompt_template.txt").write_text(
        "Classify the email.\n{{CATEGORIES}}\ntransaction date: YYYY-MM-DD. card ending in 4821. amount, vendor.\n",
    )
    monkeypatch.setattr(enc_mod, "project_root", tmp_path)
    ctx = enc_mod.BuildContext(config_dir=tmp_path / "config", categories_yaml_path=tmp_path / "secret" / "categories.yaml")
    return tmp_path, ctx, Fernet(Fernet.generate_key())


def _build_all(enc_mod, cipher, ctx, only=None):
    for t in enc_mod.select_targets(only):
        assert t.build(cipher, ctx), t.key


def test_prompt_loader_has_no_builtin_prompt():
    assert not hasattr(prompt_loader, "DEFAULT_SYSTEM_PROMPT")
    assert not hasattr(prompt_loader, "get_default_prompt")


def test_registry_order_and_keys(enc_mod):
    keys = [t.key for t in enc_mod.TARGETS]
    assert keys.index("prompt_template") < keys.index("fallback")
    assert {"categories", "fallback", "prompt_template", "bank_templates", "lookup"} <= set(keys)


def test_build_all_creates_every_output(enc_mod, workspace):
    tmp, ctx, cipher = workspace
    _build_all(enc_mod, cipher, ctx)
    for t in enc_mod.TARGETS:
        for out in t.outputs:
            assert (ctx.config_dir / out).exists(), out
    tpl = cipher.decrypt((ctx.config_dir / "prompt_template.enc").read_bytes()).decode()
    assert "{{CATEGORIES}}" in tpl
    fallback = cipher.decrypt((ctx.config_dir / "fallback.enc").read_bytes()).decode()
    assert "{{CATEGORIES}}" not in fallback
    assert "FINANCE_TRANSACTION_ALERT" in fallback


def test_existing_enc_is_kept_without_plaintext_source(enc_mod, workspace):
    tmp, ctx, cipher = workspace
    _build_all(enc_mod, cipher, ctx, only=["prompt_template"])
    before = (ctx.config_dir / "prompt_template.enc").read_bytes()
    (tmp / "secret" / "prompt_template.txt").unlink()
    _build_all(enc_mod, cipher, ctx, only=["prompt_template", "fallback"])
    assert (ctx.config_dir / "prompt_template.enc").read_bytes() == before
    assert (ctx.config_dir / "fallback.enc").exists()


def test_missing_template_everywhere_fails(enc_mod, workspace):
    tmp, ctx, cipher = workspace
    (tmp / "secret" / "prompt_template.txt").unlink()
    target = enc_mod.select_targets(["prompt_template"])[0]
    assert target.build(cipher, ctx) is False


def test_only_selects_subset(enc_mod):
    assert [t.key for t in enc_mod.select_targets(["lookup", "categories"])] == ["categories", "lookup"]


def test_new_text_target_is_one_line(enc_mod, workspace):
    tmp, ctx, cipher = workspace
    (tmp / "secret" / "extra.txt").write_text("hello", encoding="utf-8")
    t = enc_mod.make_text_target("extra", "extra.enc", ["secret/extra.txt"], "extra file")
    assert t.build(cipher, ctx)
    assert cipher.decrypt((ctx.config_dir / "extra.enc").read_bytes()) == b"hello"


def test_bank_template_scan_skips_prompt_template_enc():
    src = (ROOT / "gmail" / "prompt_manager.py").read_text(encoding="utf-8")
    assert '"prompt_template.enc"' in src
