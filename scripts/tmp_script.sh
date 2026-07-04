# Check what methods exist in PatternCache
head -n 20 "$0"

# Check if templates are being loaded and cached
cd ~/myrepo/gmail_agent

# Look for template loading logs
grep -i "template\|cache\|learned" logs/main.log 2>/dev/null | tail -20

# Or check if template files exist
ls -la ~/.gmail_agent/templates/