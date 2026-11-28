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

## Run a Packaged Release

Keep the entire extracted distribution together. On macOS and Linux:

```sh
./mailtiday --smoke-test
./mailtiday --setup
./mailtiday
```

On Windows, use `mailtiday.exe`. Native release archives are named
`mailtiday-<os>-<architecture>`. Signed installers are not yet provided.

The default model location is
`~/.gmail_agent/llm/qwen2.5-1.5b-instruct-q4_k_m.gguf`. A different model can be
selected with `LLAMA_MODEL_PATH`. Encrypted prompt resources also need their
matching key provisioned in the vault; a newly generated key cannot decrypt an
existing resource bundle. Development guides are in the
[source repository](https://github.com/cjmaou/gmail_agent), not the customer archive.

## Run From Source

Use Python 3.12 and install `requirements-release.txt` in a virtual environment
for the local LLM and packaging dependencies. Copy `config_env_template.txt` to
`config.env` when configuration overrides are needed; never include private
configuration or vault data in release archives.

```sh
python -m utils.secrets_vault setup
python main.py
```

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

Put the signed license in `~/.gmail_agent/license.lic`, or use
`GMAIL_LICENSE_FILE`. Licensing/build guides in the source repository describe
issuance and current limitations; product licensing is not a legal EULA.

## Compatibility and Development

MailTiday is the product name. Internal `gmail` modules, `GMAIL_*` environment
variables, `~/.gmail_agent`, the `gmail_agent` vault service, signing-key locations,
and existing operating-system service IDs are retained for compatibility.
The repository directory does not need to be renamed. Do not move vault entries
or generate a new signing key just to change the product name.

Build/release gates, architecture and MCP transport documentation are maintained
in the [source repository](https://github.com/cjmaou/gmail_agent). Developer
folders and documentation are not included in customer distributions.

Build a native Nuitka distribution on each target platform:

```sh
python scripts/build_release.py --dry-run
python scripts/build_release.py
```