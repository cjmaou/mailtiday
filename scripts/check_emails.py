#!/usr/bin/env python
from __future__ import annotations
"""Check Gmail inbox status - unread count, today's emails, etc."""

import sys
import os
from datetime import datetime, timedelta
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gmail.imap_client import get_imap_client

def main():
    client = get_imap_client()
    if not client or not client.client:
        print("❌ IMAP client not connected")
        return

    print("🔍 Gmail Inbox Status")
    print("=" * 50)

    try:
        # Select INBOX
        client.client.select("INBOX")
        
        # 1. Total emails
        status, data = client.client.search(None, "ALL")
        total = len(data[0].split()) if data[0] else 0
        print(f"📧 Total emails: {total}")

        # 2. Unread emails
        status, data = client.client.search(None, "UNSEEN")
        unread = len(data[0].split()) if data[0] else 0
        print(f"📬 Unread emails: {unread}")

        # 3. Today's emails (since midnight)
        today = datetime.now().strftime("%d-%b-%Y")
        status, data = client.client.search(None, f"SINCE {today}")
        today_count = len(data[0].split()) if data[0] else 0
        print(f"📅 Today's emails: {today_count}")

        # 4. Recent emails (last 7 days)
        week_ago = (datetime.now() - timedelta(days=7)).strftime("%d-%b-%Y")
        status, data = client.client.search(None, f"SINCE {week_ago}")
        week_count = len(data[0].split()) if data[0] else 0
        print(f"📅 Last 7 days: {week_count}")

        # 5. Unread today
        status, data = client.client.search(None, f"(UNSEEN SINCE {today})")
        unread_today = len(data[0].split()) if data[0] else 0
        print(f"📬 Unread today: {unread_today}")

        print("\n" + "=" * 50)
        
        # Show recent emails (last 5)
        if total > 0:
            print("\n📧 Recent emails:")
            status, data = client.client.search(None, "ALL")
            if data[0]:
                msg_ids = data[0].split()[-5:]  # Last 5
                for msg_id in reversed(msg_ids):
                    # Get flags
                    status, flags_data = client.client.fetch(msg_id, "(FLAGS)")
                    status, header_data = client.client.fetch(msg_id, "(BODY.PEEK[HEADER.FIELDS (SUBJECT FROM DATE)])")
                    
                    # Parse subject and from
                    subject = "N/A"
                    from_addr = "N/A"
                    date = "N/A"
                    if header_data and header_data[0]:
                        import email
                        msg = email.message_from_bytes(header_data[0][1])
                        subject = msg.get("Subject", "N/A")[:50]
                        from_addr = msg.get("From", "N/A")[:40]
                        date = msg.get("Date", "N/A")[:20]
                    
                    flags = flags_data[0].decode() if flags_data else ""
                    is_unread = "\\Seen" not in flags and "UNREAD" not in flags
                    
                    print(f"  {'🔴' if is_unread else '✅'} {subject}")
                    print(f"     From: {from_addr}")
                    print(f"     Date: {date}")
                    print()

    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    main()
