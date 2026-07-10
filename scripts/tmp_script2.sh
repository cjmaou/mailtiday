# Check what methods exist in PatternCache
head -n 20 "$0"



cd ~/myrepo/gmail_agent
TOKEN=$(cat ~/.gmail_agent/data/cache/ui_token.txt 2>/dev/null || echo "")
curl -H "X-Token: $TOKEN" http://127.0.0.1:8765/api/categories