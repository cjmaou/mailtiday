#!/bin/bash
sed -n '5,10p'  "${0}"
export TELEGRAM_TOKEN="8734429256:AAGK3V451YpKcm-X10k1-YxzNLdZrXo0owE"
export TELEGRAM_CHAT_ID="8720042636"

ls -la gmail/gmail_agent.py
python -c "import ast; ast.parse(open('gmail/gmail_agent.py').read()); print('syntax OK')"
##
ls -la gmail/ | grep -i gmail_agent

ls -la gmail/gmail_agent.py

