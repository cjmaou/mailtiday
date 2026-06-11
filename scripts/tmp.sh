cd /home/john/myrepo/ai_agent/agents/gmail

# Add "purchase of $" to RULE 3
sed -i 's/"purchase at"/"purchase at", "purchase of \\$"/g' prompts-license.env

# Verify the change
grep -n "purchase of" prompts-license.env