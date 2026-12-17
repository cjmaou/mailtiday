"""Rebuild RBC prompt examples without touching deployed prompt resources."""
from __future__ import annotations

import runpy
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gmail.classify import _build_classification_prompt
from gmail.prompt_manager import PromptManager

SENDER = "RBC Royal Bank Alerts <rbcroyalbankalerts@alerts.rbc.com>"
SUBJECT = "You made a purchase"
BODY = """Hello,

As requested, we're letting you know that a purchase of $1,200.00 was made on your RBC Royal Bank credit card account ************0332 on November 09, 2026 towards ALLSTATE INS OF CANADA.

If you don't recognize this transaction, please call us at 1-800-769-2512 (available 24/7) and we'll be happy to help.

Account: ************0698
Purchase Amount: $1,200.00
Transaction Date: November 09, 2026
Transaction Description: ALLSTATE INS OF CANADA

Thank you!"""


def build_source_resources() -> dict[str, str]:
    """Compile source resources without touching production files or the vault."""
    compiler = runpy.run_path(str(ROOT / "scripts" / "build_prompts.py"))
    with tempfile.TemporaryDirectory() as temporary:
        config_dir = Path(temporary)
        ctx = compiler["BuildContext"](config_dir, ROOT / "secret" / "categories.yaml")
        for target in compiler["TARGETS"]:
            if not target.build(ctx):
                raise RuntimeError(f"Failed to compile prompt resource: {target.key}")
        resources = {
            path.name: path.read_text(encoding="utf-8")
            for path in config_dir.iterdir()
        }
        return resources


def build_source_classification_prompt() -> str:
    """Return the raw compiled classification prompt, before runtime policy is appended."""
    return build_source_resources()["classification_prompt.txt"]


def main() -> None:
    manager = PromptManager.__new__(PromptManager)
    manager._classification_prompt = build_source_classification_prompt()
    manager._lookup_table = {}
    with patch("gmail.classify.get_prompt_manager", return_value=manager):
        for name, category in (
            ("rbc_purchase_llm_prompt.txt", None),
            ("rbc_purchase_extraction_prompt.txt", "FINANCE_EXPENSE"),
        ):
            prompt = _build_classification_prompt(SENDER, SUBJECT, BODY, category)
            assert "{{CATEGORIES}}" not in prompt
            assert prompt.endswith("<|im_start|>assistant\n")
            output = ROOT / "testcase" / name
            output.write_text(prompt, encoding="utf-8")
            print(f"Saved {output}")


if __name__ == "__main__":
    main()
