from __future__ import annotations
# utils/llm_utils.py
"""
LLM client utilities - supports Ollama (HTTP) and local llama.cpp.
Backend is selected at instantiation time via LLM_BACKEND in .env:
  - "local" / "llama" / "llamacpp" → llm.local_llama_client.LocalLLamaClient
  - "ollama" (default)             → Ollama HTTP API
"""

import logging
import os
import sys
import requests

from utils.env_loader import load_project_env  # noqa: F401
from utils.prompt_guard import guarded_generate
from utils.ai_trace import trace_event
from utils.runtime_mode import is_compiled_release

logger = logging.getLogger(__name__)


class LLMClient:
    """
    Unified LLM client. Delegates to the correct backend at init time
    based on LLM_BACKEND — fails hard if the requested backend is unavailable.
    """

    def __init__(self, settings):
        self.settings  = settings
        self.model     = settings.llm_model or "qwen2.5:1.5b"
        self.backend   = os.getenv("LLM_BACKEND", "ollama").lower()

        if (is_compiled_release() or os.getenv("GMAIL_AGENT_COMPILED") == "1") and self.backend not in ("local", "llama", "llamacpp"):
            raise RuntimeError("The release requires the approved local LLM backend.")
        if self.backend in ("local", "llama", "llamacpp"):
            self._init_local()
        else:
            self._init_ollama()

    # ── Backend initialisers ──────────────────────────────────────────────

    def _init_local(self) -> None:
        """Initialise the local llama.cpp backend. Hard-fails if unavailable."""
        try:
            from llm.local_llama_client import LocalLLamaClient  # correct casing
        except ImportError as exc:
            logger.critical(
                f"❌ LLM_BACKEND=local but local_llama_client cannot be imported: {exc}\n"
                f"   Fix the import error in llm/local_llama_client.py and restart."
            )
            sys.exit(1)

        self._local_client = LocalLLamaClient(self.settings)

        if not self._local_client.is_available():
            logger.critical(
                f"❌ LLM_BACKEND=local but model is not available.\n"
                f"   Check LLAMA_MODEL_PATH in .env: "
                f"{os.getenv('LLAMA_MODEL_PATH', '(not set)')}"
            )
            sys.exit(1)

        logger.debug(
            f"🤖 LLMClient initialized: local llama.cpp  "
            f"model={os.getenv('LLAMA_MODEL_PATH', '(path from settings)')}"
        )

    def _init_ollama(self) -> None:
        """Initialise the Ollama HTTP backend."""
        self._local_client = None
        self.base_url      = "http://localhost:11434"
        logger.debug(f"🤖 LLMClient initialized: Ollama {self.base_url}  model={self.model}")

    # ── Public API ────────────────────────────────────────────────────────

    def generate(self, prompt: str, **kwargs) -> str:
        if self._local_client is not None:
            return self._local_client.generate(prompt, **kwargs)
        return guarded_generate(
            prompt, lambda prepared: self._generate_ollama(prepared, **kwargs),
            backend="ollama", model=self.model,
        )

    def is_available(self) -> bool:
        if self._local_client is not None:
            return self._local_client.is_available()
        try:
            response = requests.get(f"{self.base_url}/api/tags", timeout=5)
            return response.status_code == 200
        except Exception:
            return False

    # ── Ollama internals ──────────────────────────────────────────────────

    def _generate_ollama(self, prompt: str, **kwargs) -> str:
        url  = f"{self.base_url}/api/generate"
        data = {
            "model":  self.model,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": kwargs.get("temperature", 0.0),
                "num_predict": kwargs.get("max_tokens", 1024),
                "num_ctx":     4096,
            },
        }
        trace_event("LLM INPUT", request=data)
        response = requests.post(url, json=data, timeout=120)
        response.raise_for_status()
        text = response.json().get("response", "")
        trace_event("LLM OUTPUT RAW", text=text)
        return text


def get_llm_client(settings) -> LLMClient:
    """Factory — returns a fully initialised LLMClient."""
    return LLMClient(settings)