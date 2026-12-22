from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest
import yaml
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from gmail.prompt_manager import PromptManager
from gmail.regional_catalog import save_profile, selected_profile
from scripts import build_prompts

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def resources(tmp_path):
    destination = tmp_path / "config"
    build_prompts.setup(str(ROOT / "secret" / "categories.yaml"), output_dir=destination)
    return destination


def test_profiles_preserve_policy_and_select_only_regional_guidance(resources):
    legacy = PromptManager(str(resources), profile="legacy")
    core = PromptManager(str(resources), profile="core")
    canada = PromptManager(str(resources), profile="canada")
    us = PromptManager(str(resources), profile="us")
    both = PromptManager(str(resources), profile="canada-us")
    prompts = {name: manager.get_classification_prompt() for name, manager in (
        ("legacy", legacy), ("core", core), ("canada", canada), ("us", us), ("both", both),
    )}
    assert prompts["legacy"] == (resources / "classification_prompt.txt").read_text()
    assert "Sender: City of Calgary" not in prompts["core"]
    assert "Sender: City of Calgary" in prompts["canada"]
    assert "Sender: City of Calgary" in prompts["both"]
    assert "Sender: A US municipal service" not in prompts["canada"]
    assert "Sender: A US municipal service" in prompts["us"]
    assert "Sender: A US municipal service" in prompts["both"]
    assert len(prompts["core"]) < len(prompts["legacy"])
    assert len(prompts["canada"]) < len(prompts["legacy"])
    assert "Sender: LinkedIn Jobs." in prompts["legacy"]
    assert all("Sender: LinkedIn Jobs." not in prompts[name] for name in ("core", "canada", "us", "both"))
    for manager in (core, canada, us, both):
        assert manager._categories == legacy._categories
        assert manager._categories["overrides"] == legacy._categories["overrides"]
        assert manager.template_for_sender("alerts@td.com") is None
    assert legacy.template_for_sender("alerts@td.com")["name"] == "TD Bank"


def test_actual_model_input_uses_the_selected_catalog_and_generic_extraction(resources, monkeypatch):
    import gmail.classify as classify
    import gmail.category_config as category_config

    manager = PromptManager(str(resources), profile="us")
    monkeypatch.setattr(classify, "get_prompt_manager", lambda: manager)
    monkeypatch.setattr(category_config, "get_category_config", lambda *_args: category_config.CategoryConfig(str(resources)))
    prompt = classify._build_classification_prompt("alerts@td.com", "Notice", "Test message")
    assert "Sender: A US municipal service" in prompt
    assert "Sender: City of Calgary" not in prompt
    assert "Government, identity, tax and security notices" in prompt
    receipt = classify._build_classification_prompt("alerts@td.com", "Receipt", "Test payment", "FINANCE_EXPENSE")
    assert "Sender-specific extraction guidance" not in receipt
    assert "Extract receipt fields from the CURRENT EMAIL only" in receipt


def test_policy_revision_mismatch_stops_regional_processing(resources, monkeypatch):
    import gmail.category_config as category_config

    manager = PromptManager(str(resources), profile="core")
    other = category_config.CategoryConfig(str(resources))
    other.config = {**other.config, "changed": True}
    monkeypatch.setattr(category_config, "get_category_config", lambda *_args: other)
    with pytest.raises(RuntimeError, match="restart"):
        manager.compose_prompt("sender@example.test", "body")


def test_bank_membership_requires_enabled_matching_resources(resources):
    path = resources / "categories.yaml"
    policy = yaml.safe_load(path.read_text())
    policy["regional_catalogs"]["canada"]["bank_templates"] = ["100"]
    path.write_text(yaml.safe_dump(policy))
    canada = PromptManager(str(resources), profile="canada")
    assert canada.template_for_sender("alerts@td.com")["name"] == "TD Bank"
    assert PromptManager(str(resources), profile="us").template_for_sender("alerts@td.com") is None
    (resources / "100.json").unlink()
    with pytest.raises(ValueError, match="missing or mismatched"):
        PromptManager(str(resources), profile="canada")
    policy["regional_catalogs"]["canada"]["bank_templates"] = ["200"]
    path.write_text(yaml.safe_dump(policy))
    with pytest.raises(ValueError, match="bank membership"):
        PromptManager(str(resources), profile="canada")


@pytest.mark.parametrize("change", ["prompt", "lookup", "metadata"])
def test_regional_profile_rejects_mismatched_resources(resources, change):
    if change == "prompt":
        (resources / "classification_prompt.txt").write_text("different revision")
    elif change == "lookup":
        (resources / "lookup.json").write_text("{}")
    else:
        path = resources / "categories.yaml"
        policy = yaml.safe_load(path.read_text())
        del policy["regional_catalogs"]
        path.write_text(yaml.safe_dump(policy))
    with pytest.raises(ValueError):
        PromptManager(str(resources), profile="core")


def test_profile_file_is_explicit_and_invalid_selection_fails(tmp_path):
    assert selected_profile(tmp_path) == "legacy"
    path = save_profile("canada-us", tmp_path)
    assert selected_profile(tmp_path) == "canada-us"
    path.write_text('{"profile": "unknown"}')
    with pytest.raises(ValueError, match="Invalid catalog profile"):
        selected_profile(tmp_path)


def test_regional_resources_are_read_only_and_failed_reload_preserves_state(resources):
    manager = PromptManager(str(resources), profile="core")
    previous_prompt = manager.get_classification_prompt()
    before = (resources / "lookup.json").read_bytes()
    assert not manager.add_mapping("other.example", "100")
    assert (resources / "lookup.json").read_bytes() == before
    (resources / "classification_prompt.txt").write_text("different revision")
    with pytest.raises(RuntimeError, match="Restart"):
        manager.reload()
    assert manager.get_classification_prompt() == previous_prompt


def test_prompt_builder_refuses_to_edit_signed_resources(resources):
    (resources / "manifest.json").write_text("{}")
    with pytest.raises(RuntimeError, match="read-only"):
        build_prompts.setup(str(ROOT / "secret" / "categories.yaml"), output_dir=resources)


def test_builder_rejects_missing_or_duplicate_regional_fragments(tmp_path):
    source = tmp_path / "secret"
    source.mkdir()
    shutil.copy(ROOT / "secret" / "categories.yaml", source / "categories.yaml")
    shutil.copytree(ROOT / "secret" / "categories", source / "categories")
    overlay = source / "categories" / "canada.yaml"
    content = yaml.safe_load(overlay.read_text())
    content["fragments"].append(content["fragments"][0])
    overlay.write_text(yaml.safe_dump(content))
    with pytest.raises(SystemExit):
        build_prompts.setup(str(source / "categories.yaml"), output_dir=tmp_path / "output")
    overlay.write_text("fragments: []\nfragments: []\nadditional_guidance: ''\nbank_templates: []\n")
    with pytest.raises(SystemExit):
        build_prompts.setup(str(source / "categories.yaml"), output_dir=tmp_path / "output")
    content["fragments"] = ["missing fragment"]
    overlay.write_text(yaml.safe_dump(content))
    with pytest.raises(SystemExit):
        build_prompts.setup(str(source / "categories.yaml"), output_dir=tmp_path / "output")


def test_profile_configuration_is_validated_before_persistence(resources, tmp_path, monkeypatch, capsys):
    import release_main

    data_dir = resources.parent
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(data_dir))
    running_manager = PromptManager(str(resources))
    monkeypatch.setattr(release_main, "configure_runtime", lambda **kwargs: data_dir)
    monkeypatch.setattr(release_main, "stage_prompts", lambda _: None)
    monkeypatch.setattr(sys, "argv", ["mailtiday", "--catalog-profile", "canada"])
    release_main.main()
    assert selected_profile(data_dir) == "canada"
    assert running_manager.catalog_profile == "legacy"
    assert PromptManager(str(resources)).catalog_profile == "canada"
    assert "Restart" in capsys.readouterr().out
    (resources / "classification_prompt.txt").unlink()
    monkeypatch.setattr(sys, "argv", ["mailtiday", "--catalog-profile", "us"])
    with pytest.raises(SystemExit):
        release_main.main()
    assert selected_profile(data_dir) == "canada"


def test_signed_regional_resources_and_legacy_bundle_compatibility(resources, tmp_path, monkeypatch):
    import utils.resource_bundle as bundle

    key = Ed25519PrivateKey.generate()
    public_key = key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw,
    ).hex()
    monkeypatch.setattr(bundle, "_public_key_hex", lambda: public_key)
    archive = tmp_path / "resources.bundle"
    bundle.build_resource_bundle(resources, archive, "regional", key)
    installed = tmp_path / "installed"
    bundle.install_resource_bundle(archive, installed, require_complete=True)
    monkeypatch.setenv("GMAIL_AGENT_COMPILED", "1")
    assert PromptManager(str(installed), profile="canada").get_classification_prompt()
    path = installed / "categories.yaml"
    path.write_text(path.read_text() + "\n# tampered\n")
    with pytest.raises(ValueError, match="checksum mismatch"):
        PromptManager(str(installed), profile="canada")
    monkeypatch.delenv("GMAIL_AGENT_COMPILED")

    old_policy = yaml.safe_load((resources / "categories.yaml").read_text())
    del old_policy["regional_catalogs"]
    (resources / "categories.yaml").write_text(yaml.safe_dump(old_policy))
    bundle.build_resource_bundle(resources, archive, "legacy", key)
    bundle.install_resource_bundle(archive, installed, require_complete=True)
    monkeypatch.setenv("GMAIL_AGENT_COMPILED", "1")
    assert PromptManager(str(installed), profile="legacy").get_classification_prompt()
    with pytest.raises(ValueError, match="missing or invalid"):
        PromptManager(str(installed), profile="canada")
