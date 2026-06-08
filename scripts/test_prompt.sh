# Test if prompts are loading
cd /home/john/myrepo
python -c "
from ai_agent.agents.gmail.secure_loader import get_prompt
prompt = get_prompt('classification')
print('Prompt length:', len(prompt))
print('First 200 chars:', prompt[:200])
"