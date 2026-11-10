from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def test_yaml_routes_confirmed_card_purchase_to_expense_and_generic_alerts_to_keep():
    data = yaml.safe_load((ROOT / "secret" / "categories.yaml").read_text(encoding="utf-8"))
    categories = data["categories"]
    expense = categories["FINANCE_EXPENSE"]
    alert = categories["FINANCE_ALERT"]
    assert expense["default_action"] == "GENERATE"
    assert expense["receipt_type"] == "PURCHASE"
    assert "bank/card-issuer alert" in expense["description"]
    assert alert["default_action"] == "KEEP"
    assert "generic bank activity" in alert["description"]
    assert data["overrides"]["generate_categories"] == ["FINANCE_EXPENSE"]
    assert "FINANCE_TRANSACTION_ALERT" not in categories
    assert data["legacy_category_mappings"]["FINANCE_TRANSACTION_ALERT"] == "FINANCE_ALERT"
