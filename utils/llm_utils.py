# ai_agent/utils/llm_utils.py
import requests
import json
import logging
from typing import Dict, Any

logger = logging.getLogger(__name__)

class LLMClient:
    """Client for interacting with Qwen2.5:3b LLM"""
    
    def __init__(self, settings):
        self.settings = settings
        self.base_url = settings.llm_url
    
    def generate(self, prompt: str, **kwargs) -> str:
        """Generate response from LLM"""
        try:
            payload = {
                "model": self.settings.llm_model,
                "prompt": prompt,
                "stream": False,
                **kwargs
            }
            
            response = requests.post(self.base_url, json=payload, timeout=30)
            response.raise_for_status()
            
            result = response.json()
            return result.get('response', '')
            
        except requests.RequestException as e:
            logger.error(f"LLM request failed: {e}")
            # Fallback response
            return json.dumps({"error": "LLM unavailable", "is_important": False})
        except Exception as e:
            logger.error(f"LLM processing error: {e}")
            return ""