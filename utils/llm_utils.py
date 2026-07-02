# utils/llm_utils.py
import requests
import json
import logging
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)

class LLMClient:
    """Client for interacting with Ollama LLM"""
    
    def __init__(self, settings):
        self.settings = settings
        self.base_url = settings.llm_url
        self.model = settings.llm_model
        self.timeout = 120
        self.max_retries = 2
        self.retry_delay = 2
        logger.info(f"LLMClient initialized with model: {self.model}")
        logger.info(f"LLMClient base_url: {self.base_url}")
    
    def generate(self, prompt: str, **kwargs) -> str:
        """Generate response from LLM with full prompt."""
        try:
            payload = {
                "model": self.model,
                "prompt": prompt,
                "stream": False,
                "options": {
                    "num_predict": 4096,
                    "num_ctx": 16384,
                    "temperature": 0.1,
                    "top_k": 40,
                    "top_p": 0.9,
                },
                **kwargs
            }
            
            logger.info(f"📤 Sending prompt to LLM: {len(prompt)} characters")
            logger.debug(f"📤 Prompt preview: {prompt[:200]}...")
            
            response = requests.post(self.base_url, json=payload, timeout=self.timeout)
            response.raise_for_status()
            
            result = response.json()
            response_text = result.get('response', '')
            
            logger.info(f"📥 Response length: {len(response_text)} characters")
            
            # Log full response if short, otherwise preview
            if len(response_text) < 500:
                logger.info(f"📥 FULL RESPONSE: {response_text}")
            else:
                logger.info(f"📥 Response preview: {response_text[:500]}...")
            
            return response_text
            
        except requests.Timeout:
            logger.error(f"LLM request timed out after {self.timeout} seconds")
            return json.dumps({"category": "OTHER", "action": "KEEP", "reason": "Timeout"})
        except requests.ConnectionError as e:
            logger.error(f"LLM connection error: {e}")
            return json.dumps({"category": "OTHER", "action": "KEEP", "reason": "Connection failed"})
        except requests.RequestException as e:
            logger.error(f"LLM request failed: {e}")
            return json.dumps({"category": "OTHER", "action": "KEEP", "reason": f"Request failed: {e}"})
        except Exception as e:
            logger.error(f"LLM processing error: {e}")
            return json.dumps({"category": "OTHER", "action": "KEEP", "reason": f"Error: {e}"})