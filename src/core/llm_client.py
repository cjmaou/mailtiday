import requests
import json
from typing import Optional, Dict, Any
from .config import config

class LocalLLMClient:
    def __init__(self):
        self.url = config.llm_url
        self.model = config.llm_model
        
    def generate(self, prompt: str, system_prompt: Optional[str] = None) -> str:
        """Generate response from local LLM"""
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        
        try:
            response = requests.post(
                f"{self.url}/api/chat",
                json={
                    "model": self.model,
                    "messages": messages,
                    "stream": False
                },
                timeout=60
            )
            response.raise_for_status()
            return response.json()["message"]["content"]
        except Exception as e:
            print(f"LLM Error: {e}")
            return ""
    
    def extract_json(self, text: str) -> Dict[str, Any]:
        """Extract JSON from LLM response"""
        try:
            # Find JSON in response
            start = text.find("{")
            end = text.rfind("}") + 1
            if start != -1 and end != 0:
                json_str = text[start:end]
                return json.loads(json_str)
        except:
            pass
        return {}

