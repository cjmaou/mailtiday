# Check what methods exist in PatternCache
head -n 20 "$0"
# Check if the tracker is initialized during fetch
grep -A 5 "get_processed_tracker" ~/myrepo/ai_agent/gmail/fetch.py

# Check if the tracker is used in collect.py
grep -A 5 "get_processed_tracker" ~/myrepo/ai_agent/gmail/collect.py