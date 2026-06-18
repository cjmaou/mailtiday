head -n 5 "$0"
cd /home/john/myrepo/ai_agent

# Extract the system prompt
python -c "
import sys
sys.path.insert(0, '.')
from gmail.classify import _CLASSIFICATION_SYSTEM_PROMPT, _FEW_SHOT_EXAMPLES
import json
import os

# Save prompt
with open('scripts/system_prompt.json', 'w') as f:
    json.dump({'prompt': _CLASSIFICATION_SYSTEM_PROMPT}, f, indent=2)
print('✅ Saved system prompt to scripts/system_prompt.json')

# Save examples
with open('scripts/few_shot_examples.json', 'w') as f:
    json.dump(_FEW_SHOT_EXAMPLES, f, indent=2)
print('✅ Saved few-shot examples to scripts/few_shot_examples.json')
"