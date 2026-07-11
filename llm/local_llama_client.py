"""Local LLM client using llama-cpp-python with optimized settings."""

import logging
import os
import time
from pathlib import Path
from typing import Optional, Dict, Any

logger = logging.getLogger(__name__)


class LocalLLamaClient:
    """Local LLM client using llama-cpp-python with optimized settings."""
    
    def __init__(self, settings):
        self.settings = settings
        self.model = None
        self._initialized = False
        self._model_path = None
        
        # Configuration from settings/.env
        self.model_path = os.getenv("LLAMA_MODEL_PATH", "")
        self.context_length = self._safe_int_env("LLAMA_CONTEXT_LENGTH", 4096, minimum=512)
        self.threads = self._safe_int_env("LLAMA_THREADS", os.cpu_count() or 4, minimum=1)
        self.temperature = float(os.getenv("LLAMA_TEMPERATURE", "0.1"))
        self.repeat_penalty = float(os.getenv("LLAMA_REPEAT_PENALTY", "1.1"))
        self.top_p = float(os.getenv("LLAMA_TOP_P", "0.9"))
        
        # Determine model path
        self._resolve_model_path()
        
        # Initialize
        self._initialize()
    
    @staticmethod
    def _safe_int_env(name: str, default: int, minimum: int = 1) -> int:
        """Parse an int env var, falling back to `default` if unset/invalid/below `minimum`.

        This guards against footguns like LLAMA_THREADS=0 in a .env file, which
        llama.cpp will happily accept and then silently generate empty output
        for every prompt (no compute threads = no tokens produced, no exception).
        """
        raw = os.getenv(name)
        if raw is None or raw.strip() == "":
            value = default
        else:
            try:
                value = int(raw)
            except ValueError:
                logger.warning(f"⚠️ Invalid value for {name}={raw!r}, using default {default}")
                value = default

        if value < minimum:
            logger.warning(
                f"⚠️ {name}={value} is below minimum ({minimum}); "
                f"this can cause silent empty generations. Using {default} instead."
            )
            value = default if default >= minimum else minimum

        return value

    def _resolve_model_path(self):
        """Resolve the model path from settings or environment."""
        if self.model_path:
            path = Path(self.model_path)
        else:
            # Default paths
            base_dir = Path(self.settings.base_dir)
            path = base_dir / "llm" / "qwen2.5-1.5b-instruct-q4_k_m.gguf"
        
        # Check if path exists, try common variations
        if not path.exists():
            # Try with different extensions
            for ext in [".gguf", ".bin", ".ggml"]:
                test_path = path.parent / (path.stem + ext)
                if test_path.exists():
                    self._model_path = str(test_path)
                    logger.info(f"✅ Found model at: {test_path}")
                    return
            
            # Try environment variable
            env_path = os.getenv("LLAMA_MODEL_PATH")
            if env_path and Path(env_path).exists():
                self._model_path = env_path
                logger.info(f"✅ Found model at (env): {env_path}")
                return
            
            logger.warning(f"⚠️ Model not found at: {path}")
            self._model_path = str(path)
        else:
            self._model_path = str(path)
            logger.info(f"✅ Model path: {self._model_path}")
    
    def _initialize(self) -> bool:
        """Initialize the llama.cpp model. Returns True on success."""
        if self._initialized:
            return True
        
        if not self._model_path or not Path(self._model_path).exists():
            logger.error(f"❌ Model file not found: {self._model_path}")
            logger.error("   Download a GGUF model from Hugging Face and set LLAMA_MODEL_PATH")
            return False
        
        try:
            from llama_cpp import Llama
            
            # Re-validate right before load in case threads was mutated post-init
            if self.threads < 1:
                logger.warning(f"⚠️ threads={self.threads} invalid at load time, forcing to {os.cpu_count() or 4}")
                self.threads = os.cpu_count() or 4

            logger.info(f"🔄 Loading LLM model: {self._model_path}")
            logger.info(f"   Context length: {self.context_length}")
            logger.info(f"   Threads: {self.threads}")
            
            start_time = time.time()
            
            self.model = Llama(
                model_path=self._model_path,
                n_ctx=self.context_length,
                n_threads=self.threads,
                n_gpu_layers=-1,  # Use all GPU layers if available
                verbose=False,
                seed=42,  # For reproducibility
            )
            
            elapsed = time.time() - start_time
            logger.info(f"✅ Model loaded in {elapsed:.1f}s")
            self._initialized = True
            return True
            
        except ImportError:
            logger.error("❌ llama-cpp-python not installed. Run: pip install llama-cpp-python")
            return False
        except Exception as e:
            logger.error(f"❌ Failed to load model: {e}")
            return False
    
    def _run_completion(self, prompt_text: str, *, max_tokens: int, temperature: float,
                         stop, repeat_penalty: float, top_p: float) -> str:
        """Run a single completion call and return the (stripped) text, or '' if empty."""
        response = self.model(
            prompt_text,
            max_tokens=max_tokens,
            temperature=temperature,
            stop=stop,
            echo=False,
            stream=False,
            repeat_penalty=repeat_penalty,
            top_p=top_p,
            top_k=40,
        )
        choices = response.get("choices", [{}])
        text = choices[0].get("text", "").strip()
        if not text:
            finish_reason = choices[0].get("finish_reason") if choices else None
            logger.warning(
                f"⚠️ Empty completion (finish_reason={finish_reason!r}, "
                f"temperature={temperature}, repeat_penalty={repeat_penalty}). "
                f"Raw response: {response}"
            )
        return text

    def generate(self, prompt: str, **kwargs) -> str:
        """Generate a response from the LLM with anti-repetition."""
        if not self._initialized:
            if not self._initialize():
                return self._fallback_response(prompt)
        
        try:
            # Format raw strings to ChatML format if Qwen tokens aren't present
            if "<|im_start|>" not in prompt:
                formatted_prompt = f"<|im_start|>user\n{prompt}<|im_end|>\n<|im_start|>assistant\n"
            else:
                formatted_prompt = prompt

            # Prepare parameters with anti-repetition and explicit Qwen stop boundaries
            temperature = kwargs.get("temperature", self.temperature)
            max_tokens = kwargs.get("max_tokens", 512)
            stop = kwargs.get("stop", ["<|im_end|>", "<|endoftext|>", "Human:", "User:", "```"])

            # Attempt 1: normal params
            text = self._run_completion(
                formatted_prompt, max_tokens=max_tokens, temperature=temperature,
                stop=stop, repeat_penalty=self.repeat_penalty, top_p=self.top_p,
            )

            # Attempt 2: small quantized instruct models sometimes emit EOS as their
            # very first token at low temperature (a dead-end greedy path), especially
            # with a strong repeat_penalty. Retrying with a bit more randomness and a
            # relaxed penalty is usually enough to break out of it.
            if not text:
                logger.info("🔁 Retrying generation with relaxed sampling (temperature/penalty bump)")
                text = self._run_completion(
                    formatted_prompt,
                    max_tokens=max_tokens,
                    temperature=max(temperature, 0.5),
                    stop=stop,
                    repeat_penalty=1.0,
                    top_p=self.top_p,
                )

            # Attempt 3: if this looks like a JSON-producing prompt, prefill/prime the
            # assistant turn with '{' so the model has to continue rather than stop.
            # This is a standard technique for coaxing local instruct models into
            # structured output instead of an empty/EOS-first response.
            if not text and ('"category"' in prompt or '"action"' in prompt or "json" in prompt.lower()):
                logger.info("🔁 Retrying generation with JSON prefill priming")
                primed_prompt = formatted_prompt + "{"
                primed_text = self._run_completion(
                    primed_prompt,
                    max_tokens=max_tokens,
                    temperature=max(temperature, 0.5),
                    stop=stop,
                    repeat_penalty=1.0,
                    top_p=self.top_p,
                )
                if primed_text:
                    text = "{" + primed_text

            if not text:
                logger.warning("⚠️ All generation attempts returned empty completions, falling back")
                return self._fallback_response(prompt)
            
            # If text is too long or repetitive, truncate
            if len(text) > 500:
                # Check for repetition
                words = text.split()
                if len(set(words)) < len(words) * 0.3:  # Less than 30% unique words
                    logger.warning("⚠️ Repetitive text detected, truncating")
                    text = text[:200] + "..."
            
            logger.debug(f"🤖 LLM response length: {len(text)} chars")
            return text
            
        except Exception as e:
            logger.error(f"❌ LLM generation error: {e}")
            return self._fallback_response(prompt)
    
    def _fallback_response(self, prompt: str) -> str:
        """Return a fallback response when LLM is unavailable."""
        logger.warning("⚠️ Using fallback response (LLM unavailable)")
        return '{"category": "OTHER", "action": "KEEP", "reason": "LLM unavailable, defaulting to keep"}'
    
    def is_available(self) -> bool:
        """Check if the LLM is available."""
        return self._initialized and self.model is not None
    
    def get_stats(self) -> Dict[str, Any]:
        """Get statistics about the LLM."""
        return {
            "available": self.is_available(),
            "model_path": self._model_path,
            "context_length": self.context_length,
            "threads": self.threads,
            "temperature": self.temperature,
            "repeat_penalty": self.repeat_penalty,
            "top_p": self.top_p,
        }