echo "{}" > /home/john/.gmail_agent/cache/tracker_email.json
echo "[]" > /home/john/.gmail_agent/cache/processed_ids.json
rm -f /home/john/.gmail_agent/cache/pattern_cache.json
rm ~/.gmail_agent/cache/user_rules.json
rm ~/.gmail_agent/cache/patterns.json
rm ~/.gmail_agent/data/receipts/*.json