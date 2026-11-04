from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def test_yaml_defines_alert_as_read_no_receipt():
    data = yaml.safe_load((ROOT / "secret" / "categories.yaml").read_text(encoding="utf-8"))
    cat = data["categories"]["FINANCE_TRANSACTION_ALERT"]
    assert cat["default_action"] == "READ"
    assert cat["is_purchase"] is False
    assert "FINANCE_TRANSACTION_ALERT" not in data["overrides"]["purchase_categories"]
    assert any("rbc" in str(e).lower() for e in cat["examples"])
