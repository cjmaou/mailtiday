"""Bank templates config/100.enc .. 700.enc.

Structural checks need no key and no decryption. Content checks (category target) run only when
ENCRYPTION_KEY is available in the environment.
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import runpy

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config"
TEMPLATE_IDS = [100, 200, 300, 400, 500, 600, 700]


def fernet_token_problems(raw: bytes) -> list:
    """Decrypt-free structural validation of a Fernet token."""
    problems = []
    try:
        data = base64.urlsafe_b64decode(raw.strip() + b"=" * (-len(raw.strip()) % 4))
    except Exception:
        return ["not urlsafe base64"]
    if data[:1] != b"\x80":
        problems.append("bad Fernet version byte")
    if len(data) < 73 or (len(data) - 57) % 16 != 0:
        problems.append("bad ciphertext length")
    return problems


@pytest.mark.parametrize("number", TEMPLATE_IDS)
def test_template_file_is_a_well_formed_fernet_token(number):
    path = CONFIG / f"{number}.enc"
    assert path.is_file(), path
    assert fernet_token_problems(path.read_bytes()) == []


def test_all_seven_templates_exist_and_nothing_else_numbered():
    found = sorted(int(p.stem) for p in CONFIG.glob("[0-9]*.enc"))
    assert found == TEMPLATE_IDS


def test_structural_helper_rejects_garbage():
    assert fernet_token_problems(b"plain text, not a token!")
    assert fernet_token_problems(base64.urlsafe_b64encode(b"\x00" * 80))
    assert fernet_token_problems(base64.urlsafe_b64encode(b"\x80" + b"\x00" * 10))


@pytest.fixture
def compiler():
    return runpy.run_path(str(ROOT / "scripts" / "encrypt_category.py"))


def test_templates_and_sender_routing_are_yaml_owned(compiler, tmp_path):
    from cryptography.fernet import Fernet

    templates, lookup = compiler["load_bank_template_policy"](ROOT / "secret" / "categories.yaml")
    assert len(templates) == 7
    assert lookup == {"td.com": "100"}
    cipher = Fernet(Fernet.generate_key())
    assert compiler["create_default_templates"](cipher, tmp_path, ROOT / "secret" / "categories.yaml")
    for template_id, tpl in templates.items():
        assert "categories" not in tpl
        assert tpl["targets"] == ["amount", "vendor", "date", "card_last4"]
        encrypted = json.loads(cipher.decrypt((tmp_path / f"{template_id}.enc").read_bytes()))
        assert encrypted == {**tpl, "categories": ["FINANCE_EXPENSE"]}


def test_sender_profile_can_be_updated_in_yaml_only(compiler, tmp_path):
    from cryptography.fernet import Fernet

    policy = yaml.safe_load((ROOT / "secret" / "categories.yaml").read_text())
    policy["bank_templates"]["200"]["enabled"] = True
    policy["bank_templates"]["200"]["guardrail"] = "Use the merchant label in this reviewed format."
    policy["bank_template_lookup"]["alerts.chase.com"] = "200"
    source = tmp_path / "categories.yaml"
    source.write_text(yaml.safe_dump(policy))
    cipher = Fernet(Fernet.generate_key())
    assert compiler["create_default_templates"](cipher, tmp_path, source)
    assert compiler["_build_lookup"](cipher, compiler["BuildContext"](tmp_path, source))
    lookup = json.loads(cipher.decrypt((tmp_path / "lookup.enc").read_bytes()))
    assert lookup["alerts.chase.com"] == "200"
    template = json.loads(cipher.decrypt((tmp_path / "200.enc").read_bytes()))
    assert template["guardrail"] == policy["bank_templates"]["200"]["guardrail"]


@pytest.mark.parametrize("mutation", [
    lambda policy: policy["bank_templates"]["100"].update(targets=["category", "amount"]),
    lambda policy: policy["bank_templates"]["100"].update(enabled="true"),
    lambda policy: policy["bank_template_lookup"].update({"chase.com": "200"}),
    lambda policy: policy["bank_template_lookup"].update({"td.com.attacker.example ": "100"}),
])
def test_invalid_bank_policy_is_rejected(compiler, tmp_path, mutation):
    policy = yaml.safe_load((ROOT / "secret" / "categories.yaml").read_text())
    mutation(policy)
    source = tmp_path / "categories.yaml"
    source.write_text(yaml.safe_dump(policy))
    with pytest.raises(ValueError):
        compiler["load_bank_template_policy"](source)


def test_invalid_bank_policy_does_not_delete_existing_resources(compiler, tmp_path, monkeypatch):
    from cryptography.fernet import Fernet

    policy = yaml.safe_load((ROOT / "secret" / "categories.yaml").read_text())
    policy["bank_templates"]["100"]["enabled"] = "true"
    source = tmp_path / "categories.yaml"
    source.write_text(yaml.safe_dump(policy))
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    existing = config_dir / "100.enc"
    existing.write_bytes(b"existing encrypted resource")
    setup = compiler["setup"]
    monkeypatch.setitem(setup.__globals__, "project_root", tmp_path)
    with pytest.raises(SystemExit) as result:
        setup(str(source), cli_key=Fernet.generate_key().decode(), only=["bank_templates"])
    assert result.value.code == 1
    assert existing.read_bytes() == b"existing encrypted resource"


@pytest.mark.skipif(not os.environ.get("ENCRYPTION_KEY"), reason="ENCRYPTION_KEY not available")
@pytest.mark.parametrize("number", TEMPLATE_IDS)
def test_decrypted_template_is_scoped_and_has_no_category_target(number):
    from cryptography.fernet import Fernet

    cipher = Fernet(os.environ["ENCRYPTION_KEY"].strip().encode())
    tpl = json.loads(cipher.decrypt((CONFIG / f"{number}.enc").read_bytes()))
    assert tpl["targets"] == ["amount", "vendor", "date", "card_last4"]
    assert tpl["categories"] == ["FINANCE_EXPENSE"]


# ── scoping: templates apply only to the categories they list ──

from gmail.prompt_manager import PromptManager  # noqa: E402

TEMPLATE = {"name": "TD Bank", "targets": ["amount", "vendor", "date", "card_last4"], "guardrail": "g"}


def make_manager(template):
    pm = PromptManager.__new__(PromptManager)
    pm._lookup_table = {"td.com": "100"}
    pm._bank_prompt_cache = {"100": template}
    pm._build_fallback_prompt = lambda sender, subject, body: ("fallback-system", "fallback-user")
    return pm


def test_template_applies_for_finance_expense_and_legacy_transaction():
    assert PromptManager.template_applies({**TEMPLATE, "categories": ["FINANCE_TRANSACTION"]}, "FINANCE_EXPENSE")
    assert PromptManager.template_applies({**TEMPLATE, "categories": ["FINANCE_TRANSACTION"]}, "finance_transaction")


@pytest.mark.parametrize("category", ["FINANCE_STATEMENT", "FINANCE_INVESTMENT", "ACCOUNT_SECURITY",
                                      "SHIPPING_UPDATE"])
def test_template_skipped_for_other_categories(category):
    tpl = {**TEMPLATE, "categories": ["FINANCE_TRANSACTION"]}
    assert not PromptManager.template_applies(tpl, category)
    pm = make_manager(tpl)
    assert pm.compose_prompt("alerts@td.com", "body", "s", category=category)["source"] == "fallback"
    assert pm.compose_prompt("alerts@td.com", "body", "s", category="FINANCE_EXPENSE")["source"] == "bank"


def test_missing_categories_defaults_to_yaml_receipt_categories():
    assert PromptManager.template_applies(TEMPLATE, "FINANCE_EXPENSE")
    assert not PromptManager.template_applies(TEMPLATE, "FINANCE_STATEMENT")
    assert not PromptManager.template_applies({**TEMPLATE, "categories": []}, "SHIPPING_UPDATE")
    pm = make_manager(TEMPLATE)
    assert pm.compose_prompt("alerts@td.com", "b", category="FINANCE_EXPENSE")["source"] == "bank"
    assert pm.compose_prompt("alerts@td.com", "b", category="SHIPPING_UPDATE")["source"] == "fallback"


def test_categories_list_can_be_extended():
    tpl = {**TEMPLATE, "categories": ["FINANCE_EXPENSE", "FINANCE_STATEMENT"]}
    assert PromptManager.template_applies(tpl, "FINANCE_STATEMENT")
    assert not PromptManager.template_applies(tpl, "ACCOUNT_SECURITY")


def test_unclassified_first_pass_never_uses_extraction_template():
    assert make_manager(TEMPLATE).compose_prompt("alerts@td.com", "b")["source"] == "fallback"


def test_template_for_sender():
    pm = make_manager(TEMPLATE)
    assert pm.template_for_sender("TD <alerts@td.com>") == TEMPLATE
    assert pm.template_for_sender("x@other.com") is None


def test_disabled_template_uses_generic_extraction():
    pm = make_manager({**TEMPLATE, "enabled": False})
    assert pm.compose_prompt("notice@td.com", "body", category="FINANCE_EXPENSE")["source"] == "fallback"


def test_bank_prompt_has_no_invented_receipt_examples():
    pm = make_manager(TEMPLATE)
    system, user = pm._build_bank_prompt(TEMPLATE, "td.com", "Current email body")
    assert "85.64" not in system and "9021" not in system
    assert "Example:" not in system
    assert "no date appears anywhere" not in system
    assert "receipt extraction policy" in system
    assert "Current email body" in user