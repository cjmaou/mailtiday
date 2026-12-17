import pytest

from testcase import check_two_stage_local as checker
from testcase.generate_prompt_examples import build_source_classification_prompt
from gmail.prompt_manager import CLASSIFICATION_EVIDENCE_POLICY, PromptManager


@pytest.fixture
def deployed(tmp_path, monkeypatch):
    source = tmp_path / "secret"
    source.mkdir()
    (source / "categories.yaml").write_text("categories:\n  CUSTOM: {description: current}\n")
    (source / "prompt_template.txt").write_text("Current template")
    monkeypatch.setattr(checker, "ROOT", tmp_path)
    return {
        "categories.yaml": (source / "categories.yaml").read_text(),
        "prompt_template.txt": "Current template",
        "classification_prompt.txt": "Compiled current template",
        "100.json": '{"name": "Current bank", "enabled": true}',
        "lookup.json": '{"td.com": "100"}',
    }


def test_current_deployment_is_accepted(deployed):
    checker.validate_deployed_sources(deployed, deployed.copy())


@pytest.mark.parametrize("filename", ["categories.yaml", "prompt_template.txt", "classification_prompt.txt",
                                    "100.json", "lookup.json"])
def test_stale_deployment_is_rejected_with_rebuild_instruction(deployed, filename):
    expected = deployed.copy()
    deployed[filename] = '"Old source"' if filename in ("100.json", "lookup.json") else "Old source"
    with pytest.raises(RuntimeError, match=rf"Stale deployed files: {filename}.*restart"):
        checker.validate_deployed_sources(deployed, expected)


def test_equivalent_yaml_serialization_is_accepted(deployed):
    expected = deployed.copy()
    deployed["categories.yaml"] = '{"categories": {"CUSTOM": {"description": "current"}}}'
    checker.validate_deployed_sources(deployed, expected)


def test_equivalent_json_serialization_is_accepted(deployed):
    expected = deployed.copy()
    deployed["100.json"] = '{ "enabled": true, "name": "Current bank" }'
    checker.validate_deployed_sources(deployed, expected)


def test_source_test_appends_runtime_policy_exactly_once():
    manager = PromptManager.__new__(PromptManager)
    manager._classification_prompt = build_source_classification_prompt()
    manager._lookup_table = {}
    prompt = manager.compose_prompt(
        '"Indeed" <donotreply@match.indeed.com>', "A platform recommends a role.", "Job match",
    )
    assert prompt["system"].count(CLASSIFICATION_EVIDENCE_POLICY.strip()) == 1
