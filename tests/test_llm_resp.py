from __future__ import annotations
# scripts/test_llm_resp.py
"""
Test the LLM response directly using the actual LLM client.
Usage: python scripts/test_llm_resp.py
"""

import sys
import json
import os
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from gmail.classify import _build_classification_prompt
from gmail.helpers import parse_json_response


def get_llm_client():
    """Get the LLM client from master_orchestrator."""
    
    print("🔍 Looking for LLM client...")
    
    # Try to get from master_orchestrator
    try:
        from master_orchestrator import MasterOrchestrator
        
        # Try to get settings from various places
        settings = None
        
        # Try from gmail.account_manager
        try:
            from gmail.account_manager import GmailAccountManager
            manager = GmailAccountManager()
            if hasattr(manager, 'settings'):
                settings = manager.settings
                print("✅ Settings from GmailAccountManager")
        except:
            pass
        
        # Try from dotenv
        if settings is None:
            try:
                from utils.env_loader import load_project_env
                load_project_env()
                
                # Create minimal settings
                class MinimalSettings:
                    def __init__(self):
                        self.gmail_token = os.getenv('GMAIL_TOKEN', 'tokens/gmail_token.json')
                        self.gmail_credentials = os.getenv('GMAIL_CREDENTIALS', 'credentials/gmail_credentials.json')
                        self.gmail_sender_cache = os.getenv('GMAIL_SENDER_CACHE', 'cache_gmail_sender.json')
                        self.gmail_prompt_cache = os.getenv('GMAIL_PROMPT_CACHE', 'gmail_prompt.enc')
                        self.gmail_pattern_cache = os.getenv('GMAIL_PATTERN_CACHE', 'cache_gmail_pattern.enc')
                        self.gmail_self_learn = os.getenv('GMAIL_SELF_LEARN', 'true').lower() == 'true'
                        self.gmail_max_learn_patterns = int(os.getenv('GMAIL_MAX_LEARN_PATTERNS', '1000'))
                        self.data_dir = os.getenv('DATA_DIR', '~/.ai_agent')
                        self.llm_model = os.getenv('LLM_MODEL', 'llama3.2')
                        self.llm_endpoint = os.getenv('LLM_ENDPOINT', 'http://localhost:11434/api/generate')
                settings = MinimalSettings()
                print("✅ Settings from config.env")
            except:
                pass
        
        if settings is None:
            print("❌ Could not get settings")
            return None
        
        # Create orchestrator
        orchestrator = MasterOrchestrator(settings)
        
        # Try different attribute names that master_orchestrator might use
        for attr in ['llm_client', 'llm', 'client', '_llm_client', 'local_llm']:
            if hasattr(orchestrator, attr):
                client = getattr(orchestrator, attr)
                if client is not None:
                    print(f"✅ Found LLM client via orchestrator.{attr}")
                    return client
        
        # If the orchestrator has a method to get the LLM client
        if hasattr(orchestrator, 'get_llm_client'):
            return orchestrator.get_llm_client()
            
    except ImportError as e:
        print(f"❌ MasterOrchestrator import error: {e}")
    except Exception as e:
        print(f"❌ Error with MasterOrchestrator: {e}")
    
    # Try to get from main.py
    try:
        import main
        for attr in ['llm_client', 'llm', 'client']:
            if hasattr(main, attr):
                client = getattr(main, attr)
                if client is not None:
                    print(f"✅ Found LLM client from main.{attr}")
                    return client
    except:
        pass
    
    # Try to create a local LLM client (Ollama)
    try:
        import requests
        response = requests.get('http://localhost:11434/api/tags', timeout=2)
        if response.status_code == 200:
            print("✅ Ollama detected locally")
            
            class LocalLLMClient:
                def __init__(self):
                    self.model = os.getenv('LLM_MODEL', 'llama3.2')
                    self.endpoint = os.getenv('LLM_ENDPOINT', 'http://localhost:11434/api/generate')
                    print(f"   Using model: {self.model}")
                    print(f"   Endpoint: {self.endpoint}")
                
                def generate(self, prompt):
                    import requests
                    import json
                    
                    payload = {
                        "model": self.model,
                        "prompt": prompt,
                        "stream": False,
                        "options": {
                            "temperature": 0.1,
                            "num_predict": 2000
                        }
                    }
                    
                    response = requests.post(self.endpoint, json=payload, timeout=120)
                    response.raise_for_status()
                    result = response.json()
                    return result.get('response', '')
            
            return LocalLLMClient()
    except ImportError:
        pass
    except requests.exceptions.ConnectionError:
        print("   Ollama not running (connection refused)")
    except Exception as e:
        print(f"   Could not connect to Ollama: {e}")
    
    print("❌ Could not find or create LLM client")
    return None


def test_llm_response():
    """Test LLM response with a security alert email."""
    
    print("=" * 60)
    print("🧪 TESTING LLM RESPONSE")
    print("=" * 60)
    
    # Get LLM client
    print("\n🔍 Getting LLM client...")
    llm_client = get_llm_client()
    
    if llm_client is None:
        print("\n❌ Could not get LLM client")
        print("\n💡 Please check your setup:")
        print("   - Make sure master_orchestrator.py exists")
        print("   - Make sure config.env is configured")
        print("   - Or make sure Ollama is running: ollama serve")
        return
    
    print(f"✅ LLM client found: {type(llm_client).__name__}")
    if hasattr(llm_client, 'model'):
        print(f"   Model: {llm_client.model}")
    
    # Sample email
    sender = "Google <no-reply@accounts.google.com>"
    subject = "Security alert for your account"
    body = "We detected a new sign-in attempt. If this was you, no action needed."
    
    # Build the prompt
    prompt = _build_classification_prompt(sender, subject, body)
    
    print(f"\n📝 Prompt built successfully")
    print(f"   Length: {len(prompt)} characters")
    
    print("\n" + "=" * 60)
    print("📤 SENDING TO LLM...")
    print("=" * 60)
    
    try:
        # Call the LLM
        response = llm_client.generate(prompt)
        
        print(f"\n📥 LLM RESPONSE:")
        print("=" * 60)
        print(f"Length: {len(response)} characters")
        print(f"Preview: {response[:500]}...")
        
        # Parse the response
        print("\n" + "=" * 60)
        print("📊 PARSED DATA:")
        print("=" * 60)
        data = parse_json_response(response)
        print(json.dumps(data, indent=2))
        
        # Check if it matches expected
        expected_category = "ACCOUNT_SECURITY"
        actual_category = data.get("category", "MISSING")
        action = data.get("action", "MISSING")
        
        print(f"\n📊 Classification Result:")
        print(f"   Category: {actual_category}")
        print(f"   Action: {action}")
        print(f"   Confidence: {data.get('confidence', 'N/A')}")
        print(f"   Reason: {data.get('reason', 'N/A')}")
        
        if actual_category == expected_category:
            print("\n✅ Classification correct!")
        else:
            print(f"\n❌ Classification incorrect. Expected {expected_category}, got {actual_category}")
            
    except Exception as e:
        print(f"❌ Error calling LLM: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    test_llm_response()