from __future__ import annotations
# utils/llm_utils.py - Updated to support both backends
"""
LLM client utilities - supports Ollama (HTTP) and local llama.cpp.
"""

import logging
import os
import json
import requests
from typing import Optional, Dict, Any

logger = logging.getLogger(__name__)


class LLMClient:
    """LLM client that communicates with Ollama via HTTP."""
    
    def __init__(self, settings):
        self.settings = settings
        self.host = settings.llm_host or "localhost"
        self.port = settings.llm_port or 11434
        self.model = settings.llm_model or "llama2"
        self.base_url = f"http://{self.host}:{self.port}"
        logger.info(f"🤖 LLMClient initialized: {self.base_url} model={self.model}")
    
    def generate(self, prompt: str, **kwargs) -> str:
        """Generate a response from the LLM."""
        try:
            # Check backend configuration
            backend = os.getenv("LLM_BACKEND", "ollama").lower()
            if backend == "local" or backend == "llama":
                from llm.local_llama_client import LocalLLamaClient
                client = LocalLLamaClient(self.settings)
                if client.is_available():
                    return client.generate(prompt, **kwargs)
                else:
                    logger.warning("Local LLM not available, falling back to Ollama")
            
            # Ollama backend
            return self._generate_ollama(prompt, **kwargs)
        except Exception as e:
            logger.error(f"LLM generation error: {e}")
            return self._fallback_response(prompt)
    
    def _generate_ollama(self, prompt: str, **kwargs) -> str:
        """Generate using Ollama HTTP API."""
        url = f"{self.base_url}/api/generate"
        
        # Extract parameters
        temperature = kwargs.get("temperature", 0.0)
        max_tokens = kwargs.get("max_tokens", 1024)
        
        data = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
                "num_ctx": 4096,
            }
        }
        
        response = requests.post(url, json=data, timeout=120)
        response.raise_for_status()
        result = response.json()
        return result.get("response", "")
    
    def _fallback_response(self, prompt: str) -> str:
        """Return a fallback response when LLM is unavailable."""
        logger.warning("⚠️ Using fallback response (LLM unavailable)")
        return '{"category": "OTHER", "action": "KEEP", "reason": "LLM unavailable, defaulting to keep"}'
    
    def is_available(self) -> bool:
        """Check if the LLM is available."""
        try:
            response = requests.get(f"{self.base_url}/api/tags", timeout=5)
            return response.status_code == 200
        except Exception:
            return False


def get_llm_client(settings) -> LLMClient:
    """Get an LLM client instance."""
    return LLMClient(settings)