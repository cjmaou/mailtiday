"""Bank templates config/100.enc .. 700.enc.

Structural checks need no key and no decryption. Content checks (category target) run only when
ENCRYPTION_KEY is available in the environment.
"""
from __future__ import annotations

import ast
import base64
import json
import os
from pathlib import Path

import pytest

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


def test_default_template_source_scopes_to_finance_transaction_and_never_extracts_category():
    """scripts/encrypt_category.py (re)creates the templates; it must scope them, not add a category target."""
    tree = ast.parse((ROOT / "scripts" / "encrypt_category.py").read_text(encoding="utf-8"))
    templates = [
        {ast.literal_eval(k): ast.literal_eval(v) for k, v in zip(n.keys, n.values)}
        for n in ast.walk(tree)
        if isinstance(n, ast.Dict) and n.keys
        and all(isinstance(k, ast.Constant) for k in n.keys)
        and {"name", "targets", "guardrail"} <= {k.value for k in n.keys}
    ]
    assert len(templates) == 7
    for tpl in templates:
        assert tpl["categories"] == ["FINANCE_TRANSACTION"]
        assert tpl["targets"] == ["amount", "vendor", "date", "card_last4"]


@pytest.mark.skipif(not os.environ.get("ENCRYPTION_KEY"), reason="ENCRYPTION_KEY not available")
@pytest.mark.parametrize("number", TEMPLATE_IDS)
def test_decrypted_template_is_scoped_and_has_no_category_target(number):
    from cryptography.fernet import Fernet

    cipher = Fernet(os.environ["ENCRYPTION_KEY"].strip().encode())
    tpl = json.loads(cipher.decrypt((CONFIG / f"{number}.enc").read_bytes()))
    assert tpl["targets"] == ["amount", "vendor", "date", "card_last4"]
    assert tpl["categories"] == ["FINANCE_TRANSACTION"]


# ── scoping: templates apply only to the categories they list ──

from gmail.prompt_manager import PromptManager  # noqa: E402

TEMPLATE = {"name": "TD Bank", "targets": ["amount", "vendor", "date", "card_last4"], "guardrail": "g"}


def make_manager(template):
    pm = PromptManager.__new__(PromptManager)
    pm._lookup_table = {"td.com": "100"}
    pm._bank_prompt_cache = {"100": template}
    pm._build_fallback_prompt = lambda sender, subject, body: ("fallback-system", "fallback-user")
    return pm


def test_template_applies_for_finance_transaction():
    assert PromptManager.template_applies({**TEMPLATE, "categories": ["FINANCE_TRANSACTION"]}, "FINANCE_TRANSACTION")
    assert PromptManager.template_applies({**TEMPLATE, "categories": ["FINANCE_TRANSACTION"]}, "finance_transaction")


@pytest.mark.parametrize("category", ["FINANCE_STATEMENT", "FINANCE_INVESTMENT_ALERT", "ACCOUNT_SECURITY",
                                      "SHIPPING_UPDATE"])
def test_template_skipped_for_other_categories(category):
    tpl = {**TEMPLATE, "categories": ["FINANCE_TRANSACTION"]}
    assert not PromptManager.template_applies(tpl, category)
    pm = make_manager(tpl)
    assert pm.compose_prompt("alerts@td.com", "body", "s", category=category)["source"] == "fallback"
    assert pm.compose_prompt("alerts@td.com", "body", "s", category="FINANCE_TRANSACTION")["source"] == "bank"


def test_missing_categories_defaults_to_finance_transaction():
    assert PromptManager.template_applies(TEMPLATE, "FINANCE_TRANSACTION")
    assert not PromptManager.template_applies(TEMPLATE, "FINANCE_STATEMENT")
    assert not PromptManager.template_applies({**TEMPLATE, "categories": []}, "SHIPPING_UPDATE")
    pm = make_manager(TEMPLATE)
    assert pm.compose_prompt("alerts@td.com", "b", category="FINANCE_TRANSACTION")["source"] == "bank"
    assert pm.compose_prompt("alerts@td.com", "b", category="SHIPPING_UPDATE")["source"] == "fallback"


def test_categories_list_can_be_extended():
    tpl = {**TEMPLATE, "categories": ["FINANCE_TRANSACTION", "FINANCE_STATEMENT"]}
    assert PromptManager.template_applies(tpl, "FINANCE_STATEMENT")
    assert not PromptManager.template_applies(tpl, "ACCOUNT_SECURITY")


def test_unclassified_first_pass_uses_the_template():
    assert make_manager(TEMPLATE).compose_prompt("alerts@td.com", "b")["source"] == "bank"


def test_template_for_sender():
    pm = make_manager(TEMPLATE)
    assert pm.template_for_sender("TD <alerts@td.com>") == TEMPLATE
    assert pm.template_for_sender("x@other.com") is None