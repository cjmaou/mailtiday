"""Verify RBC purchase and non-purchase controls with the agent's llama.cpp client."""
from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from datetime import datetime
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import yaml

from testcase.generate_prompt_examples import BODY, ROOT, SENDER, SUBJECT, build_source_resources
import gmail.classify as classify
from gmail.category_config import CategoryConfig
from gmail.prompt_manager import PromptManager
from gmail.settings import Settings
from llm.local_llama_client import LocalLLamaClient
from utils.env_loader import load_project_env
from utils.secrets_vault import get_secret


def validate_deployed_sources(decrypted: dict[str, str], expected: dict[str, str]) -> None:
    """Reject stale deployment artifacts rather than passing source-only tests."""
    stale = []
    for name, source in expected.items():
        actual = decrypted[name]
        if name == "categories.enc":
            matches = yaml.safe_load(actual) == yaml.safe_load(source)
        elif name == "lookup.enc" or name[:-4].isdigit():
            matches = json.loads(actual) == json.loads(source)
        else:
            matches = actual == source
        if not matches:
            stale.append(name)
    if stale:
        raise RuntimeError(
            f"Stale deployed files: {', '.join(stale)}. Rebuild prompt_template, categories, "
            "fallback, bank_templates and lookup with scripts/encrypt_category.py, "
            "then restart the agent."
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs-only", action="store_true", help="Run job matching/interview controls only")
    parser.add_argument("--senders-only", action="store_true", help="Run promotion/security sender controls only")
    parser.add_argument(
        "--deployed", action="store_true",
        help="Test actual config/*.enc with the vault key instead of freshly compiled authoring sources",
    )
    args = parser.parse_args()
    load_project_env()
    if args.jobs_only and args.senders_only:
        parser.error("--jobs-only and --senders-only cannot be combined")
    source_resources = build_source_resources()
    if args.deployed:
        config_dir = ROOT / "config"
        key = get_secret("ENCRYPTION_KEY")
        if not key:
            raise RuntimeError("The vault encryption key is required to verify deployed prompts")
        from cryptography.fernet import Fernet

        cipher = Fernet(key.encode())
        decrypted = {}
        for name in source_resources:
            path = config_dir / name
            decrypted[name] = cipher.decrypt(path.read_bytes()).decode()
            print(f"Deployed file: {path} (modified "
                  f"{datetime.fromtimestamp(path.stat().st_mtime).isoformat()})", flush=True)
        validate_deployed_sources(decrypted, source_resources)
        manager = PromptManager(str(config_dir), encryption_key=key.encode())
        deployed_policy = yaml.safe_load(decrypted["categories.enc"])
    else:
        manager = PromptManager.__new__(PromptManager)
        manager._lookup_table = json.loads(source_resources["lookup.enc"])
        manager._bank_prompt_cache = {
            name[:-4]: json.loads(text) for name, text in source_resources.items()
            if name[:-4].isdigit()
        }
        manager._fallback_prompt = source_resources["fallback.enc"]
    fallback = manager.get_fallback_prompt()
    if not fallback:
        raise RuntimeError("No fallback prompt was loaded")
    print(f"Prompt mode: {'DEPLOYED ENCRYPTED FILES' if args.deployed else 'AUTHORING SOURCES'}; "
          f"loaded fallback SHA256: {hashlib.sha256(fallback.encode()).hexdigest()}", flush=True)
    client = LocalLLamaClient(Settings())
    if not client.is_available():
        raise RuntimeError("The configured llama.cpp model could not be loaded")
    print(f"Library client: {client.get_stats()}", flush=True)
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
    job_cases = json.loads((ROOT / "testcase" / "job_classification_cases.json").read_text())
    job_controls = tuple(
        (case["category"], case["action"], case["sender"], case["subject"], case["body"])
        for case in job_cases
    )
    sender_cases = json.loads((ROOT / "testcase" / "sender_classification_cases.json").read_text())
    sender_controls = tuple(
        (case["category"], case["action"], case["sender"], case["subject"], case["body"])
        for case in sender_cases
    )
    selected_only = args.jobs_only or args.senders_only
    controls = (job_controls if args.jobs_only else sender_controls if args.senders_only
                else controls + job_controls + sender_controls)
    initial_emails = () if selected_only else (
        (SENDER, SUBJECT, BODY),
        ("notifications@calgarylibrary.ca", "Library renewals notice - do not reply",
         "The following items have been successfully renewed. Please note their new "
         "due dates: November 30, 2026."),
    )
    for sender, subject, body in (
        *initial_emails,
        *((sender, subject, body) for _, _, sender, subject, body in controls),
    ):
        msg = Message()
        msg["id"], msg["From"], msg["Subject"] = str(len(messages)), sender, subject
        msg.set_payload(body)
        messages.append(msg)

    with tempfile.TemporaryDirectory() as temporary:
        if args.deployed:
            config = CategoryConfig.__new__(CategoryConfig)
            config.config_dir = ROOT / "config"
            config.config = deployed_policy
            config._loaded_from = str(config.config_dir / "categories.enc")
            config.validate()
        else:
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
        if selected_only:
            for result, (category, action, *_email) in zip(results, controls):
                assert (result["primary_category"], result["action"]) == (category, action), result
                assert result["amount"] == 0 and result["vendor"] == result["date"] == "", result
            assert len(calls) == len(messages), len(calls)
            print("PASS: selected sender/category controls use expected categories and actions.")
            return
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
              "Co-op promotion, insurance cancellation, job and sender/security controls "
              "use correct actions.")


if __name__ == "__main__":
    main()
