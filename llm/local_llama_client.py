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
        self.context_length = int(os.getenv("LLAMA_CONTEXT_LENGTH", "4096"))
        self.threads = int(os.getenv("LLAMA_THREADS", os.cpu_count() or 4))
        self.temperature = float(os.getenv("LLAMA_TEMPERATURE", "0.1"))
        self.repeat_penalty = float(os.getenv("LLAMA_REPEAT_PENALTY", "1.1"))
        self.top_p = float(os.getenv("LLAMA_TOP_P", "0.9"))
        
        # Determine model path
        self._resolve_model_path()
        
        # Initialize
        self._initialize()
    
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
    
    def _initialize(self):
        """Initialize the llama.cpp model."""
        if self._initialized:
            return
        
        if not self._model_path or not Path(self._model_path).exists():
            logger.error(f"❌ Model file not found: {self._model_path}")
            logger.error("   Download a GGUF model from Hugging Face and set LLAMA_MODEL_PATH")
            return
        
        try:
            from llama_cpp import Llama
            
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
            
        except ImportError:
            logger.error("❌ llama-cpp-python not installed. Run: pip install llama-cpp-python")
        except Exception as e:
            logger.error(f"❌ Failed to load model: {e}")
    
    def generate(self, prompt: str, **kwargs) -> str:
        """Generate a response from the LLM with anti-repetition."""
        if not self._initialized:
            if not self._initialize():
                return self._fallback_response(prompt)
        
        try:
            # Prepare parameters with anti-repetition
            temperature = kwargs.get("temperature", self.temperature)
            max_tokens = kwargs.get("max_tokens", 256)  # Reduced to prevent loops
            stop = kwargs.get("stop", ["\n\n\n", "```", "Human:", "User:"])
            
            # Generate with anti-repetition settings
            response = self.model(
                prompt,
                max_tokens=max_tokens,
                temperature=temperature,
                stop=stop,
                echo=False,
                stream=False,
                repeat_penalty=self.repeat_penalty,
                top_p=self.top_p,
                top_k=40,
            )
            
            # Extract the generated text
            text = response.get("choices", [{}])[0].get("text", "").strip()
            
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
