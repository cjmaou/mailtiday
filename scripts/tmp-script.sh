cd /home/john/myrepo/ai_agent

python3 << 'EOF'
import sys
sys.path.insert(0, '.')
from pathlib import Path

gmail_agent_file = Path('gmail/gmail_agent.py')
content = gmail_agent_file.read_text()

# Replace the modify call with error handling
old_code = '''                if action == "read":
                    self.service.users().messages().modify(
                        userId="me", id=msg["id"], body={"removeLabelIds": ["UNREAD"]}
                    )
                    marked_read += 1
                    logger.info(f"📖 READ: {subject[:50]} ({result.get('primary_category', '')}/{result.get('subcategory', '')})")
                else:'''

new_code = '''                if action == "read":
                    try:
                        api_result = self.service.users().messages().modify(
                            userId="me", id=msg["id"], body={"removeLabelIds": ["UNREAD"]}
                        ).execute()
                        marked_read += 1
                        logger.info(f"📖 READ: {subject[:50]} ({result.get('primary_category', '')}/{result.get('subcategory', '')})")
                        logger.info(f"   API Response: {api_result.get('id', '')} - Labels: {api_result.get('labelIds', [])}")
                    except Exception as e:
                        logger.error(f"❌ Failed to mark as READ: {e}")
                        # Don't increment marked_read
                else:'''

content = content.replace(old_code, new_code)
gmail_agent_file.write_text(content)
print('✅ Added error handling to modify call')
EOF