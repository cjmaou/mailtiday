from unittest.mock import Mock
from types import SimpleNamespace

import pytest

from llm.local_llama_client import LocalLLamaClient


@pytest.mark.parametrize("configured,expected", [
    (None, 8192), ("", 8192), ("invalid", 8192), ("256", 8192),
    ("4096", 4096), ("16384", 16384),
])
def test_context_default_and_explicit_overrides(monkeypatch, configured, expected):
    if configured is None:
        monkeypatch.delenv("LLAMA_CONTEXT_LENGTH", raising=False)
    else:
        monkeypatch.setenv("LLAMA_CONTEXT_LENGTH", configured)
    monkeypatch.setattr(LocalLLamaClient, "_resolve_model_path", lambda self: None)
    monkeypatch.setattr(LocalLLamaClient, "_initialize", lambda self: False)
    client = LocalLLamaClient(SimpleNamespace())
    assert client.context_length == expected


def client_with_model(model):
    client = LocalLLamaClient.__new__(LocalLLamaClient)
    client._initialized = True
    client.model = model
    client.temperature = 0.0
    client.repeat_penalty = 1.1
    client.top_p = 0.9
    return client


def test_fenced_json_does_not_trigger_empty_completion_retry():
    output = '\n```json\n{"category": "MARKETING"}\n```'

    def completion(prompt, **kwargs):
        text = output
        for stop in kwargs["stop"]:
            text = text.split(stop)[0]
        return {"choices": [{"text": text, "finish_reason": "stop"}]}

    model = Mock(side_effect=completion)
    result = client_with_model(model).generate(
        "<|im_start|>user\nReturn JSON<|im_end|>\n<|im_start|>assistant\n",
    )
    assert result == output.strip()
    assert model.call_count == 1
    assert model.call_args.args[0].endswith("<|im_start|>assistant\n")
    assert "```" not in model.call_args.kwargs["stop"]


def test_explicit_stop_sequences_are_preserved():
    model = Mock(return_value={"choices": [{"text": "ok"}]})
    assert client_with_model(model).generate("Hello", stop=["END"]) == "ok"
    assert model.call_args.kwargs["stop"] == ["END"]
    assert model.call_args.args[0].endswith("<|im_start|>assistant\n")


def test_json_prefill_preserves_assistant_role_newline():
    model = Mock(side_effect=[
        {"choices": [{"text": "", "finish_reason": "stop"}]},
        {"choices": [{"text": "", "finish_reason": "stop"}]},
        {"choices": [{"text": '"category": "OTHER"}', "finish_reason": "stop"}]},
    ])
    result = client_with_model(model).generate(
        '<|im_start|>user\nReturn JSON<|im_end|>\n<|im_start|>assistant\n',
    )
    assert result == '{"category": "OTHER"}'
    assert model.call_args.args[0].endswith("<|im_start|>assistant\n{")


@pytest.mark.parametrize("configured", ["llm/model.gguf", "~/models/model.gguf", "/tmp/model.gguf"])
def test_model_paths_resolve_independently_of_working_directory(monkeypatch, tmp_path, configured):
    from pathlib import Path

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("LLAMA_MODEL_PATH", configured)
    monkeypatch.setattr(LocalLLamaClient, "_initialize", lambda self: False)
    monkeypatch.chdir(tmp_path)
    base = tmp_path / "agent"
    expected = (
        base / configured if configured.startswith("llm/")
        else tmp_path / "models/model.gguf" if configured.startswith("~/")
        else Path(configured)
    )
    client = LocalLLamaClient(SimpleNamespace(base_dir=base))
    assert client._model_path == str(expected)
