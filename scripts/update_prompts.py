head -n 5 "$0" 
# First, delete the broad notification prompt


# Add more specific prompts

python scripts/show_prompts.py --edit \
    --id Google_Security_Alerts \
    --patterns "Google Account,sign-in to your Google Account,Windows device,secure your account,new sign-in,Google security,Google alert,Google sign-in,Google login" \
    --description "Google account security notifications - mark as read" \
    --action mark_read \
    --priority 3