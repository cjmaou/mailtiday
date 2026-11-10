from copy import deepcopy
from pathlib import Path

import pytest
import yaml
from cryptography.fernet import Fernet

from gmail.category_config import CategoryConfig
from gmail.category_normalizer import normalize_category
from gmail.safety import evaluate_read, enforce_read_policy, mark_read_block_reason

SOURCE = Path(__file__).resolve().parents[1] / "secret" / "categories.yaml"


def policy_from(data):
    policy = CategoryConfig.__new__(CategoryConfig)
    policy.config = data
    policy.validate()
    return policy


def test_encrypted_policy_preserves_yaml_actions(tmp_path, monkeypatch):
    key = Fernet.generate_key()
    monkeypatch.setenv("ENCRYPTION_KEY", key.decode())
    (tmp_path / "categories.enc").write_bytes(Fernet(key).encrypt(SOURCE.read_bytes()))
    policy = CategoryConfig(str(tmp_path))
    assert policy.get_loaded_from() == str(tmp_path / "categories.enc")
    assert policy.get_default_action("marketing") == "READ"
    assert policy.get_generate_categories() == ["FINANCE_EXPENSE"]
    assert policy.get_default_action("RETURNS_REFUNDS") == "KEEP"
    assert policy.get_default_action("ORDER_CONFIRMATION") == "KEEP"
    assert policy.get_forced_action("LIBRARY_ACCOUNT") == "KEEP"
    assert policy.get_default_action("JOB_SEARCH") == "READ"
    assert policy.get_default_action("JOB") == "KEEP"
    assert normalize_category("JOB_SEARCH", policy) == ("JOB_SEARCH", "exact")
    assert normalize_category("FINANCE_TRANSACTION", policy) == ("FINANCE_EXPENSE", "legacy")
    assert normalize_category("FINANCE_TRANSACTION_ALERT", policy) == ("FINANCE_ALERT", "legacy")
    assert normalize_category("FINANCE_BILL_DUE", policy) == ("FINANCE_BILL", "legacy")
    assert normalize_category("FINANCE_INVESTMENT_ALERT", policy) == ("FINANCE_INVESTMENT", "legacy")
    assert policy.get_generate_categories() == ["FINANCE_EXPENSE"]
    assert policy.get_default_action("FINANCE_BILL") == "KEEP"
    assert policy.get_default_action("FINANCE_ALERT") == "KEEP"


def test_bootstrap_uses_yaml_not_python_defaults(tmp_path):
    policy = CategoryConfig(str(tmp_path))
    assert policy.config == yaml.safe_load(SOURCE.read_text())


def test_invalid_encrypted_policy_is_not_replaced_by_defaults(tmp_path, monkeypatch):
    key = Fernet.generate_key()
    monkeypatch.setenv("ENCRYPTION_KEY", key.decode())
    data = yaml.safe_load(SOURCE.read_text())
    data["overrides"]["force_keep"].append("MARKETING")
    (tmp_path / "categories.enc").write_bytes(Fernet(key).encrypt(yaml.safe_dump(data).encode()))
    with pytest.raises(ValueError, match="Conflicting"):
        CategoryConfig(str(tmp_path))


def test_arbitrary_category_override_controls_all_read_policy(monkeypatch):
    data = yaml.safe_load(SOURCE.read_text())
    data["categories"]["CUSTOM_PROMOTIONS"] = {
        "default_action": "READ", "requires_action": False, "is_purchase": False,
    }
    data["overrides"]["force_read"] = ["CUSTOM_PROMOTIONS"]
    policy = policy_from(data)
    monkeypatch.setattr("gmail.category_config.get_category_config", lambda: policy)
    item = {
        "primary_category": "CUSTOM_PROMOTIONS", "sender": "MyChart <portal@ahs.ca>",
        "subject": "Prescription ready", "action": "keep", "confidence": None,
    }
    assert evaluate_read(item).allowed
    assert mark_read_block_reason(item=item) is None
    assert not enforce_read_policy(item) and item["action"] == "read"
    # MARKETING is no longer exempt merely because of its name.
    item.update(primary_category="MARKETING", action="read")
    assert not evaluate_read(item).allowed
    assert enforce_read_policy(item) and item["action"] == "keep"
    data["overrides"]["force_read"] = []
    data["categories"]["MARKETING"]["default_action"] = "KEEP"
    data["categories"]["MARKETING"]["requires_action"] = True
    data["overrides"]["force_keep"].append("MARKETING")
    policy.validate()
    item.update(action="generate")
    assert not enforce_read_policy(item) and item["action"] == "keep"
    assert policy.get_default_action("MARKETING") == "KEEP"


@pytest.mark.parametrize("problem", ["conflict", "unknown", "wrong-action", "wrong-receipt"])
def test_invalid_overrides_are_rejected(problem):
    data = deepcopy(yaml.safe_load(SOURCE.read_text()))
    if problem == "conflict":
        data["overrides"]["force_keep"].append("MARKETING")
    elif problem == "unknown":
        data["overrides"]["force_read"].append("MISSING_CATEGORY")
    elif problem == "wrong-action":
        data["categories"]["MARKETING"]["default_action"] = "KEEP"
    else:
        data["overrides"]["generate_categories"].append("RETURNS_REFUNDS")
    with pytest.raises(ValueError):
        policy_from(data)
