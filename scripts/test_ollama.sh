python -c "
import logging
logging.basicConfig(level=logging.INFO)

from config.settings import get_settings
from utils.llm_utils import LLMClient

settings = get_settings()
print(f'✅ LLM URL: {settings.llm_url}')
print(f'✅ LLM Model: {settings.llm_model}')

# Test LLM client
client = LLMClient(settings)
response = client.generate('Say hello in one word')
print(f'✅ LLM Response: {response}')
"