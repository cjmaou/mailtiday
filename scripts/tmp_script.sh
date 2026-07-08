# Check what methods exist in PatternCache
head -n 20 "$0"





cd ~/myrepo/gmail_agent
python -c "
from gmail.imap_client import get_imap_client

client = get_imap_client()
if not client:
    print('❌ Client not connected')
    exit()

# Check connection
print(f'✅ Client connected: {client.client is not None}')

# Get unread count
try:
    count = client.fetch_unread_count()
    print(f'📊 Unread count: {count}')
except Exception as e:
    print(f'❌ Error getting unread count: {e}')

# Try to search directly
try:
    messages = client.client.search(['UNSEEN'])
    print(f'📊 UNSEEN search result: {messages}')
except Exception as e:
    print(f'❌ Search failed: {e}')
"