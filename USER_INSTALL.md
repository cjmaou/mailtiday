# Install MailTiday

MailTiday supports Gmail and Google Workspace mailboxes. Generic IMAP and
personal Outlook.com connections are experimental and have not been verified
with live providers or a packaged release. You do not need to install Python
or Ollama.

## Before you start

- Download the ZIP for your operating system and processor from the publisher.
  The ZIP contains one executable, setup scripts, and documentation.
- On Linux, extract the ZIP contents to `~/.local/share/mailtiday/`. Keep the
  setup files there; `~/.local/bin/` is for the launcher, not the app files.
  On macOS and Windows, choose a permanent location before setup. On Windows,
  setup registers an update-notification task and shortcut that point to the
  executable there.
- Have internet access, a browser, a Gmail account, and a supported, unlocked
  system keyring. Setup downloads an approximately 4.7 GB model if it is not
  already present and verifies it by running a short inference. Allow enough
  disk space and time for the download.
- If provided, compare the ZIP's SHA-256 checksum with the publisher's checksum
  obtained through a trusted channel. A checksum alone does not establish
  who published the file.

For example, in the download folder, replace `archive.zip` with the actual
filename and run `sha256sum -c archive.zip.sha256` on Linux or
`shasum -a 256 -c archive.zip.sha256` on macOS. In Windows PowerShell, compare
the hash from `Get-FileHash .\archive.zip -Algorithm SHA256` with
`Get-Content .\archive.zip.sha256`.

## Setup

**Linux**

```sh
mkdir -p "$HOME/.local/share/mailtiday" "$HOME/.local/bin"
unzip /path/to/mailtiday-linux.zip -d "$HOME/.local/share/mailtiday"
cat > "$HOME/.local/bin/mailtiday" <<'EOF'
#!/bin/sh
exec "$HOME/.local/share/mailtiday/mailtiday" "$@"
EOF
chmod +x "$HOME/.local/bin/mailtiday"
sh "$HOME/.local/share/mailtiday/setup.sh"
```

Replace `/path/to/mailtiday-linux.zip` with the downloaded ZIP's path. Ensure
`~/.local/bin` is on `PATH`; if the `mailtiday` command is not found, add that
directory to `PATH` and open a new terminal.

**macOS**

Extract the ZIP, open a terminal in the extracted folder, and run:

```sh
sh ./setup.sh
```

**Windows PowerShell**

Extract the ZIP, open a terminal in the extracted folder, and run:

```powershell
.\setup.cmd
```

Setup checks the packaged dependencies, prepares the user profile, installs
the signed resources embedded in the executable, verifies the model, and
starts browser sign-in if no Gmail connection exists. There is no separate
resource-bundle download or license file required for the Trial.
When a new release changes those resources, the app backs up and replaces only
recognized resource files in the profile's `config` folder. Other files are
preserved. The executable extracts its bundled runtime to a temporary directory
when launched; the model remains a separate, checksum-verified download.

On every setup, the existing model is checked against the release checksum and
reused if valid. If it is invalid, setup downloads and verifies a replacement
before keeping the old file beside it as `*.invalid-<id>.bak`. Allow space for
both files. Failed downloads leave the old model unchanged.

During a download, setup displays downloaded MiB about once per second and,
when the server provides the total size, a percentage. It then verifies the
download before checking model inference.

Sign in and approve access in Google's browser flow. MailTiday does not ask
you to type your Gmail address or password into the installer. Your system
keyring may separately ask you to unlock or create its local password. Refresh
credentials are stored in the protected keyring; existing Gmail credentials
are retained. Google may display an unverified-app warning or limit sign-in
to approved test users.

On Ubuntu, a Snap-packaged browser may print mount-namespace or GTK warnings
in the terminal. These messages alone do not mean Gmail connected or failed.
The browser's "Sign-in response received" page only confirms the callback;
MailTiday must still exchange the authorization code and save the connection.

If sign-in is canceled or fails, setup reports that Gmail is not connected;
installation can still finish.

## Connect multiple Gmail accounts

Initial setup offers to connect one Gmail account. To add another account, or
to connect one later if setup was skipped or failed, stop MailTiday if it is
running and use:

```sh
# Linux
mailtiday --connect-gmail --gmail-auth oauth

# macOS (from the extracted folder)
./mailtiday --connect-gmail --gmail-auth oauth
```

On Windows, run `.\mailtiday.exe --connect-gmail --gmail-auth oauth` from the
extracted folder.

In the browser, choose the account you want to add; choose **Use another
account** if needed. Approve access, then check the terminal for `Connected
account:` and `Gmail connection tested and saved.` Confirm that the address
shown is the intended account. Existing accounts are retained.

Run the command again for each additional account, completing and checking
each sign-in separately. If a sign-in fails, retry it; existing connections
are unchanged. Processing follows the active license's mailbox limits. The
connection command exits after setup; start MailTiday normally after all
accounts are connected.

An explicitly chosen Google app password is also available:

```sh
# Linux
mailtiday --connect-gmail you@gmail.com --gmail-auth app_password

# macOS (from the extracted folder)
./mailtiday --connect-gmail you@gmail.com --gmail-auth app_password
```

On Windows, run `.\mailtiday.exe --connect-gmail you@gmail.com --gmail-auth app_password`
from the extracted folder. Enter the app password when prompted, not in the
command or `.env`. Credentials are saved in the protected keyring.

## Experimental: Outlook.com and other IMAP accounts

The following paths are for **source-checkout testing only**. Neither has been
verified with a live provider or packaged release. Gmail and Google Workspace
remain the supported providers. Stop MailTiday before connecting an account.

Adding the first non-Gmail account upgrades the profile's account metadata and
backs up the previous version. Older releases cannot read the upgraded
metadata, so back up the profile before testing. Existing accounts are kept;
a failed connection does not replace their credentials. Credentials remain
in protected keyring storage, not in the account metadata file.

Run the examples below from the repository root after setting up the source
environment as described in the README. On Windows, replace
`.venv/bin/python` with `.\.venv\Scripts\python.exe`.

### Personal Outlook.com

Enable IMAP in Outlook.com settings. You also need a publisher-owned Microsoft
public-client application registration configured for personal accounts,
desktop browser sign-in, and delegated IMAP access. Set its **public
application ID** in the environment before connecting:

```sh
export MAILTIDAY_OUTLOOK_CLIENT_ID="your-public-application-id"
.venv/bin/python release_main.py --connect-outlook you@outlook.com
```

In Windows PowerShell, set the ID with
`$env:MAILTIDAY_OUTLOOK_CLIENT_ID = "your-public-application-id"`, then run
`.\.venv\Scripts\python.exe release_main.py --connect-outlook you@outlook.com`.
Sign in and approve access in the browser, selecting the address supplied in
the command. MailTiday tests the IMAP connection before saving the MSAL token
cache in the keyring. No Microsoft client secret is needed. This flow targets
personal Outlook.com accounts, not Microsoft work or school accounts.

### Other IMAP providers

Check your provider's IMAP settings and whether it permits a password or
requires an app password. This experimental connection uses password-based
IMAP with TLS or STARTTLS, not provider-specific OAuth.

```sh
.venv/bin/python release_main.py --connect-imap you@example.com
```

Enter the server hostname, port, `tls` or `starttls`, login username, and
password or app password when prompted. Password input is hidden. MailTiday
tests the connection before saving the credentials in the keyring.

The connection commands exit after setup; start MailTiday separately. Account
processing remains subject to the active license's mailbox limits.

## Add or update Telegram

Telegram is optional. To use it, create a bot with Telegram's official
@BotFather and obtain its bot token. Also obtain your **numeric Telegram user
ID**; it is not your `@username` or a group chat ID. For example, send
`/start` to [@userinfobot](https://t.me/userinfobot) and read the ID it returns.
This is a third-party bot and receives your Telegram profile information; use
it only if you trust it. Never give your bot token to it or anyone else.

**Set both the token and your user ID.** Without a user ID, the bot may accept
commands from other Telegram users.

Stop MailTiday if it is running, then open secure credential setup:

```sh
# Linux
mailtiday --setup

# macOS (from the extracted folder)
./mailtiday --setup
```

On Windows, run `.\mailtiday.exe --setup` from the extracted folder. At the
prompts, enter the Telegram bot token and your numeric user ID. The token is
hidden while typing. The values are saved in your protected vault, not in
`.env`; do not put the token in a command, chat message, or file.

To update either value, run the same `--setup` command and enter the new value.
Press Enter at other prompts to keep their existing values; a blank value skips
a field that is not already set. Setup may also offer Gmail sign-in if no Gmail
account is connected.

Start MailTiday again, open a private chat with your bot, and send `/start`.
If it does not respond, check that the token and numeric user ID are correct.
If a token is exposed, revoke or replace it through @BotFather and update it
with `--setup`.

## Start, connect, and stop

After setup, ensure Gmail is connected as described above, then start MailTiday:

```sh
# Linux
mailtiday

# macOS (from the extracted folder)
./mailtiday
```

On Windows, run `.\mailtiday.exe` from the extracted folder. The app performs
an initial mailbox scan and then polls periodically. Keep it running; press
Ctrl+C in its terminal to stop it.

The `--connect-gmail --gmail-auth oauth` command connects or reconnects Gmail
and then exits. It does not start continuous polling; run MailTiday separately
after a successful connection.

On Linux or macOS, check for matching processes under your user with:

```sh
pgrep -u "$(id -u)" -fl mailtiday
```

No output means no matching process was found. Multiple matches can be normal,
and a matching process alone does not confirm that mailbox polling is healthy.
Release logs show warnings and errors, not INFO messages. Check the app's
terminal output for problems; setup prompts and progress are still shown.

## Maintain learned user rules

User corrections in the review workflow can create rules for similar future
emails. To list, update, back up, clear or restore them, use the maintenance
script from a **source checkout** with the Python environment set up as
described in the README. This script is not a command in the packaged app;
packaged-only users need access to a compatible source checkout and Python
environment. Do not copy a newer database into an older, incompatible version.

Stop MailTiday first. Run the following from the source checkout's root. On
Windows PowerShell, replace `.venv/bin/python` with
`.\.venv\Scripts\python.exe` and use paths appropriate for your system.

The script prints the database path and scope. Check both before executing a
change. By default it uses the `profile` scope and `~/.gmail_agent` data
directory. It does **not** load the app's configuration file: if MailTiday uses
a different data root, provide its actual path using
`--data-dir /path/to/data` **before** the subcommand. Alternatively export the
same `GMAIL_AGENT_DATA_DIR` or `AGENT_DATA_DIR` as the running app. Use
`--account SCOPE` before the subcommand for a different scope. The current app
normally uses the shared `profile` scope, not one scope per mailbox. The
database must already exist.

```sh
# List rules and find a rule ID.
.venv/bin/python scripts/user_rules.py list

# Preview a backup, then create it at the default location.
.venv/bin/python scripts/user_rules.py backup
.venv/bin/python scripts/user_rules.py backup --execute

# Preview an update, then apply it. Replace RULE_ID with an ID from list.
.venv/bin/python scripts/user_rules.py update RULE_ID --category GOVERNMENT
.venv/bin/python scripts/user_rules.py update RULE_ID --category GOVERNMENT --execute

# Preview clearing this scope, then clear it if intended.
.venv/bin/python scripts/user_rules.py clear
.venv/bin/python scripts/user_rules.py clear --execute

# Preview restoration from the same default location, then restore.
.venv/bin/python scripts/user_rules.py restore
.venv/bin/python scripts/user_rules.py restore --execute
```

**All writes are previews unless `--execute` is present**, including backups.
Check each preview immediately before execution; it is not a locked snapshot.
`update` accepts `--action READ`, `KEEP` or `GENERATE` as well as `--category`;
category policy can restrict actions. If the category changes and the action is
omitted, the new category's default is used. Updating an inactive suggestion
does not activate it. Run `.venv/bin/python scripts/user_rules.py --help` and
the individual subcommand's `--help` for all options.

A backup contains **all learning data and all scopes**, not just rules. Keep it
private. Both commands default to `<data-dir>/learning/memory-backup.db`
(`~/.gmail_agent/learning/memory-backup.db` with the default data root).
To use a different file, pass its path after `backup` or `restore`; for
example, pass `~/learning-backup.db` after `restore` to use that earlier path.
Neither backup command overwrites an existing file:
use a new custom path if a default backup already exists.

Restore replaces **only the selected scope's rules, rule statistics and
correction feedback**; other learning data, scopes, hardcoded protections and
models are not restored or cleared. Before executing, it backs up the entire
current database to `<data-dir>/learning/memory-before-restore.db`. If that
file already exists, specify a new path with `--safety-backup NEW_PATH`. If the
safety backup cannot be created, no restore is performed. If the selected scope
has no rules in the backup, restore refuses unless you
explicitly add `--allow-empty`, which can clear your current rules. A failed
restore after the safety backup is created leaves that backup available.
Restored rules retain their saved outcomes; inspect them with `list` because
category policy or sender behavior may have changed since the backup.
Restart MailTiday afterward. Clearing or restoring rules does not automatically
reprocess previously handled messages.

## Trial and Pro

The full-featured Trial begins on first application launch and lasts 30
elapsed days. No license file is needed. After it ends, mail processing stops
until an eligible Pro license is installed; your configuration and data remain.

To install a purchased Pro license:

```sh
# Linux
mailtiday --install-license /path/to/pro.lic

# macOS (from the extracted folder)
./mailtiday --install-license /path/to/pro.lic
```

On Windows, use `.\mailtiday.exe --install-license C:\path\to\pro.lic`.
Pro permits perpetual use of eligible builds. The purchase includes 12 months
of updates and support; an update outside the license's coverage may require
an extension, but eligible older versions remain usable.

## Data, updates, and troubleshooting

By default, configuration, model, license, and user data live under
`~/.gmail_agent` (on Windows, under your user home directory). Trial state is
also kept under `~/.mailtiday/trials` and in protected storage. Reinstalling
the application does not reset an intact Trial. Do not delete these locations
or your keyring if you want to retain the associated state and credentials.

MailTiday checks `https://www.cyzm.ca/mailagent/updates.json` in the
background and may show update or end-of-life notices. It does not automatically
download or install updates, and it does not send license, device, mailbox, or
email data in that check. The server may receive ordinary network information
such as your IP address. Linux notifications require a working desktop
notification service and `notify-send`.

To check the installed model without downloading it, run
`mailtiday --verify-model` on Linux, `./mailtiday --verify-model` on macOS from
the extracted folder, or `.\mailtiday.exe --verify-model` on Windows. If setup
fails, read the reported error, correct the model, network, browser, or keyring
issue, and rerun the setup script. On Linux, run
`sh "$HOME/.local/share/mailtiday/setup.sh"`. Existing user data and credentials
are not intentionally removed by setup.

### cleanup
cd /home/john/myrepo/mailtiday
.venv/bin/python -m utils.secrets_vault remove GMAIL_EMAIL
.venv/bin/python -m utils.secrets_vault remove GMAIL_APP_PASSWORD
.venv/bin/python -m utils.secrets_vault show

Vault contents (file EncryptedKeyring):

  TELEGRAM_BOT_TOKEN = 87******************************************wE
  TELEGRAM_USER_ID = 87******36
  ENCRYPTION_KEY = FU****************************************o=
### the encryption key is in unknown state. keep it
python3 release_main.py --connect-gmail hyaubry@gmail.com --gmail-auth app_password
.mailtiday --connect-gmail hyaubry@gmail.com --gmail-auth app_password
