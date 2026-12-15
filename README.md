# MailTiday

**Local AI email assistant for inbox organization and estimated spending.**

MailTiday works alongside your existing Gmail inbox. It classifies incoming
messages, applies configurable read/keep rules, collects original receipt and
document attachments, and extracts transaction details into estimated expense
records. Optional Telegram commands provide processing summaries and review tools.

Gmail is the currently supported provider. Outlook and Yahoo support are not
included in this release.

## Expense Estimates, Not Receipts

Downloaded merchant-issued receipts remain original documents. Records generated
from transaction emails are **AI-generated estimates**, not replacement receipts,
proof of purchase, verified accounting entries, or tax documents. Amounts,
merchants, dates, duplicates, and totals may be incorrect. Review estimates against
original receipts and bank statements before relying on them.

## Privacy

With the local LLM backend, AI inference runs on your computer using a GGUF model.
Email access still connects to Gmail over IMAP. Optional Telegram and gTTS audio
features use external services, so MailTiday is not a fully offline application.
Credentials are configured through the existing credential vault.

## Build from source for a Release
#2026-1212
python3 -m venv .venv
.venv/bin/python3 -m pip install -r requirements-release.txt
### 1-2GB per job, my pc has 4gb, so 2jobs
python3 scripts/build_release.py --jobs 8



## Run a Packaged Release

Keep the entire extracted distribution together. On macOS and Linux:

```sh
sh ./setup.sh
# Save your license, then install the signed resource bundle:
./mailtiday --install-resource-bundle /path/to/resources.bundle
./mailtiday
```

On Windows, run `.\setup.cmd`, install the resource bundle with
`.\mailtiday.exe --install-resource-bundle <bundle-path>`, then run `.\mailtiday.exe`.
Native release ZIP archives are named `mailtiday-<os>-<architecture>.zip`.
Extract the entire ZIP before running setup; administrator access is not required.
These setup scripts are not signed OS installers.

Setup creates a user `.env` from `.env.example` only if missing,
downloads a missing model from `LLM_MODEL_URL`, checks its GGUF header and
the release-embedded SHA-256, then loads it with llama.cpp and tests
real inference before opening credential setup. The template downloads Qwen2.5
7B Q4_K_M (about 4.7 GB); allow additional disk space and sufficient RAM for
the model and configured context. Existing models/configuration are not replaced.
Download or inference failure stops setup with a nonzero exit code.

`AGENT_DATA_DIR=.gmail_agent` resolves relative to the user's home on every OS.
`LLAMA_MODEL_PATH=llm/Qwen2.5-7B-Instruct-Q4_K_M.gguf` resolves relative to that
data directory; absolute paths and `~` paths are also supported. The legacy
`GMAIL_AGENT_DATA_DIR` override takes precedence. Source runs can use another
model by updating the path, download URL and checksum together. Older source
configurations without a model path retain the 1.5B default.
Run `./mailtiday --verify-model` (Windows: `.\mailtiday.exe --verify-model`)
to check an existing model without downloading or accessing credentials.
Compiled releases require the approved model contents and local backend; changing
the filename or configured checksum does not authorize a different model.
Prompt resources require a separately supplied signed bundle. After saving the
license, install it with `./mailtiday --install-resource-bundle
/path/to/resources.bundle` (on Windows, use `.\mailtiday.exe`). After renewing
the license, reinstall the reusable Free bundle or obtain a new matching Pro
bundle. The Pro issuer sends the personalized bundle with the license.
Development guides are not the customer archive.

## Run From Source

Use Python 3.12 and install `requirements-release.txt` in a virtual environment
for the local LLM and packaging dependencies. Copy `.env.example` to
`.env` when configuration overrides are needed; never include private
configuration or vault data in release archives.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-release.txt
cp .env.example .env
.venv/bin/python -m utils.secrets_vault setup
.venv/bin/python main.py
```

Run these commands from this repository's root; there is no enclosing `core/`
directory. On Windows, use `py -3.12 -m venv .venv` and
`.\.venv\Scripts\python.exe` instead of `.venv/bin/python`.
Never copy an existing virtual environment when moving a checkout: recreate it
at its new path. See [repository layout](docs/PROJECT_STRUCTURE.md) and
[migration details](docs/REPOSITORY_MIGRATION.md).

## Gmail Polling Configuration

Mailbox monitoring polls all configured accounts rather than relying on IMAP IDLE
notifications. Each scan checks unread mail using the existing processing rules.
A failed scan is logged and retried on the next cycle.
After the startup scan, monitoring waits for the configured interval before
scanning again.

The public [configuration example](.env.example) exposes:

```dotenv
# Seconds between completed scans (default: one minute).
EMAIL_CHECK_INTERVAL=60
```

Set a positive integer in your `.env` or environment and restart MailTiday.
Existing overrides remain effective. Scans run sequentially, so processing time
adds to the interval; polling does not guarantee delivery within 60 seconds.
Packaged setup preserves existing configuration files; edit the user configuration
created by setup to change its interval.
The source default is `.env` at the repository root; packaged releases use
`~/.gmail_agent/.env`. `GMAIL_AGENT_CONFIG_FILE` overrides the path.
Existing `config.env` files remain supported when `.env` is absent; rename the
existing file to `.env` to migrate without losing overrides. Environment variables
take precedence over file values. Keep `.env` private; only `.env.example` is public.

## Licenses

Email processing requires a signed trial or Pro license. Request a trial by
running `./mailtiday --device-id` (use `mailtiday.exe` on Windows) and sharing
the displayed device ID with the seller. A trial permits one Gmail account and
up to 50 emails per local day for the 30-day period stated in the license; it
does not enable generated expense estimates. The trial counter uses the
credential keyring and requires it to be accessible. MailTiday Pro licenses are perpetual
for eligible builds, with an update-eligibility date rather than a runtime expiry.
Existing signed licenses continue to work after this rename.
Older Mac device-bound licenses may require reissue for the updated device ID;
contact the seller if the existing license no longer matches.

The packaged setup script checks the user's license location. If no valid signed
license is installed, it opens a prefilled email draft addressed to
`LICENSE_REQUEST_EMAIL` (default: `freelicense@cyzm.ca`) and prompts for the
downloaded license file. The user must review and send the draft; the installer
does not send email or wait for the reply. A received license is signature- and
device-validated before it is copied to the user license location. To import it
later, run `./mailtiday --install-license /path/to/license.lic` (Windows:
`.\mailtiday.exe --install-license <path>`), or rerun `--setup-license`.

Put the signed license in `~/.gmail_agent/license.lic`, or use
`GMAIL_LICENSE_FILE`. Licensing/build guides in the source repository describe
issuance and current limitations; product licensing is not a legal EULA.

## Compatibility and Development

From the repository root, run `./scripts/cleanup.sh` to remove generated
Python/tool caches, bytecode, `.tmp`/`.temp` files, editor backup files ending in
`~`, and coverage data in this repository only. It also removes `build/`, `dist/`,
`tmp/`, `temp/`, and `htmlcov/` at its root. The script works from any working
directory, never cleans sibling repositories, and does not follow directory symlinks.

Cleanup preserves virtual environments, dependency directories, `.git`, `.github`,
`.vscode`, `.env`, encrypted resources, licenses, saved backups, logs, and application
data. It does not clean the runtime data in `~/.gmail_agent` or system temporary
directories. Files installed in `.venv/` or legacy `venv/` directories (including
their bytecode, shared libraries, and package metadata) are dependencies, not
project temporary files, and are deliberately preserved. Stop builds and tests
before running cleanup.

MailTiday is the product name. Internal `gmail` modules, `GMAIL_*` environment
variables, `~/.gmail_agent`, the `gmail_agent` vault service, signing-key locations,
and existing operating-system service IDs are retained for compatibility.
The repository directory does not need to be renamed. Do not move vault entries
or generate a new signing key just to change the product name.


Run focused, offline development tests from this repository root:

```sh
.venv/bin/python -m pytest tests/test_cleanup.py tests/test_gmail_polling.py tests/test_release.py tests/test_build_prepare.py -q
```

MailTiday Free and MailTiday Pro are separate server repositories, not runtime
Python dependencies of this application. Revocation server source belongs to
MailTiday Pro. See the [license compatibility contract](docs/LICENSE_CONTRACT.md)
before changing issuance or verification.


Latest release changes #2026-1214
Free: signed demo bundle with seven broad categories; messages are kept for review.
Pro: license service generates and emails a matching encrypted bundle with each license.
Model: compiled releases check the approved model’s SHA-256 before loading.
Operations: added a Pro deployment/control script.
Before deployment: the new control script does not yet handle the Pro resource encryption credential. Pro delivery needs that credential. The model check and bundle encryption also do not prevent extraction by a determined local user.

############## bundle decryption key
signed license token
        |
        v
PBKDF2-SHA256
salt = mailtiday-resource-key-v1
iterations = 200000
        |
        v
Fernet key
        |
        v
decrypt bundle/resource .enc files

