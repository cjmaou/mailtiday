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
python3 scripts/build_release.py --jobs 8 --resource-bundle /secure/path/free-resources.bundle --free-license /secure/path/free.lic --oauth-client /secure/path/google-oauth-client.json



## Run a Packaged Release

Keep the entire extracted distribution together. On macOS and Linux:

```sh
sh ./setup.sh
# Optional: install a newer signed resource bundle:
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
Releases include a signed plaintext resource bundle, staged on first use.
To update it, run `./mailtiday --install-resource-bundle /path/to/resources.bundle`
(on Windows, use `.\mailtiday.exe`). Resources no longer use Fernet, a vault
prompt key, or a license-derived key. Both Free and Pro bundles are reusable
across license renewals. Signatures and checksums are verified on installation
and compiled startup; feature entitlements are checked separately.
Development guides are not the customer archive.

## Run From Source

Use Python 3.12 and install `requirements-release.txt` in a virtual environment
for the local LLM and packaging dependencies. Copy `.env.example` to
`.env` when configuration overrides are needed; never include private
configuration or vault data in release archives.

Source mailbox processing also requires a valid signed entitlement. Obtain the
reusable `free.lic` from the existing Free issuer and place it in this repository's
root, then verify it as shown below. An existing valid Pro or signed trial license
is also accepted. A source checkout does not issue Free automatically; without a
valid entitlement, scans stop before mailbox fetching or AI inference. Do not
create new signing keys or copy issuer private keys into the app.
`mailtiday-infra` provisions the key. In the `mailtiday-free` checkout on the
trusted issuer machine, create the reusable entitlement once (replace the
example with a non-personal issuer address):

```sh
.venv/bin/python scripts/license_tool.py issue-free --email free@example.invalid --out free.lic
```

Transfer only the signed output to this app checkout. The command refuses
overwrites; reuse an existing static Free license instead of reissuing it for
each build.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-release.txt
cp .env.example .env
.venv/bin/python scripts/license_tool.py verify free.lic
.venv/bin/python scripts/build_prompts.py --config secret/categories.yaml
.venv/bin/python -m utils.secrets_vault setup
.venv/bin/python main.py
```

Run these commands from this repository's root; there is no enclosing `core/`
directory. On Windows, use `py -3.12 -m venv .venv` and
`.\.venv\Scripts\python.exe` instead of `.venv/bin/python`.
Never copy an existing virtual environment when moving a checkout: recreate it
at its new path. See [repository layout](docs/PROJECT_STRUCTURE.md) and
[migration details](docs/REPOSITORY_MIGRATION.md).

## Gmail Sign-In and Reconnection

Fresh credential setup recommends **Sign in with Google** in your system
browser. MailTiday never asks for your Google account password or reads browser
cookies. Offline authorization refreshes automatically; there is no fixed
manual-refresh schedule. Google may still revoke authorization or require
consent again.

Connect, reconnect, or switch just one account:

```sh
./mailtiday --connect-gmail you@gmail.com --gmail-auth oauth
# Optional alternative, with a hidden app-password prompt:
./mailtiday --connect-gmail you@gmail.com --gmail-auth app_password
```

For source runs, replace `./mailtiday` with `.venv/bin/python release_main.py`.
App passwords require an eligible Google account with 2-Step Verification and
can also be revoked. Existing comma-separated vault/environment accounts still
work; setup does not force them to reconnect.

Each replacement is tested against readonly Gmail INBOX before saving.
Failed sign-in leaves the previous connection intact. Non-secret account/method
metadata lives in `accounts.json` under the resolved user-data directory;
passwords and refresh tokens remain in the protected user vault. Access tokens
are memory-only. Learning, trial timestamps and other mailboxes are untouched.
Existing clients pick up method changes on their next connection check.
Restart the agent to load newly added mailboxes; active-license mailbox limits
still apply, and extra stored accounts are not deleted.

**Publisher/release prerequisite:** Supply an application-owned Google Desktop
client via `--oauth-client FILE` when building. Source developers can use
`GMAIL_OAUTH_CLIENT_FILE`; compiled releases ignore that override. Desktop client
metadata is public-client configuration, not a secret an executable can protect;
never supply user tokens. No production client or consent approval is supplied
by this repository. Ordinary customers should not create their own Cloud project.

Both authentication methods use the existing IMAP processing path. Google IMAP
OAuth requires `https://mail.google.com/`. Google verification is **deferred
until after market validation**. Keep Google's unverified-app warning; MailTiday
also explains that Google can restrict/block access and testing authorizations
have limited lifetimes. Unverified OAuth is only for qualifying personal/testing
use, not a promise of unrestricted public sign-in. App-password IMAP does not
require an OAuth app review. A warning does not waive Google's policies:
verification/scope justification and any applicable assessment must be addressed
before unrestricted public OAuth rollout. Google may require a narrower Gmail
API integration. See
[Google's desktop OAuth guidance](https://developers.google.com/identity/protocols/oauth2/native-app)
and [Gmail's XOAUTH2 requirements](https://developers.google.com/workspace/gmail/imap/xoauth2-protocol).
Local protocol/mock tests do not establish live Google sign-in or approval.

## Full-Wipe Uninstall

Normal upgrades/reinstalls preserve data. A separately confirmed wipe is available:

```sh
./mailtiday --full-wipe "$HOME/.gmail_agent"
```

Stop all agents, services and MCP children first. Back up/export learning and
save your Pro license. The command displays the exact path and requires typing
`DELETE <that exact absolute path>`; Enter cancels without unlocking the vault.
It deletes the entire recognized profile (including locally cached models),
its local-trial/Free-quota keys and active managed Gmail credentials. A clean
installation can then start a new local trial. This is intentionally not
tamper-proof offline licensing.

New empty profiles receive an ownership marker. Unmarked existing directories,
copied markers, unsafe paths, symlink/junction redirection, nested mounts and
live process leases are refused. Existing pre-marker data is never silently
adopted or deleted; back it up and manage its removal manually if necessary.
An interrupted wipe blocks normal startup until the same wipe is retried or a
backup is restored. Files configured outside the profile, shared/legacy vault
entries, orphaned credentials from earlier cleanup failures, and other profiles
are not removed. No whole OS credential store is deleted.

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

Releases bundle a verified static `free.lic`. First launch starts a 30-day trial
with Pro features and account allowances. After expiry, capped Free retains the
first configured mailbox and 50 emails per local day, without generated expense
estimates or Pro reports. Other accounts and local learning data are preserved.
Readable trial state is HMAC-authenticated using a random secret in the user's
protected keyring; it is not encrypted. Quota storage also needs an accessible
protected keyring. Existing signed trials retain their original dates/daily limits
and receive Pro features/accounts while valid, without another 30 days.
MailTiday Pro licenses are perpetual
for eligible builds, with an update-eligibility date rather than a runtime expiry.
Existing signed licenses continue to work after this rename.
Older Mac device-bound licenses may require reissue for the updated device ID;
contact the seller if the existing license no longer matches.

The packaged setup script accepts bundled Free without requesting seller activation.
Source installations without Free or another valid license can open a draft addressed to
`LICENSE_REQUEST_EMAIL` (default: `freelicense@cyzm.ca`) and prompts for the
downloaded license file. The user must review and send the draft; the installer
does not send email or wait for the reply. A received license is signature- and
device-validated before it is copied to the user license location. To import it
later, run `./mailtiday --install-license /path/to/pro.lic` (Windows:
`.\mailtiday.exe --install-license <path>`), or rerun `--setup-license`.

Put a paid license in `~/.gmail_agent/pro.lic`, or use
`GMAIL_LICENSE_FILE`. Existing valid `license.lic` tokens remain usable.
Licensing/build guides in the source repository describe
issuance and current limitations; product licensing is not a legal EULA.

## Learning Memory

Learning data is stored in one SQLite database:
`~/.gmail_agent/learning/memory.db`. Existing `GMAIL_AGENT_DATA_DIR` and
`AGENT_DATA_DIR` overrides select its parent profile. Rules, correction feedback,
sender observations, extraction patterns, and learned templates all use the same
store; licensing does not select a separate database.

User corrections take precedence over model observations. Learning records do
not retrain the LLM or bypass license checks. Email bodies are not retained as
prompt-learning samples; matching terms and bounded subject samples may still
contain private information. SQLite storage is not encrypted.

Before the first production release, old learning JSON and encrypted learned
templates are intentionally ignored, not imported or deleted. Configuration,
credentials and trial storage are unaffected by the learning-storage change.
Use `MemoryStore.backup()` for a consistent SQLite backup rather than copying
an active database without its WAL. Storage failures are reported rather than
silently resetting learned data.

Run focused memory and rule checks with scenario/result output:

```sh
.venv/bin/python -m pytest tests/test_memory_store.py tests/test_user_rules.py tests/test_classify_user_rules.py -v -rP
```

## Local AI Diagnostics and Guardrails

The general classification prompt is `config/classification_prompt.txt`,
generated from `secret/categories.yaml` and the base prompt template. It is
the normal category prompt, not an error fallback. Bank-specific templates
remain separate receipt-extraction resources. Rebuild source resources with:

```sh
.venv/bin/python scripts/build_prompts.py --config secret/categories.yaml
```

For a partial build, use `--only classification` for this output. Runtime
loaders, inspection tools and signed bundles use the new filename exclusively.
Previously signed bundles using the old name must be rebuilt and re-signed;
do not rename files or edit manifests inside a signed deployment. An already
running agent keeps its in-memory prompt until its next normal restart.

Source developers may set `GMAIL_AI_DEBUG_TRACE=1` to print correlated AI system
prompts, actual submitted inputs, raw output, guarded output and MCP tool
invocation/consumption events to local stderr. This is off by default, is not
written automatically to normal log files, and may expose private email data.
Credential-shaped fields are redacted; never enable it on sensitive mail.
Compiled releases ignore the flag and suppress Python DEBUG-level logging,
including MCP children, using a compile-controlled gate rather than environment
detection. Operational messages, warnings, errors and MCP protocol traffic remain.

For a source run, prefix your normal launch command with
`GMAIL_AI_DEBUG_TRACE=1` (for example,
`GMAIL_AI_DEBUG_TRACE=1 .venv/bin/python main.py`). `LOG_LEVEL=DEBUG` alone
does not enable these traces. Look at terminal stderr, not just the log file.
Startup reports whether source tracing is enabled. Requests appear only if a
scan reaches the LLM: a license/quota block, no unread mail, or a cache/rule
decision produces no AI request. Scanning uses unread (`UNSEEN`) INBOX messages,
not every message visible in Gmail. A blocked scan reports its reason rather
than a successful zero-message scan. The configured-account count is not proof
that a connection or authentication has succeeded.

Both llama.cpp and the source-only Ollama backend buffer responses before
checking distinctive internal-prompt anchors and recognizable encoded copies.
Direct extraction attempts receive a neutral refusal. Email role delimiters
are escaped as data. These are best-effort guardrails, not secrecy against an
owner of the plaintext resources or a guarantee against every model bypass.

## Compatibility and Development

Proposed changes, ordered from easy to hard with dependencies and verification
criteria, are tracked in [Change Requests](docs/CHANGE_REQUESTS.md).
The plan records implemented batches and remaining work/release gates.

From the repository root, run `./scripts/cleanup.sh` to remove generated
Python/tool caches, bytecode, `.tmp`/`.temp` files, editor backup files ending in
`~`, and coverage data in this repository only. It also removes `build/`, `dist/`,
`tmp/`, `temp/`, and `htmlcov/` at its root. The script works from any working
directory, never cleans sibling repositories, and does not follow directory symlinks.

Cleanup preserves virtual environments, dependency directories, `.git`, `.github`,
`.vscode`, `.env`, prompt resources, licenses, saved backups, logs, and application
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


## Plaintext Prompt Resources

The eleven resources in `config/` are generated from `secret/categories.yaml`
and `secret/prompt_template.txt`: seven numeric JSON bank profiles, category
YAML, sender-lookup JSON, and classification-prompt/template text. Use
`scripts/build_prompts.py` to rebuild them; no key or vault access is required.
Learned templates remain in the shared SQLite database, not these packaged files.

Bundle format 3 contains readable resources and an Ed25519-signed SHA-256
manifest. Compiled releases reject unsigned, incomplete or modified deployments.
Update signed deployments through the bundle installer, not prompt-editing
helpers. Previous encrypted bundles are intentionally unsupported before the
first production release. The independent issuers must adopt format 3 before
delivery; their deployments were not changed in this repository.

The approved local model and embedded SHA-256 checks remain required.
Plaintext prompts and local enforcement are not protection against a determined
local developer. Credential-vault protection is unchanged.

