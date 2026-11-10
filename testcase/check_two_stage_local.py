"""Verify RBC purchase and non-purchase controls with the agent's llama.cpp client."""
from __future__ import annotations

import tempfile
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from testcase.generate_prompt_examples import BODY, ROOT, SENDER, SUBJECT, main as generate_examples
import gmail.classify as classify
from gmail.category_config import CategoryConfig
from gmail.prompt_manager import PromptManager
from gmail.settings import Settings
from llm.local_llama_client import LocalLLamaClient
from utils.env_loader import load_project_env


def main() -> None:
    load_project_env()
    generate_examples()
    client = LocalLLamaClient(Settings())
    if not client.is_available():
        raise RuntimeError("The configured llama.cpp model could not be loaded")
    print(f"Library client: {client.get_stats()}", flush=True)
    manager = PromptManager.__new__(PromptManager)
    manager._lookup_table = {}
    manager._bank_prompt_cache = {}
    prompt = (ROOT / "testcase" / "rbc_purchase_llm_prompt.txt").read_text()
    manager._fallback_prompt = prompt.split("<|im_start|>system\n", 1)[1].split(
        "\nYou must respond with a single, valid JSON object", 1,
    )[0]
    calls = []

    def generate(prompt: str) -> str:
        calls.append(prompt)
        text = client.generate(prompt)
        print(f"LLM call {len(calls)}: {text}", flush=True)
        return text

    messages = []
    controls = (
        ("FINANCE_BILL", "keep", "notifications@allstate.ca",
         "Your insurance premium payment is due",
         "Your existing policy has an outstanding premium of $1,200.00. "
         "Please pay the amount due by November 30. Payment has not been received."),
        ("MARKETING", "read", "Calgary Co-op <no-reply@links.mycalgarycoop.com>",
         "Earn 3% on your prescriptions",
         "Earn 3% patronage on regular priced prescriptions at Calgary Co-op Pharmacies, "
         "even the portion covered by insurance."),
        ("URGENT_ACTION_REQUIRED", "keep", "notifications@allstate.ca",
         "Past Due: Resolve Your Payment Today on your Allstate Policy",
         "A registered letter of cancellation has been sent because payment has not "
         "been received. Contact our team immediately to avoid a lapse in coverage."),
    )
    for sender, subject, body in (
        (SENDER, SUBJECT, BODY),
        ("notifications@calgarylibrary.ca", "Library renewals notice - do not reply",
         "The following items have been successfully renewed. Please note their new "
         "due dates: November 30, 2026."),
        *((sender, subject, body) for _, _, sender, subject, body in controls),
    ):
        msg = Message()
        msg["id"], msg["From"], msg["Subject"] = str(len(messages)), sender, subject
        msg.set_payload(body)
        messages.append(msg)

    with tempfile.TemporaryDirectory() as temporary:
        config = CategoryConfig(temporary)
        manager._categories = config.config
        manager.config_dir = Path(temporary)
        with patch.object(classify, "get_prompt_manager", return_value=manager), \
             patch.object(classify, "get_category_config", return_value=config), \
             patch("gmail.category_config.get_category_config", return_value=config), \
             patch.object(classify, "check_user_rules", return_value=None), \
             patch.object(classify, "_is_learning_enabled", return_value=False), \
             patch.object(classify, "_structured_cache", SimpleNamespace(
                 get=lambda *a: (None, None), get_stats=lambda: {},
             )), \
             patch.object(classify, "get_prompt_learner", return_value=SimpleNamespace(
                 learn_from_email=lambda **kw: None, get_stats=lambda: {},
             )):
            results = classify.create_classify_node(
                SimpleNamespace(generate=generate),
            )({"raw_messages": messages})["classified"]
        assert len(results) == len(messages), results
        expense, library, *other_results = results
        actual = tuple(expense[k] for k in (
            "primary_category", "action", "amount", "vendor", "date", "card_last4",
        ))
        assert actual == (
            "FINANCE_EXPENSE", "generate", 1200.0, "ALLSTATE INS OF CANADA",
            "2026-11-09", "0332",
        ), actual
        assert library["primary_category"] == "LIBRARY_ACCOUNT", library
        assert library["action"] == "keep", library
        assert library["amount"] == 0 and library["vendor"] == library["date"] == "", library
        for result, (category, action, *_email) in zip(other_results, controls):
            assert (result["primary_category"], result["action"]) == (category, action), result
            assert result["amount"] == 0 and result["vendor"] == result["date"] == "", result
        assert len(calls) == len(messages) + 1, len(calls)
        print("PASS: RBC uses two calls with exact receipt data; library, unpaid bill, "
              "Co-op promotion and insurance cancellation each use one call with correct actions.")


if __name__ == "__main__":
    main()
