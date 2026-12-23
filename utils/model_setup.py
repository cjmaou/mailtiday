from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import ssl
import tempfile
import time
from types import SimpleNamespace
from urllib.parse import urlparse
from urllib.request import urlopen

import certifi

from utils.runtime_paths import resolve_model_path


RELEASE_MODEL_SHA256 = "65b8fcd92af6b4fefa935c625d1ac27ea29dcb6ee14589c55a8f115ceaaa1423"


def validate_model_file(path: Path, expected_sha256: str = "") -> str:
    if expected_sha256 and not re.fullmatch(r"[0-9a-fA-F]{64}", expected_sha256):
        raise ValueError("LLM_MODEL_SHA256 must contain exactly 64 hexadecimal characters")
    with path.open("rb") as stream:
        if stream.read(4) != b"GGUF":
            raise ValueError(f"Not a GGUF model (possibly an incomplete download or HTML page): {path}")
        stream.seek(0)
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if expected_sha256 and digest != expected_sha256.lower():
        raise ValueError(f"Model SHA-256 mismatch: {path}")
    return digest


def _print_download_progress(received: int, total: int | None) -> None:
    progress = f"{received / (1024 * 1024):.1f} MiB"
    if total is not None and total > 0:
        progress += f" / {total / (1024 * 1024):.1f} MiB ({received / total:.1%})"
    print(f"Model download: {progress}", flush=True)


def ensure_model(base_dir: Path, *, download: bool) -> Path:
    path = resolve_model_path(base_dir)
    expected = (RELEASE_MODEL_SHA256 if os.getenv("GMAIL_AGENT_COMPILED") == "1"
                else os.getenv("LLM_MODEL_SHA256", "").strip())
    if path.exists():
        validate_model_file(path, expected)
        return path
    if not download:
        raise FileNotFoundError(f"Model missing: {path}. Run --install to download it.")
    url = os.getenv("LLM_MODEL_URL", "").strip()
    if urlparse(url).scheme != "https" or not urlparse(url).netloc:
        raise ValueError("Set LLM_MODEL_URL to an HTTPS GGUF download URL in the user .env")
    if expected and not re.fullmatch(r"[0-9a-fA-F]{64}", expected):
        raise ValueError("LLM_MODEL_SHA256 must contain exactly 64 hexadecimal characters")
    path.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading model to {path} (this may take several minutes)...", flush=True)
    temporary = None
    try:
        # Embedded Python cannot rely on the build machine's OpenSSL CA path.
        context = ssl.create_default_context(cafile=certifi.where())
        with urlopen(url, timeout=60, context=context) as response:
            if urlparse(response.geturl()).scheme != "https":
                raise ValueError("Refusing a model download redirected to non-HTTPS")
            length = response.headers.get("Content-Length")
            total = int(length) if length is not None else None
            received = 0
            last_progress = time.monotonic()
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name + ".", suffix=".part",
                                             delete=False) as output:
                temporary = Path(output.name)
                while chunk := response.read(1024 * 1024):
                    output.write(chunk)
                    received += len(chunk)
                    now = time.monotonic()
                    if now - last_progress >= 1.0:
                        _print_download_progress(received, total)
                        last_progress = now
            if total is not None and received != total:
                raise ValueError(f"Incomplete model download: received {received} of {length} bytes")
            _print_download_progress(received, total)
        print("Download finished. Verifying model file and SHA-256 checksum...", flush=True)
        validate_model_file(temporary, expected)
        # Publish atomically without replacing a model installed by a parallel setup.
        try:
            os.link(temporary, path)
        except FileExistsError:
            validate_model_file(path, expected)
        print(f"Model file ready: {path}", flush=True)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return path


def verify_model(base_dir: Path) -> dict[str, str]:
    """Use the application client without its success-shaped generation fallback."""
    from llm.local_llama_client import LocalLLamaClient

    path = resolve_model_path(base_dir)
    client = LocalLLamaClient(SimpleNamespace(base_dir=base_dir))
    try:
        if not client.is_available():
            raise RuntimeError(f"llama.cpp could not load {path}; see the model-loading error above")
        text = client._run_completion(
            "<|im_start|>user\nSay hello.<|im_end|>\n<|im_start|>assistant\n",
            max_tokens=32, temperature=0.0, stop=["<|im_end|>", "<|endoftext|>"],
            repeat_penalty=client.repeat_penalty, top_p=client.top_p,
        )
        if not text:
            raise RuntimeError("Model loaded but inference returned no text")
        return {"status": "ok", "model_path": str(path), "response": text}
    finally:
        if client.model is not None:
            client.model.close()
