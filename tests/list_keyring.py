from __future__ import annotations
###python3 tests/list_keyring.py "/mnt/c/Users/thinkpadx1yg7/AppData/Local/Python Keyring/keyring_pass.cfg"          # names only
###python3 tests/list_keyring.py "/mnt/c/Users/thinkpadx1yg7/AppData/Local/Python Keyring/keyring_pass.cfg" --show   # also decrypt (asks for master password)
import configparser, sys, getpass

path = sys.argv[1]
show = "--show" in sys.argv

try:
    from keyrings.alt.escape import unescape
except Exception:
    unescape = lambda s: s

cfg = configparser.RawConfigParser()
cfg.optionxform = str
cfg.read(path)

entries = []
for section in cfg.sections():
    service = unescape(section)
    if service == "keyring-setting":      # internal metadata, not a real entry
        continue
    for option in cfg.options(section):
        entries.append((service, unescape(option)))

if not entries:
    print("No entries found in", path)
for service, user in entries:
    print(f"service={service!r}  username={user!r}")

if show and entries:
    from keyrings.alt.file import EncryptedKeyring
    kr = EncryptedKeyring()
    kr.file_path = path
    kr.keyring_key = getpass.getpass("Keyring master password: ")
    for service, user in entries:
        try:
            print(f"{service} / {user}: {kr.get_password(service, user)}")
        except Exception as e:
            print(f"{service} / {user}: could not decrypt ({type(e).__name__}: {e})")