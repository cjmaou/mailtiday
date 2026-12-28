from gmail.imap_client import get_imap_clients

for account in get_imap_clients():
    if not account.ensure_connected():
        continue
    with account._lock:
        imap = account.client
        for _, _, name in imap.list_folders():
            if str(name).startswith("ml/"):
                info = imap.select_folder(name, readonly=True)
                print(account.email, repr(name), info.get(b"EXISTS"))
        imap.select_folder("INBOX", readonly=True)
