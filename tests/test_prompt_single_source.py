from __future__ import annotations

import importlib.util
import shutil
import sys
from email.message import Message
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

import gmail.prompt_loader as prompt_loader
from gmail.prompt_manager import PromptManager

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def enc_mod():
    spec = importlib.util.spec_from_file_location("build_prompts_under_test", ROOT / "scripts" / "build_prompts.py")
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
    return tmp_path, ctx


def _build_all(enc_mod, ctx, only=None):
    for t in enc_mod.select_targets(only):
        assert t.build(ctx), t.key


def test_prompt_loader_has_no_builtin_prompt():
    assert not hasattr(prompt_loader, "DEFAULT_SYSTEM_PROMPT")
    assert not hasattr(prompt_loader, "get_default_prompt")


def test_registry_order_and_keys(enc_mod):
    keys = [t.key for t in enc_mod.TARGETS]
    assert keys.index("prompt_template") < keys.index("classification")
    assert {"categories", "classification", "prompt_template", "bank_templates", "lookup"} <= set(keys)


def test_build_all_creates_every_output(enc_mod, workspace):
    print("TEST: Build every plaintext resource from the authoritative YAML and template.")
    print("EXPECTED: Classification guidance is compiled into readable text without encryption.")
    tmp, ctx = workspace
    _build_all(enc_mod, ctx)
    for t in enc_mod.TARGETS:
        for out in t.outputs:
            assert (ctx.config_dir / out).exists(), out
    tpl = (ctx.config_dir / "prompt_template.txt").read_text()
    assert "{{CATEGORIES}}" in tpl
    fallback = (ctx.config_dir / "classification_prompt.txt").read_text()
    assert "{{CATEGORIES}}" not in fallback
    assert "FINANCE_ALERT" in fallback
    assert not (ctx.config_dir / "fallback.txt").exists()
    print("RESULT: All eleven plaintext outputs were generated; category placeholders were expanded.")


def test_classification_prompt_loader_and_logs_use_the_new_name(enc_mod, workspace, monkeypatch):
    from unittest.mock import Mock
    import gmail.prompt_manager as prompt_manager

    print("TEST: A new classification prompt exists beside an obsolete fallback file.")
    print("EXPECTED: Load the new file, expose classification metadata, and log the real category count.")
    _, ctx = workspace
    _build_all(enc_mod, ctx)
    expected = (ctx.config_dir / "classification_prompt.txt").read_text()
    (ctx.config_dir / "fallback.txt").write_text("OBSOLETE PROMPT MUST NOT BE USED")
    info = Mock()
    monkeypatch.setattr(prompt_manager.logger, "info", info)

    manager = PromptManager(str(ctx.config_dir))
    prompt = manager.compose_prompt("sender@example.invalid", "Current email", "Subject")

    assert manager.get_classification_prompt() == expected
    assert prompt["source"] == "classification"
    assert "OBSOLETE PROMPT" not in prompt["system"]
    stats = manager.get_stats()
    assert stats["has_classification_prompt"]
    assert stats["classification_prompt_chars"] == len(expected)
    messages = [call.args[0] % call.args[1:] for call in info.call_args_list]
    assert any("Loading classification prompt from:" in message for message in messages)
    assert any(f"Categories: {len(manager.get_categories())} loaded" in message for message in messages)
    assert not any("fallback" in message.lower() for message in messages)
    print("RESULT: The renamed resource and accurate category diagnostics are used; legacy content is ignored.")


def test_plaintext_prompt_management_round_trip_without_vault(enc_mod, workspace, monkeypatch):
    from gmail.prompt_secure import PromptSecure
    from scripts.prompt_load import save_to_config

    print("TEST: Source prompt-management helpers read and write plaintext without a vault key.")
    print("EXPECTED: Templates, routing and text survive reload; no encrypted files appear.")
    monkeypatch.setattr("utils.secrets_vault.get_secret", lambda *args: pytest.fail("No prompt key is needed"))
    _, ctx = workspace
    _build_all(enc_mod, ctx)
    manager = PromptManager(str(ctx.config_dir))
    template = {"name": "Custom bank", "targets": ["amount", "vendor", "date", "card_last4"]}
    assert manager.add_template("800", template)
    assert manager.add_mapping("bank.example", "800")
    manager.reload()
    assert manager.template_for_sender("person@bank.example") == template
    assert manager.delete_template("800")
    manager.reload()
    assert manager.template_for_sender("person@bank.example") is None
    assert save_to_config({"system_prompt": "Classify current email only."}, ctx.config_dir)
    assert PromptSecure(str(ctx.config_dir)).get_prompt() == "Classify current email only."
    assert (ctx.config_dir / "classification_prompt.txt").read_text() == "Classify current email only."
    assert not list(ctx.config_dir.glob("*.enc"))
    print("RESULT: Keyless management persisted readable resources and routing changes correctly.")


def test_late_build_failure_preserves_the_entire_previous_deployment(enc_mod, workspace):
    print("TEST: A bank-policy failure occurs after other resources have compiled successfully.")
    print("EXPECTED: None of the previous deployment is replaced with partially built output.")
    _, ctx = workspace
    _build_all(enc_mod, ctx)
    before = {path.name: path.read_bytes() for path in ctx.config_dir.iterdir()}
    policy = yaml.safe_load(ctx.categories_yaml_path.read_text())
    policy["classification_guidance"] = "New guidance that must not be partially deployed."
    policy["bank_templates"]["100"]["enabled"] = "invalid"
    ctx.categories_yaml_path.write_text(yaml.safe_dump(policy))
    with pytest.raises(SystemExit) as result:
        enc_mod.setup(str(ctx.categories_yaml_path))
    assert result.value.code == 1
    assert {path.name: path.read_bytes() for path in ctx.config_dir.iterdir()} == before
    print("RESULT: Late validation failure preserved all previous resource bytes.")


def test_existing_plaintext_template_is_kept_without_authoring_source(enc_mod, workspace):
    tmp, ctx = workspace
    _build_all(enc_mod, ctx, only=["prompt_template"])
    before = (ctx.config_dir / "prompt_template.txt").read_bytes()
    (tmp / "secret" / "prompt_template.txt").unlink()
    _build_all(enc_mod, ctx, only=["prompt_template", "classification"])
    assert (ctx.config_dir / "prompt_template.txt").read_bytes() == before
    assert (ctx.config_dir / "classification_prompt.txt").exists()


def test_missing_template_everywhere_fails(enc_mod, workspace):
    tmp, ctx = workspace
    (tmp / "secret" / "prompt_template.txt").unlink()
    target = enc_mod.select_targets(["prompt_template"])[0]
    assert target.build(ctx) is False


def test_only_selects_subset(enc_mod):
    assert [t.key for t in enc_mod.select_targets(["lookup", "categories"])] == ["categories", "lookup"]


def test_new_text_target_is_one_line(enc_mod, workspace):
    tmp, ctx = workspace
    (tmp / "secret" / "extra.txt").write_text("hello", encoding="utf-8")
    t = enc_mod.make_text_target("extra", "extra.txt", ["secret/extra.txt"], "extra file")
    assert t.build(ctx)
    assert (ctx.config_dir / "extra.txt").read_text() == "hello"


def test_bank_template_scan_skips_non_numeric_json(enc_mod, workspace):
    _, ctx = workspace
    _build_all(enc_mod, ctx)
    (ctx.config_dir / "notes.json").write_text('{"not_a_bank": true}')
    manager = PromptManager(str(ctx.config_dir))
    assert set(manager.get_all_templates()) == set(enc_mod.BANK_TEMPLATE_IDS)


def test_compiled_prompt_prioritizes_promotional_intent(enc_mod, workspace):
    tmp, ctx = workspace
    shutil.copy(ROOT / "secret" / "prompt_template.txt", tmp / "secret" / "prompt_template.txt")
    _build_all(enc_mod, ctx, only=["prompt_template", "categories", "classification"])
    manager = PromptManager.__new__(PromptManager)
    manager._classification_prompt = (ctx.config_dir / "classification_prompt.txt").read_text()
    manager._lookup_table = {}
    manager._bank_prompt_cache = {}
    prompt = manager.compose_prompt(
        "Calgary Co-op <no-reply@links.mycalgarycoop.com>",
        "Earn 3% patronage on prescriptions, even the portion covered by insurance.",
        "Earn 3% on your prescriptions",
    )
    assert prompt["source"] == "classification"
    assert "Classify by the email's purpose, not by isolated topic words" in prompt["system"]
    assert "patronage" in prompt["system"] and "not completed payments" in prompt["system"]
    assert "Purchase confirmation with merchant, date, and masked card number all present" not in prompt["system"]
    assert "Examples:\n" not in prompt["system"]
    assert "SOME MERCHANT NAME" not in prompt["system"]
    assert enc_mod.count_rules(prompt["system"])["categories"] == len(
        yaml.safe_load(ctx.categories_yaml_path.read_text())["categories"]
    )


def test_compiled_classification_schema_has_no_receipt_fields(enc_mod, workspace):
    tmp, ctx = workspace
    shutil.copy(ROOT / "secret" / "prompt_template.txt", tmp / "secret" / "prompt_template.txt")
    _build_all(enc_mod, ctx, only=["prompt_template", "categories", "classification"])
    prompt = (ctx.config_dir / "classification_prompt.txt").read_text()
    assert '"category": "CATEGORY_NAME"' in prompt
    assert '"confidence": 0.0' in prompt
    assert '"reason":' in prompt
    for field in ("amount", "vendor", "date", "card_last4"):
        assert f'"{field}":' not in prompt


@pytest.mark.parametrize("classification_prompt", [None, "Old template: extract all transaction fields.\n{body}"])
def test_runtime_classification_enforces_evidence_even_for_older_prompts(classification_prompt):
    manager = PromptManager.__new__(PromptManager)
    manager._classification_prompt = classification_prompt
    system, _ = manager._build_classification_prompt(
        "Calgary Co-op <no-reply@links.mycalgarycoop.com>",
        "Earn 3% on your prescriptions",
        "Earn 3% patronage on prescriptions.",
    )
    assert "Classify by the email's purpose, not by isolated topic words" in system
    assert "Output exactly category, confidence, reason as JSON" in system
    assert "Never copy example values or example explanations" in system


def test_older_fallback_examples_are_removed_without_removing_category_rules():
    manager = PromptManager.__new__(PromptManager)
    manager._classification_prompt = (
        "Classify intent.\n# 1. FINANCE_TRANSACTION\nPurpose:\nCompleted payments only.\n"
        'Examples:\n- Sample purchase with amount=44.10.\nDefault Action:\nGENERATE\n'
        "Worked example with invented values.\n"
        "--------------------------------------------------\nACTION DEFINITIONS\nKEEP\n"
    )
    system, _ = manager._build_classification_prompt("sender", "subject", "body")
    assert "Completed payments only." in system and "GENERATE" in system
    assert "Sample purchase" not in system and "invented values" not in system
    assert "ACTION DEFINITIONS" in system


def test_invalid_category_policy_is_rejected_before_writing(enc_mod, workspace):
    _, ctx = workspace
    data = yaml.safe_load(ctx.categories_yaml_path.read_text())
    data["overrides"]["force_keep"].append("MARKETING")
    ctx.categories_yaml_path.write_text(yaml.safe_dump(data))
    output = ctx.config_dir / "categories.yaml"
    output.write_bytes(b"existing-policy")
    assert not enc_mod.build_categories(ctx.config_dir, ctx.categories_yaml_path)
    assert output.read_bytes() == b"existing-policy"


def test_requested_insurance_quote_guidance_is_in_compiled_prompt(enc_mod, workspace):
    tmp, ctx = workspace
    shutil.copy(ROOT / "secret" / "prompt_template.txt", tmp / "secret" / "prompt_template.txt")
    _build_all(enc_mod, ctx, only=["prompt_template", "categories", "classification"])
    policy = yaml.safe_load(ctx.categories_yaml_path.read_text())["categories"]
    assert policy["HOME_SERVICES"]["default_action"] == "KEEP"
    assert policy["HOME_SERVICES"]["is_purchase"] is False
    assert "requested home insurance quotes belong to HOME_SERVICES" in policy["MARKETING"]["description"]
    assert "requested home insurance quotes" in policy["HOME_SERVICES"]["description"]
    manager = PromptManager.__new__(PromptManager)
    manager._classification_prompt = (ctx.config_dir / "classification_prompt.txt").read_text()
    manager._lookup_table = {}
    manager._bank_prompt_cache = {}
    prompt = manager.compose_prompt(
        "The Personal",
        "Thank you for getting a home insurance quote from The Personal!\n"
        "Your premium: $294.58/month or $3,535.00/year.\n"
        "Retrieve your quote. Your premium is guaranteed for 55 days.\n"
        "Quote number: UCKX60D6. Quote date: 2026-11-09.",
        "Your property insurance quote UCKX60D6",
    )
    assert prompt["source"] == "classification"
    assert "Home services and requested home insurance quotes" in prompt["system"]
    assert "Unsolicited insurance sales offers remain MARKETING" in prompt["system"]
    assert "a quote validity period alone is not an urgent" in prompt["system"]
    assert "Output exactly category, confidence, reason as JSON" in prompt["system"]
    intact_prompt = manager.compose_prompt(
        "Intact Insurance",
        "Your insurance is just a call away. Home quote # BH15009785.\n"
        "Your residence on West Grove. Total $202.33/month.\n"
        "This quote is valid until December 09, 2026. Pick up right where you left off.\n"
        "Retrieve quote. Let's get you insured! Lock in one of the most competitive rates.",
        "Your home insurance quote BH15009785",
    )
    assert intact_prompt["source"] == "classification"
    assert "home quote number" in intact_prompt["system"]
    assert "retrieve/resume-quote step" in intact_prompt["system"]
    assert "Let's get you insured" in intact_prompt["system"]


def test_job_board_matches_are_distinct_from_direct_job_correspondence(enc_mod, workspace):
    tmp, ctx = workspace
    shutil.copy(ROOT / "secret" / "prompt_template.txt", tmp / "secret" / "prompt_template.txt")
    _build_all(enc_mod, ctx, only=["prompt_template", "categories", "classification"])
    policy = yaml.safe_load(ctx.categories_yaml_path.read_text())["categories"]
    assert policy["JOB_SEARCH"]["default_action"] == "READ"
    assert policy["JOB"]["default_action"] == "KEEP"
    prompt = (ctx.config_dir / "classification_prompt.txt").read_text()
    assert "JOB_SEARCH" in prompt
    assert "strong match" in prompt
    assert "a platform recommends an advertised opening at ANOTHER" in prompt
    assert "Interview invitations, interview scheduling" in prompt
    assert "existing workplace relationship" in prompt
    assert "Interview invitations relayed by Indeed" in prompt or "interview invitations relayed by Indeed" in prompt
    guidance = yaml.safe_load(ctx.categories_yaml_path.read_text())["classification_guidance"]
    assert prompt.count(guidance.strip()) == 1


def test_optional_classification_guidance_is_yaml_driven(enc_mod, workspace):
    _, ctx = workspace
    data = yaml.safe_load(ctx.categories_yaml_path.read_text())
    data["classification_guidance"] = "Custom guidance from the author's YAML policy."
    ctx.categories_yaml_path.write_text(yaml.safe_dump(data))
    _build_all(enc_mod, ctx, only=["prompt_template", "categories", "classification"])
    prompt = (ctx.config_dir / "classification_prompt.txt").read_text()
    assert prompt.count(data["classification_guidance"]) == 1
    del data["classification_guidance"]
    ctx.categories_yaml_path.write_text(yaml.safe_dump(data))
    _build_all(enc_mod, ctx, only=["categories", "classification"])
    prompt = (ctx.config_dir / "classification_prompt.txt").read_text()
    assert "Custom guidance" not in prompt


@pytest.mark.parametrize("action", ["READ", "KEEP", "GENERATE"])
def test_yaml_only_category_update_reaches_prompt_classifier_and_picker(
    enc_mod, workspace, monkeypatch, action,
):
    import gmail.classify as classify
    from gmail.category_config import CategoryConfig
    from gmail.category_normalizer import normalize_category
    from telegram_agent import TelegramAgent

    tmp, ctx = workspace
    category = {
        "description": "A newly configured event notification.",
        "default_action": action, "requires_action": action == "KEEP",
        "is_purchase": action == "GENERATE",
    }
    if action == "GENERATE":
        category["receipt_type"] = "PURCHASE"
    data = {
        "categories": {
            "OTHER": {"description": "Unrecognized.", "default_action": "KEEP",
                      "requires_action": True, "is_purchase": False},
            "NEW_CATEGORY": category,
        },
        "classification_guidance": "Use NEW_CATEGORY for this newly configured event.",
        "category_aliases": {"EVENT_NOTICE": "NEW_CATEGORY"},
        "overrides": {
            "generate_categories": ["NEW_CATEGORY"] if action == "GENERATE" else [],
            "force_read": ["NEW_CATEGORY"] if action == "READ" else [],
        },
    }
    ctx.categories_yaml_path.write_text(yaml.safe_dump(data))
    shutil.copy(ROOT / "secret" / "prompt_template.txt", tmp / "secret" / "prompt_template.txt")
    _build_all(enc_mod, ctx, only=["prompt_template", "categories", "classification"])
    config = CategoryConfig(str(ctx.config_dir))
    assert config.get_loaded_from() == str(ctx.config_dir / "categories.yaml")
    assert normalize_category("EVENT_NOTICE", config) == ("NEW_CATEGORY", "alias")
    manager = PromptManager.__new__(PromptManager)
    manager.config_dir = ctx.config_dir
    manager._categories = config.config
    manager._lookup_table = {}
    manager._bank_prompt_cache = {}
    manager._classification_prompt = (ctx.config_dir / "classification_prompt.txt").read_text()
    assert data["classification_guidance"] in manager._classification_prompt
    assert category["description"] in manager._classification_prompt
    monkeypatch.setattr(classify, "get_category_config", lambda: config)
    monkeypatch.setattr("gmail.category_config.get_category_config", lambda: config)
    monkeypatch.setattr(classify, "get_prompt_manager", lambda: manager)
    monkeypatch.setattr(classify, "check_user_rules", lambda *a, **kw: None)
    monkeypatch.setattr(classify, "_structured_cache", SimpleNamespace(
        get=lambda *a: (None, None), get_stats=lambda: {},
    ))
    monkeypatch.setattr(classify, "get_prompt_learner", lambda: SimpleNamespace(
        learn_from_email=lambda **kw: None, get_stats=lambda: {},
    ))
    monkeypatch.setenv("GMAIL_SELF_LEARN", "false")
    calls = []

    def generate(prompt):
        calls.append(prompt)
        if len(calls) == 1:
            return {"category": "EVENT_NOTICE", "confidence": 1.0, "reason": "Configured event"}
        return {"amount": 25.0, "vendor": "Example Store", "date": "2026-11-10", "card_last4": "1234"}

    msg = Message()
    msg["id"], msg["From"], msg["Subject"] = "config-only", "sender@example.com", "Event notice"
    msg.set_payload("A purchase of $25.00 at Example Store on November 10, 2026. Card ending in 1234.")
    item, = classify.create_classify_node(SimpleNamespace(generate=generate))({
        "raw_messages": [msg],
    })["classified"]
    assert item["primary_category"] == "NEW_CATEGORY"
    assert item["action"] == action.lower()
    assert len(calls) == (2 if action == "GENERATE" else 1)
    agent = TelegramAgent.__new__(TelegramAgent)
    assert agent._category_names() == ["NEW_CATEGORY", "OTHER"]
    keyboard = agent._category_choice_keyboard("config-only")
    assert any(button.text == "NEW_CATEGORY" for row in keyboard.inline_keyboard for button in row)


def test_invalid_classification_guidance_is_rejected(enc_mod, workspace):
    _, ctx = workspace
    data = yaml.safe_load(ctx.categories_yaml_path.read_text())
    data["classification_guidance"] = ["Not text"]
    ctx.categories_yaml_path.write_text(yaml.safe_dump(data))
    assert not enc_mod.build_categories(ctx.config_dir, ctx.categories_yaml_path)


def test_insurance_cancellation_guidance_is_in_compiled_category_prompt(enc_mod, workspace):
    tmp, ctx = workspace
    shutil.copy(ROOT / "secret" / "prompt_template.txt", tmp / "secret" / "prompt_template.txt")
    _build_all(enc_mod, ctx, only=["prompt_template", "categories", "classification"])
    policy = yaml.safe_load(ctx.categories_yaml_path.read_text())
    for name in ("FINANCE_BILL", "URGENT_ACTION_REQUIRED", "LIBRARY_ACCOUNT"):
        assert policy["categories"][name]["default_action"] == "KEEP"
        assert name in policy["overrides"]["force_keep"]
    prompt = (ctx.config_dir / "classification_prompt.txt").read_text()
    assert "Insurance policy cancellation letters" in prompt
    assert "takes priority over FINANCE_BILL" in prompt
    assert "A demand for money already owed is NOT a discount" in prompt
    assert "Exclude existing-policy renewal" in prompt
    assert "Automated/Please Do Not Reply" in prompt
    assert "Default Action:" not in prompt
    assert "--------------------------------------------------" not in prompt
    assert "successful automatic renewals" in prompt
    assert "contact us as soon as possible" in prompt
    assert "No payment details" in prompt


def test_compiled_prompt_preserves_every_yaml_description_once(enc_mod, workspace):
    tmp, ctx = workspace
    shutil.copy(ROOT / "secret" / "prompt_template.txt", tmp / "secret" / "prompt_template.txt")
    _build_all(enc_mod, ctx, only=["prompt_template", "categories", "classification"])
    prompt = (ctx.config_dir / "classification_prompt.txt").read_text()
    for metadata in yaml.safe_load(ctx.categories_yaml_path.read_text())["categories"].values():
        assert prompt.count(metadata["description"].strip()) == 1
