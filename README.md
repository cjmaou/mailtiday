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
sh ./setup.sh
# Save your license, then install the matching bundle supplied by the seller:
./mailtiday --install-resource-bundle /path/to/your.bundle
./mailtiday
```

On Windows, run `.\setup.cmd`, install the matching bundle with
`.\mailtiday.exe --install-resource-bundle <bundle-path>`, then run `.\mailtiday.exe`.
Native release ZIP archives are named `mailtiday-<os>-<architecture>.zip`.
Extract the entire ZIP before running setup; administrator access is not required.
These setup scripts are not signed OS installers.

Setup creates a user `config.env` from the public template only if missing,
downloads a missing model from `LLM_MODEL_URL`, checks its GGUF header and
`LLM_MODEL_SHA256` (when configured), then loads it with llama.cpp and tests
real inference before opening credential setup. The template downloads Qwen2.5
7B Q4_K_M (about 4.7 GB); allow additional disk space and sufficient RAM for
the model and configured context. Existing models/configuration are not replaced.
Download or inference failure stops setup with a nonzero exit code.

`AGENT_DATA_DIR=.gmail_agent` resolves relative to the user's home on every OS.
`LLAMA_MODEL_PATH=llm/Qwen2.5-7B-Instruct-Q4_K_M.gguf` resolves relative to that
data directory; absolute paths and `~` paths are also supported. The legacy
`GMAIL_AGENT_DATA_DIR` override takes precedence. To use another model, update
the path, download URL and checksum together in the user's configuration.
Older configurations without a model path retain the 1.5B default.
Run `./mailtiday --verify-model` (Windows: `.\mailtiday.exe --verify-model`)
to check an existing model without downloading or accessing credentials.
Encrypted prompt resources require the separately supplied bundle matching your
signed license. After saving the license, install that bundle with
`./mailtiday --install-resource-bundle /path/to/your.bundle` (on Windows, use
`.\mailtiday.exe`). A renewed license requires a new matching bundle.
Development guides are in the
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

The packaged setup script checks the user's license location. If no valid signed
license is installed, it opens a prefilled email draft addressed to
`LICENSE_REQUEST_EMAIL` (default: `license-free@cyzm.ca`) and prompts for the
downloaded license file. The user must review and send the draft; the installer
does not send email or wait for the reply. A received license is signature- and
device-validated before it is copied to the user license location. To import it
later, run `./mailtiday --install-license /path/to/license.lic` (Windows:
`.\mailtiday.exe --install-license <path>`), or rerun `--setup-license`.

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