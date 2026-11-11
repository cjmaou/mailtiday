from pathlib import Path

import pytest

from testcase import check_two_stage_local as checker
from testcase.generate_prompt_examples import build_source_fallback
from gmail.prompt_manager import FALLBACK_EVIDENCE_POLICY, PromptManager


@pytest.fixture
def deployed(tmp_path, monkeypatch):
    source = tmp_path / "secret"
    source.mkdir()
    (source / "categories.yaml").write_text("categories:\n  CUSTOM: {description: current}\n")
    (source / "prompt_template.txt").write_text("Current template")
    monkeypatch.setattr(checker, "ROOT", tmp_path)
    return {
        "categories.enc": (source / "categories.yaml").read_text(),
        "prompt_template.enc": "Current template",
        "fallback.enc": "Compiled current template",
    }


def test_current_deployment_is_accepted(deployed):
    checker.validate_deployed_sources(deployed, "Compiled current template")


@pytest.mark.parametrize("filename", ["categories.enc", "prompt_template.enc", "fallback.enc"])
def test_stale_deployment_is_rejected_with_rebuild_instruction(deployed, filename):
    deployed[filename] = "Old source"
    with pytest.raises(RuntimeError, match=rf"Stale deployed files: {filename}.*restart"):
        checker.validate_deployed_sources(deployed, "Compiled current template")


def test_equivalent_yaml_serialization_is_accepted(deployed):
    deployed["categories.enc"] = '{"categories": {"CUSTOM": {"description": "current"}}}'
    checker.validate_deployed_sources(deployed, "Compiled current template")


def test_source_test_appends_runtime_policy_exactly_once():
    manager = PromptManager.__new__(PromptManager)
    manager._fallback_prompt = build_source_fallback()
    manager._lookup_table = {}
    prompt = manager.compose_prompt(
        '"Indeed" <donotreply@match.indeed.com>', "A platform recommends a role.", "Job match",
    )
    assert prompt["system"].count(FALLBACK_EVIDENCE_POLICY.strip()) == 1
