#!/bin/bash
# add_sample_rule.sh - Add a sample rule for testing

cd ~/myrepo/gmail_agent

# Get the auth token
TOKEN=$(cat ~/.gmail_agent/data/cache/ui_token.txt 2>/dev/null || echo "")

if [ -z "$TOKEN" ]; then
    echo "❌ No token found. Make sure the UI server is running."
    echo "   Start it with: python main.py ui"
    exit 1
fi

echo "🔑 Token found: ${TOKEN:0:20}..."

# Add a sample rule
echo ""
echo "➕ Adding sample rule..."

curl -s -X POST -H "X-Token: $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "sender": "amazon@example.com",
    "subject_pattern": ".*order.*|.*purchase.*|.*receipt.*",
    "body_keywords": ["total", "amount", "purchase", "order"],
    "category": "FINANCE_TRANSACTION",
    "action": "GENERATE",
    "confidence": 1.0,
    "notes": "Amazon purchase receipts - auto-generate expense receipts"
  }' \
  http://127.0.0.1:8765/api/rules

echo ""
echo ""

# Show all rules
echo "📊 Current rules:"
curl -s -H "X-Token: $TOKEN" http://127.0.0.1:8765/api/rules | python -c "
import sys, json
data = json.load(sys.stdin)
rules = data.get('rules', [])
print(f'  Total: {len(rules)} rules')
for r in rules:
    rule_id = r.get('id', r.get('rule_id', 'N/A'))
    sender = r.get('sender_pattern', r.get('sender', 'Any'))
    category = r.get('category', 'OTHER')
    action = r.get('action', 'KEEP')
    desc = r.get('description', r.get('notes', ''))
    print(f'  🆔 {rule_id}')
    print(f'     Sender: {sender}')
    print(f'     Category: {category} -> Action: {action}')
    if desc:
        print(f'     📝 {desc}')
    print()
"
