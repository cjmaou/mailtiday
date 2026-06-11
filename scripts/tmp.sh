# Check if token was created
ls -la ~/.ai_agent/tokens/cjm.enc

# Check token content
python -c "
from agents.encrypted_token_manager import get_gmail_token
token = get_gmail_token('cjm')
print('Token keys:', list(token.keys()) if token else 'No token')
"