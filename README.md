# MailTiday

MailTiday is a local AI Gmail assistant that:

- classifies and organizes email;
- downloads original receipt/document attachments;
- generates estimated expense records;
- supports local learning and optional Telegram commands;
- runs as a source checkout or as a native standalone release.

Gmail is the supported mail provider. Expense records are estimates, not
merchant-issued receipts or verified accounting records. Review them against
original receipts and bank statements.

The local Trial lasts 30 days with all Pro features. After it ends, mail
processing stops until Pro is installed; your data remains available. Pro
provides perpetual use of eligible versions and includes 12 months of updates
and support. Automatic update checks contact the publisher's website.

## Run a packaged release

See [INSTALL.md](INSTALL.md) for requirements, browser sign-in, Trial/Pro,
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

Setup installs the resources bundled in the ZIP and downloads the model if
needed. It does not require a separate resource bundle or Trial license.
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
`GMAIL_OAUTH_CLIENT_FILE` in the environment or `.env`; native releases include
the public client configuration. Connect Gmail in the browser:

```sh
.venv/bin/python release_main.py --connect-gmail --gmail-auth oauth
```

An explicit app-password connection is also supported:

```sh
.venv/bin/python release_main.py --connect-gmail you@gmail.com --gmail-auth app_password
```

Configure mailbox polling with `EMAIL_CHECK_INTERVAL` in `.env`. The default is
60 seconds between completed scans.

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

The build requires a complete signed plaintext Pro resource bundle and the
publisher-owned Google Desktop OAuth client JSON. Before a public release,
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
