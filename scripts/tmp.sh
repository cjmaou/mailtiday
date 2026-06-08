cd /home/john/myrepo
python -c "
import sys
sys.path.insert(0, '/home/john/myrepo/ai_agent')
from agents.gmail.secure_pattern_loader import get_pattern_loader

loader = get_pattern_loader()
patterns = loader.get_all_patterns()
print(f'✅ Patterns loaded: {list(patterns.keys())}')
print(f'   Trade patterns: {len(patterns.get(\"trade_confirmation\", {}).get(\"patterns\", []))}')
print(f'   Bank patterns: {len(patterns.get(\"bank_transaction\", {}).get(\"patterns\", []))}')
"