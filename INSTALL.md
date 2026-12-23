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

## Setup and start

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
mailtiday
```

Replace `/path/to/mailtiday-linux.zip` with the downloaded ZIP's path. Ensure
`~/.local/bin` is on `PATH`; if the `mailtiday` command is not found, add that
directory to `PATH` and open a new terminal.

echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc && source ~/.bashrc


**macOS**

Extract the ZIP, open a terminal in the extracted folder, and run:

```sh
sh ./setup.sh
./mailtiday
```

**Windows PowerShell**

Extract the ZIP, open a terminal in the extracted folder, and run:

```powershell
.\setup.cmd
.\mailtiday.exe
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
installation can still finish. Reconnect later:

```sh
# Linux
mailtiday --connect-gmail --gmail-auth oauth

# macOS (from the extracted folder)
./mailtiday --connect-gmail --gmail-auth oauth
```

On Windows, use `.\mailtiday.exe --connect-gmail --gmail-auth oauth`. An
explicitly chosen Google app password remains available with
`--gmail-auth app_password` and an email address. Never put passwords or tokens
in `.env`.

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

## Building a release (publisher only)

Customers can skip this section. Run these commands from the source repository,
not the extracted customer ZIP. Build natively on each target operating system
and architecture; the builder does not cross-compile.

1. Use Python 3.12 and install `requirements-release.txt` in `.venv`. Before
   building, set the release `BUILD_DATE` and `APP_MAJOR_VERSION` in
   `utils/license.py` and `APP_VERSION` in `utils/update_check.py`. The
   major versions must match.
2. On the trusted signing machine, ensure `config` contains the complete
   current resources. If they need regeneration, run:

   ```sh
   .venv/bin/python scripts/build_prompts.py --config secret/categories.yaml
   ```

3. Build the signed resource bundle with the existing key:

   ```sh
   .venv/bin/python scripts/build_resource_bundle.py \
     --edition pro --version 2026.12.20.1 \
     --source-dir config --key-dir /etc/mailtiday-pro/keys/ \
     --output build/issuer/resources.bundle
   ```

   `--key-dir` must contain `private_key.pem`, which must match the
   application's public verification key. Use a new bundle version for each
   resource release. The output path is an example; the command replaces an
   existing bundle at that path. Keep the private key on the trusted machine
   and never include it in the customer ZIP.

4. Transfer only the signed bundle to the build machine. Obtain the publisher's
  Google Desktop OAuth client JSON from Google Cloud; do not use user tokens or
  a service-account or confidential web-client JSON. The builder embeds its
  required `client_secret` in the executable; anyone receiving the release can extract it.
  Keep the input JSON and build intermediates out of Git and secure them on the
  build machine. Replace the OAuth path below with its actual path:

   ```sh
   .venv/bin/python scripts/build_release.py --dry-run
   .venv/bin/python scripts/build_release.py \
     --output-dir build/nuitka-release \
     --resource-bundle build/issuer/resources.bundle \
     --oauth-client /path/to/google-oauth-client.json
   .venv/bin/python scripts/build_release.py \
     --audit-dir build/nuitka-release/release_main.dist
   ```

   For an experimental build without Google browser sign-in, replace the
   `--oauth-client` option with `--without-google-oauth` and also pass
   `--without-google-oauth` to the audit command. Gmail app-password sign-in
   remains available.

   On a separate build machine, replace the bundle path with the transferred
   file's path. Use a fresh output directory for each build. The builder audits
   the distribution, runs its executable to verify the embedded resources and
   Google configuration, runs a packaged smoke test, and writes a platform ZIP
   and SHA-256 sidecar under `dist/`. Only audit binaries you trust. No Free or
   Trial license is bundled.

5. Test the extracted ZIP on a clean target using the setup steps above,
   including real Gmail sign-in, model inference, Trial/Pro, and update
   notifications. Sign and notarize releases as appropriate before publishing.
