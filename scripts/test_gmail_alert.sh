head -n 5 "$0" 
cd /home/john/myrepo/ai_agent/scripts

# Test Google security email
python test_email_prompts.py -t "We noticed a new sign-in to your Google Account on a Windows device. If this was you, you don't need to do anything. If not, we'll help you secure your account."

# Test city recycling email
python test_email_prompts.py -t "Dear Resident, Your recycling pickup is scheduled for tomorrow. Please ensure your bins are out by 7 AM. Thank you for helping us keep the city clean!"