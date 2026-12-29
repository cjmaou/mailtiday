# MailTiday

MailTiday is a local AI Gmail assistant that:

- classifies and organizes email;
- downloads original receipt/document attachments;
- generates estimated expense records;
- supports local learning and optional Telegram commands;
- runs as a source checkout or as a native standalone release.

Gmail is the supported mail provider. Generic IMAP and personal Outlook.com
are available experimentally, but have not yet been verified against live
providers. Expense records are estimates, not
merchant-issued receipts or verified accounting records. Review them against
original receipts and bank statements.

The local Trial lasts 30 days with all Pro features. After it ends, mail
processing stops until Pro is installed; your data remains available. Pro
provides perpetual use of eligible versions and includes 12 months of updates
and support. Automatic update checks contact the publisher's website.

## Run a packaged release

See [USER_INSTALL.md](USER_INSTALL.md) for requirements, browser sign-in, Trial/Pro,
updates, and troubleshooting. Extract the entire native ZIP to its permanent
location, then run:

```sh
sh ./setup.sh
./mailtiday
```

Windows:

```powershell
.\setup.cmd
.\mailtiday.exe
```

The ZIP contains a single executable plus setup scripts and documentation.
Setup installs the resources embedded in the executable and downloads the
checksum-locked model separately if needed. No separate resource bundle or
Trial license is required.
Setup reuses a checksum-verified model; an invalid model is backed up only
after a replacement has downloaded and passed verification.
`AGENT_DATA_DIR=.gmail_agent` uses the user's home directory. The model,
configuration, license and user data are stored under `~/.gmail_agent` unless
the compatible `GMAIL_AGENT_DATA_DIR` override is set.

Verify an existing model without downloading or contacting credentials:

```sh
./mailtiday --verify-model
```

## Run from source

Use Python 3.12.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
.venv/bin/python -m utils.secrets_vault setup
.venv/bin/python main.py
```

On Windows:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.venv\Scripts\python.exe -m utils.secrets_vault setup
.\.venv\Scripts\python.exe main.py
```

Run commands from the repository root. Keep `.env`, credentials, vault data,
licenses and private signing keys outside release archives.

To exercise the packaged release launcher from source:

```sh
.venv/bin/python release_main.py --help
```

## Gmail setup

Source runs need a publisher-provided Google Desktop OAuth client JSON. Set
`GMAIL_OAUTH_CLIENT_FILE` in the environment or `.env`; standard native releases
embed the Desktop client configuration, including its client secret, in the
executable. Anyone receiving the release can extract it; it is not a private
credential. From the repository root, connect Gmail in the browser:

```sh
.venv/bin/python release_main.py --connect-gmail --gmail-auth oauth
```

An explicit app-password connection is also supported:

```sh
.venv/bin/python release_main.py --connect-gmail you@gmail.com --gmail-auth app_password
```

For packaged Gmail setup, see the [installation guide](USER_INSTALL.md#connect-multiple-gmail-accounts).

Configure mailbox polling with `EMAIL_CHECK_INTERVAL` in `.env`. The default is
60 seconds between completed scans. Automatic scans do not send Telegram
notifications. In a private chat with the configured Telegram user, use
`/today` to pull today's locally recorded processing decisions and the latest
scan status, or `/reprocess_24h` to reprocess read and unread Inbox mail from
the preceding 24 hours. This bypasses the processed-email tracker; existing
receipts are deduplicated. `/check_email` remains as a compatibility alias.
The daily report uses the machine's local day and is not a list of all emails
received today.

### Classification routing

MailTiday applies explicit user and system rules first, then a local ML model
trained on user-confirmed corrections. If the personal model abstains or is
unavailable, an optional public classifier is tried before the LLM. The loader
uses `gmail/email_classifier_model.json`. Restart after
changing the model file. Missing or invalid public models do not prevent
personal ML or LLM classification.

Both models must meet their evidence and confidence checks (at least 0.90
confidence). A prediction only bypasses the LLM if its category is in
`GMAIL_ML_CATEGORIES`; otherwise it runs in shadow mode. Explicit authentication
failures and independently protected senders or subjects bypass ML. Safety and
classification guards still apply to ML predictions. Receipt-eligible ML
classifications can make a separate LLM call to extract receipt details. DEBUG
traces identify the model with `source=personal` or `source=public`.

The public model file is optional and is not automatically included in packaged
releases. Models exported from personal training data can still reveal sensitive
information through their vocabulary or weights; review and authorize them
before sharing. The personal learning database remains local to the profile.

The per-scan `Classification routing` log reports the number of messages
handled by rules and ML, LLM classification and extraction calls, and the
percentage of messages using the LLM at least once. This measures progress
toward a below-10% target, but does not impose a quota: new profiles, unfamiliar
mail, and receipt extraction can exceed it. The model requires at least 40
confirmed examples across at least two categories with eight examples each;
its confidence score is not a guarantee of accuracy. Review corrections help
train future predictions. This routing detail is logged at DEBUG level.

### Logging

Source runs default to `LOG_LEVEL=INFO`. At INFO, each processed email gets one
short line with its ID, category, action, read confirmation and receipt status;
implementation details are logged at DEBUG instead. Warnings and errors remain
visible. Set `LOG_LEVEL=DEBUG` in the environment or source configuration to
diagnose a problem, and treat debug logs as sensitive. Compiled releases always
use the concise INFO policy and do not allow DEBUG logging via environment settings.

### Approve a purchase in Telegram

Use `/review` for held purchases or `/recent` for previously processed emails.
Check the merchant, amount, date and reason against the original email, then
tap **Approve and save expense**. **Correct** only confirms the category; it
does not create an expense. A purchase remains in `/review` after **Correct**
until it is approved; use `/review 2`, `/review 3`, and so on for more pages.
Previously confirmed purchases still present in the decision log also reappear
for review. Approval saves an estimated receipt, leaves the
email unread, and reports if the receipt was already saved. It requires an
eligible Trial or Pro license. Missing or invalid amounts and missing merchants
must be checked in the original email; the bot cannot edit those fields. If the
date is missing or invalid, today's date is used and the bot warns you.

## Experimental standard IMAP setup

See the [IMAP setup instructions](USER_INSTALL.md#other-imap-providers).
This path has not been verified with live providers or a packaged release.

## Experimental Outlook.com setup

See the [Outlook.com setup instructions](USER_INSTALL.md#personal-outlookcom).
This path has not been verified with live providers or a packaged release.

## Experimental regional catalogs

The existing full catalog remains the default. To opt in, select `core`,
`canada`, `us`, or `canada-us` for the whole profile:

```sh
mailtiday --catalog-profile canada
```

Restart all running MailTiday processes after changing the selection. Use
`--catalog-profile legacy` to return to the existing prompt and bank routing.
Regional profiles currently use generic receipt extraction for **all** banks,
including TD, because regional bank-template membership has not been validated.
Classification and extraction quality have not yet been measured.

Regional selection requires a current resource bundle. Existing signed bundles
continue to work with the legacy profile; install a newly signed bundle before
selecting a regional profile. For a fresh unsigned source profile, build resources
with `python -m scripts.build_prompts --output-dir /path/to/profile/config`.
Do not rebuild files inside a signed deployment.

## Build a release

Install the release dependencies in a fresh Python 3.12 environment:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-release.txt
```

Windows:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-release.txt
```

The standard build requires a complete signed plaintext Pro resource bundle and
the publisher-owned Google Desktop OAuth client JSON. For an experimental
non-Google build, replace `--oauth-client ...` with `--without-google-oauth`
and pass the same flag when auditing. Google browser sign-in will not work in
that build; explicit Gmail app-password authentication remains available.
The Desktop JSON must include `client_secret`. It is embedded, not protected; never use a confidential
web-client secret or user tokens. Keep the input JSON and build intermediates
out of Git and secure them on the build machine.
Before a public release,
follow the version, build-date, and publishing checks in
[docs/RELEASES.md](docs/RELEASES.md) in the source checkout (not included in
the customer ZIP):

```sh
.venv/bin/python scripts/build_release.py --dry-run
.venv/bin/python scripts/build_release.py \
  --jobs 4 \
  --output-dir build/nuitka-linux \
  --resource-bundle /secure/path/pro-resources.bundle \
  --oauth-client /secure/path/google-oauth-client.json
.venv/bin/python scripts/build_release.py \
  --audit-dir build/nuitka-linux/release_main.dist
```

Use a lower `--jobs` value on memory-limited machines.

Windows PowerShell:

```powershell
.\.venv\Scripts\python.exe scripts\build_release.py --dry-run
.\.venv\Scripts\python.exe scripts\build_release.py `
  --jobs 4 `
  --output-dir build/nuitka-windows `
  --resource-bundle C:\secure\pro-resources.bundle `
  --oauth-client C:\secure\google-oauth-client.json
.\.venv\Scripts\python.exe scripts\build_release.py `
  --audit-dir build/nuitka-windows/release_main.dist
```

The build script does not cross-compile. Build and test separately on Linux,
Windows and macOS. The script creates a ZIP and SHA-256 sidecar under `dist/`;
the ZIP includes the customer installation guide. Code signing and macOS
notarization must be completed separately before public distribution.
The onefile executable embeds the signed resources and verifies them on first
use. New releases replace recognized resources in the profile and back up the
old files under `resource-backups`; other user data is preserved. The audit runs
the release executable to verify its embedded resources and Google configuration;
only audit binaries you trust.

Use a fresh `--output-dir` for every build. Test setup and the extracted release
on a clean target; after setup, check with:

```sh
./mailtiday --smoke-test
./mailtiday --verify-model
```

## Sign resource bundles

Sign a resource bundle on the trusted issuance machine:

```sh
.venv/bin/python scripts/build_prompts.py --config secret/categories.yaml
.venv/bin/python scripts/build_resource_bundle.py \
  --edition pro \
  --version 2026.12.17.1 \
  --source-dir config \
  --output /secure/path/pro-resources.bundle
```

The signing key is loaded from `~/.mailtiday/private_key.pem` by default. Keep
it private and never copy it into the application or a release archive.

## Sign and verify licenses

Run `.venv/bin/python scripts/license_tool.py` without arguments to see its options.

### Pro license

Generate the one-time issuer key pair once:

```sh
.venv/bin/python scripts/license_tool.py init
```

The private key is stored outside the repository. The public key is written to
`utils/license_pubkey.py` and ships with the app.

Issue an ordinary Pro license:

```sh
.venv/bin/python scripts/license_tool.py issue \
  --email customer@example.com \
  --months 12 \
  --major-versions 1 \
  --out pro.lic
```

Verify license files:

```sh
.venv/bin/python scripts/license_tool.py verify pro.lic
```

Display the decoded payload of a license file:

```sh
.venv/bin/python scripts/license_tool.py inspect pro.lic
```

Inspection does not verify the signature or license validity; use `verify` for that.

Install a paid license:

```sh
./mailtiday --install-license /path/to/pro.lic
```

For source runs, use `.venv/bin/python release_main.py --install-license`.

## Tests

Run focused offline checks:

```sh
.venv/bin/python -m pytest \
  tests/test_cleanup.py \
  tests/test_gmail_polling.py \
  tests/test_release.py \
  tests/test_build_prepare.py \
  tests/test_license_content.py \
  tests/test_local_trial.py \
  -q
```

Run cleanup:

```sh
./scripts/cleanup.sh
```

## License and release references

These references are available in the source checkout, not the customer ZIP.

- [Licensing overview](docs/LICENSING.md)
- [License wire-format contract](docs/LICENSE_CONTRACT.md)
- [Release build instructions](docs/RELEASES.md)
- [Project structure](docs/PROJECT_STRUCTURE.md)

#########################public ML model
$ python3 -m gmail.public_model --csv gmail/public_emails.csv --min-domains 1 --out gmail/email_classifier_model.json