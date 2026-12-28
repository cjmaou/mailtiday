import email
from email import policy
from gmail.imap_client import get_imap_clients

for account in get_imap_clients():
    if not account.ensure_connected():
        continue
    with account._lock:
        account.client.select_folder("INBOX", readonly=True)
        found = account.client.fetch([6888, 6904], ["BODY.PEEK[HEADER]"])
    for uid, data in found.items():
        raw = data.get(b"BODY[HEADER]")
        if raw:
            msg = email.message_from_bytes(raw, policy=policy.default)
            print(uid, account.email, msg["Date"], msg["From"], msg["Subject"], sep=" | ")