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
        self.timeout = 120  # Increase from 30 to 120 seconds
        self.max_retries = 2
        self.retry_delay = 2
    
    def generate(self, prompt: str, **kwargs) -> str:
        """Generate response from LLM with increased timeout"""
        try:
            payload = {
                "model": self.settings.llm_model,
                "prompt": prompt,
                "stream": False,
                "options": {
                    "num_predict": 512,
                    "num_ctx": 4096,
                    "temperature": 0.7,
                },
                **kwargs
            }
            
            # Increase timeout from 30 to 120 seconds
            response = requests.post(self.base_url, json=payload, timeout=120)
            response.raise_for_status()
            
            result = response.json()
            return result.get('response', '')
            
        except requests.Timeout:
            logger.error(f"LLM request timed out after 120 seconds")
            return json.dumps({"error": "LLM timeout", "is_important": False})
        except requests.ConnectionError as e:
            logger.error(f"LLM connection error: {e}")
            return json.dumps({"error": "LLM connection failed", "is_important": False})
        except requests.RequestException as e:
            logger.error(f"LLM request failed: {e}")
            return json.dumps({"error": "LLM unavailable", "is_important": False})
        except Exception as e:
            logger.error(f"LLM processing error: {e}")
            return json.dumps({"error": str(e), "is_important": False})