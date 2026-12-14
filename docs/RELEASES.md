# MailTiday Native Releases

## Scope

MailTiday's release launcher is `release_main.py`. Nuitka standalone mode packages the
Python runtime, compiled application modules, dependencies, and native llama.cpp
libraries. Free and Pro prompt resources are delivered in separate signed
bundles, so resource-only updates do not require recompiling the app. A customer
does not need Python or Ollama. Keep the entire extracted distribution together,
not just the executable. The public root README, sanitized configuration template
and platform setup launcher are included; private `.env` is never packaged.
`tests/`, `testcase/`, `scripts/`, `secret/`, `doc/` and `docs/` are excluded and
rejected by the distribution audit, including empty directories. Build/development
and architecture documentation remains in the source repository.

Nuitka increases reverse-engineering effort; it is not DRM or a guarantee of
confidentiality. Locally decrypted prompts and locally enforced licensing remain
recoverable or patchable by a determined user.
Release builds enable link-time optimization and omit Python docstrings. These
reduce unused metadata and may improve optimization, but are not encryption or
strong obfuscation.

Release builds copy the application into a temporary source tree immediately before
Nuitka runs. The explicit mappings in [release/obfuscation_map.yaml](../release/obfuscation_map.yaml)
rename selected module files and their supported `from ... import ...` references
in that copy only; the checkout and Git history retain the readable filenames.
The map lives under `release/`, rather than the ignored `build/` output directory,
so it can be reviewed and versioned. Preparation rejects missing files, collisions,
unsupported imports and literal dynamic references to mapped modules. When adding a
mapping, review dynamic imports and package attribute access manually; arbitrary
identifier rewriting is not performed. Module names, strings and other metadata
may still be recoverable in the executable. The temporary source tree is removed
after compilation; generated C and the Nuitka report remain build artifacts.

To inspect a staged copy separately, run
`python scripts/build_prepare.py --output-dir /path/to/new/staged-source`.
Use a new directory and keep it private; it contains application source code.
The release command stages automatically; `--dry-run` prints an illustrative
staged entry point without creating it.

## Initial release build checklist

Build separately on each target OS and CPU architecture: the build script does
not cross-compile. Start with Ubuntu/Linux, then Windows 11, then macOS. For
MacBooks, build Apple Silicon and Intel separately if both are to be supported;
an Apple Silicon build alone does not establish Intel support. Record the OS,
architecture, source commit, dependency versions, build result and clean-machine
test result for each artifact. Do not claim support for an untested target.

The repository currently has no native-release GitHub Actions workflow. The
commands below describe local builds, not a verified CI pipeline. Local llama.cpp
builds may optimize for the build machine; choose and validate portable CPU
settings for each target, force a source build when necessary, and avoid reusing
a cached native wheel built with incompatible CPU settings. GPU/Metal builds
require separate builds and testing.

### Common preparation

1. Select the same reviewed source revision for all platforms. Set `BUILD_DATE`
   in `utils/license.py` for the release, without changing the existing license
   verification public key.
2. Verify the category and prompt changes with representative classification
   tests, then rebuild the affected encrypted resources. For category-only
   changes, use the existing `scripts/encrypt_category.py` targets `categories`
   and `fallback`. Do not rotate the encryption key merely to rebuild resources.
3. Confirm that all 11 encrypted inputs in `config/` exist and can be decrypted
   using the seller's `ENCRYPTION_KEY` in the vault or environment.
4. Arrange secure access to the existing release signing key on each trusted
   issuance machine. The separate bundle builder uses `~/.mailtiday/`
   by default; its `--key-dir` selects another directory.
   The signing key must match the application's verification key. Never put
   private keys, vaults, credentials or plaintext prompts in an artifact.
5. Install Python 3.12 and the native C/C++ toolchain for the target. Use a fresh
   virtual environment and a fresh `--output-dir` for every build. Before public
   delivery, review and freeze the dependency versions actually tested.

### 1. Ubuntu/Linux

Build on Ubuntu 22.04 or an appropriately chosen oldest supported Linux
environment, on the target architecture. Install a native C/C++ toolchain;
`requirements-release.txt` includes Linux `patchelf`.
Run from this application's repository root with its own `.venv`. Issuer
systemd credentials and deployments belong to the separate server repositories.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-release.txt
.venv/bin/python -m pytest tests/test_release.py -q
.venv/bin/python scripts/build_release.py --dry-run
.venv/bin/python scripts/build_release.py --output-dir build/nuitka-linux
.venv/bin/python scripts/build_release.py --audit-dir build/nuitka-linux/release_main.dist
```

The build produces a `.zip` archive and SHA-256 sidecar under `dist/`. Test
the extracted archive on a clean compatible Linux machine without Python
installed. Confirm the supported glibc and CPU baseline in testing; Ubuntu
compatibility does not imply compatibility with every Linux distribution.

### 2. Windows 11

On the target Windows 11 architecture, install Python 3.12 and Visual Studio
Build Tools with the C++ workload. Run these commands in PowerShell:
issues:
-tests
  FAILED tests/test_release.py::test_install_creates_config_without_replacing_existing_overrides - UnicodeDecodeError: 'gbk' codec can't decode byte 0x80 in position 318: illegal multibyte sequence
  1 failed, 39 passed, 1 skipped, 2 warnings in 5.96s
-install nuitka, 
  nuitka zstandard
-llama-cpp
  .\.venv\Scripts\python.exe -m pip install llama-cpp-python




```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-release.txt
.\.venv\Scripts\python.exe -m pytest tests/test_release.py -q
.\.venv\Scripts\python.exe scripts/build_release.py --dry-run
.\.venv\Scripts\python.exe scripts/build_release.py --output-dir build/nuitka-windows
.\.venv\Scripts\python.exe scripts/build_release.py --audit-dir build/nuitka-windows/release_main.dist
```

The build produces a `.zip` archive and SHA-256 sidecar under `dist/`. Test the
extracted distribution on a clean Windows 11 machine without Python. Code
signing is not performed by the script: sign the deliverable and verify its
signature before public distribution.

### 3. macOS / MacBook

On each supported Mac architecture, install Python 3.12 and Xcode Command Line
Tools. Confirm that the Python interpreter and native dependencies match the
intended architecture, then run:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-release.txt
.venv/bin/python -m pytest tests/test_release.py -q
.venv/bin/python scripts/build_release.py --dry-run
.venv/bin/python scripts/build_release.py --output-dir build/nuitka-macos
.venv/bin/python scripts/build_release.py --audit-dir build/nuitka-macos/release_main.dist
```

The build produces a `.zip` archive and SHA-256 sidecar under `dist/`. Test
the extracted distribution on a clean Mac without Python. The script does not
sign or notarize macOS distributions; complete Apple signing, notarization and
verification before public delivery.

### Verification and publishing

The builder audits filenames, runs a
credential-free smoke test and creates the archive and checksum. A successful
build is not a complete customer test. On each target, check the following:

- [ ] Verify the archive checksum and extract the entire distribution.
- [ ] Run `./mailtiday --smoke-test` or `.\mailtiday.exe --smoke-test`.
- [ ] Run the packaged setup launcher and confirm missing-model download,
  checksum validation and real inference; run `--verify-model` again on restart.
- [ ] Test interrupted download, invalid model, insufficient RAM/disk, paths
  containing spaces, and an upgrade preserving user config and existing models.
- [ ] Install the Free and personalized Pro bundles and test setup, vault access, license and trial
  activation, renewal, and recovery.
- [ ] Test real model inference, Gmail processing, classification, MCP startup,
  resource updates and an upgrade with existing customer data.
- [ ] Audit the actual final artifact for sensitive content, not only filenames;
  verify the platform code signature and macOS notarization where applicable.
- [ ] Publish the final archive and a checksum calculated **after** any signing,
  notarization or repackaging. The builder's earlier archive and checksum do
  not automatically incorporate subsequent changes.

Do not include generated C sources, compiler reports, signing keys, customer
licenses, developer credentials or models in the customer archive.

Outputs are under `dist/`; C sources and the compiler report stay under `build/`
and must not be distributed. A repeated local build requires a fresh
`--output-dir`, preventing stale distribution files from entering the archive.
The archive audit rejects Python source/bytecode, named credential/config files,
licenses, private-key file extensions, plaintext authoring prompts, and models.
This is a filename safeguard, not a content scanner or proof of secrecy.

### Distribution structure and file counts

```text
mailtiday-<os>-<architecture>/
  mailtiday                  mailtiday.exe on Windows
  README.md
  .env.example
  setup.sh                  setup.cmd on Windows
  <native runtime libraries and dependency data>
```

There are four named application/data files at the root, plus platform-dependent
Nuitka/runtime/dependency files. Application Python modules (including the retained
MCP transport) are compiled, not shipped as `.py` files. Each separately delivered
bundle contains 11 encrypted resources (7 bank profiles plus categories,
fallback, lookup and prompt template) and one signed manifest. Archives also have
a separate SHA-256 sidecar.

Do not publish a guessed total: each native build prints `file_count`,
`files_by_top_level` and `root_files` after audit. To check an existing distribution:

```sh
.venv/bin/python scripts/build_release.py --audit-dir build/nuitka/release_main.dist
```

On November 11, the existing local `release/` contained one tooling YAML file;
`build/nuitka-ubuntu-hardened/release_main.dist/` contained zero files, and
`build/nuitka-ubuntu-hardened-retry/release_main.dist/` contained one zero-byte
executable. None is a completed customer distribution; the audit CLI rejects
the empty executable. No completed native artifact was built/verified in this
review. Use a fresh output directory, sign resources with the existing release
key, then complete compilation/audit/smoke testing before publishing.

MCP is retained: removing it alone would not certify the current stack for
Python 3.9. The current resolved non-MCP dependencies require newer Python;
release builds remain Python 3.12. See [Python-version evidence](ARCHITECTURE_MCP.md#python-versions).

Before each release, update `BUILD_DATE` in `utils/license.py`: signed licenses
only unlock builds up to their `updates_until` date. Never change the verification
public key without a key-rotation/migration plan. Keep the signing private key and
`scripts/license_tool.py` outside customer artifacts.

## Customer Setup

Default writable layout (also on Windows, under the user's home directory):

The legacy data-directory name is intentionally retained after the MailTiday
rename so existing models, licenses, and configuration remain accessible. Internal
module names, environment variables, vault identifiers, and installed service IDs
are also unchanged. See [the project introduction](../README.md) and
[licensing overview](LICENSING.md).

## Prompt Resource Updates

Build one reusable Free bundle per resource version from the reviewed
`release/free/categories.yaml`. It contains no Pro source resources:

```sh
.venv/bin/python scripts/build_resource_bundle.py \
  --edition free \
  --version 2026.11.09.1 \
  --output /secure/path/free-resources.bundle
```

For Pro, the issuer builds and emails a personalized bundle together with each
license. Provision its encrypted Pro resources and source encryption key as
described in the independent Pro issuer deployment guide. To build a bundle
manually, on a trusted machine with the developer vault's `ENCRYPTION_KEY`:

```sh
.venv/bin/python scripts/build_resource_bundle.py \
  --edition pro --version 2026.11.09.1 \
  --license-file /secure/path/customer-license.lic \
  --output /secure/path/customer-resources.bundle
```

The Pro builder decrypts source resources in memory and re-encrypts them using
the customer's license-derived key. Keep the source key and customer license
private.

The builder loads the Ed25519 private key from `~/.mailtiday/` by
default and prompts for its passphrase if protected. Keep that private key off
customer machines and out of all archives. The same key currently signs licenses
and resource manifests, so it must be handled as a release-critical secret.

Deliver the Free bundle with trial licenses; deliver each Pro bundle only with
its matching license. The customer saves the license, then installs the bundle:

```sh
./mailtiday --install-resource-bundle /path/to/resources.bundle
```

Use `mailtiday.exe` on Windows. The installer validates the license, signature,
checksums and decryption of every required resource, then encrypts the resources
with the installed license's key before replacing files. It backs up replaced
files under `resource-backups/` and restores them if replacement fails. The
application requires all 11 resources at startup. Partial bundles are not accepted.
When a trial license changes, reinstall the Free bundle. A changed Pro token
requires a new personalized bundle. Backups encrypted with an old
license require that old token to decrypt; keep it securely if needed.
Custom encrypted files are not migrated automatically and can become unreadable
after a token change; back them up and plan their migration before renewal.

The Free bundle's shared encryption key is public: anyone with it can recover
the Free resources. A Pro customer can derive the Pro bundle key from their
license and recover its plaintext. Signatures provide authenticity, not DRM.
Old vault-key-encrypted development files are not migrated
automatically. Source runs retain the development `ENCRYPTION_KEY` workflow.

```text
~/.gmail_agent/
  license.lic
  .env                 optional user overrides
  llm/Qwen2.5-7B-Instruct-Q4_K_M.gguf
  config/                    staged encrypted prompt resources
  resource-backups/          encrypted files replaced by bundle installs
  data/
  cache/
  logs/
```

Set `AGENT_DATA_DIR` to relocate this directory: relative paths are resolved
against the user's home, not the extraction/working directory. Absolute and
`~` paths also work. Legacy `GMAIL_AGENT_DATA_DIR` takes precedence when set.
Relative `LLAMA_MODEL_PATH` paths resolve against the data directory, while
absolute and `~` model paths are expanded without rebasing. `GMAIL_LICENSE_FILE`
overrides the signed-license location and `GMAIL_AGENT_CONFIG_FILE` overrides the
user configuration path. The old `GMAIL_LICENSE=.../license.json` setting is not
the signed Ed25519 licensing mechanism. Release binaries never fall back to a
developer license in the installation directory.

After extraction:

```sh
sh ./setup.sh
./mailtiday --install-resource-bundle /path/to/resources.bundle
./mailtiday
```

On Windows use `.\setup.cmd`, then install the bundle with
`.\mailtiday.exe --install-resource-bundle <bundle-path>`, then run `.\mailtiday.exe`.
Archives are named `mailtiday-<os>-<architecture>.zip` on all platforms.
On Ubuntu/macOS the setup script restores execute permission on the binary
because ZIP extraction tools may not preserve it. These scripts install the
user environment beside a portable extracted app; they do not copy the app
to a system directory, register a service, modify PATH, or require administrator
access. Platform signing/notarization is still a separate release gate.

Setup first runs the credential-free smoke test, then `--install`. Installation
creates missing user configuration from the sanitized public template, creates
data/cache/log directories, downloads a
missing GGUF from `LLM_MODEL_URL` and verifies real inference before running
vault setup. It never copies the developer's private `.env`.
The configuration path is chosen before loading configuration: by default
`<initial data directory>/.env`, or `GMAIL_AGENT_CONFIG_FILE`. If that file
sets a different `AGENT_DATA_DIR`, the file remains at its original path so
subsequent launches can still discover it. For a fully relocated layout, set
`GMAIL_AGENT_DATA_DIR` or `GMAIL_AGENT_CONFIG_FILE` before running setup.

The public template uses a revision-pinned Qwen2.5 7B Q4_K_M download and its
publisher-reported SHA-256. The model is about 4.7 GB on disk; budget additional
RAM for the configured 16384-token context. Compiled releases require this exact
model and the local backend. They check a release-embedded SHA-256 at setup and
before loading the model; user configuration cannot override that digest. The
model may be stored at another path, but must have the same contents. Changing
the model requires a new release with a reviewed digest. Source runs may still
use a custom model and `LLM_MODEL_SHA256`. A user controlling the client can
patch local checks; this is not tamper-proof DRM. Hashing the model on each
load also adds startup time.
Downloads use HTTPS and a temporary file in the destination folder; failed
downloads are cleaned up and are never installed as completed model files.
Existing models are validated, not overwritten. A bad existing model must be
explicitly moved/removed by the user before retrying download.

`--verify-model` validates the configured file and runs native inference without
downloading, unlocking the vault or contacting Gmail. Both model modes fail
with a nonzero exit status rather than accepting the application's fallback
response as proof of working inference. `--setup` remains a vault-only command.
The smoke test imports native/runtime
dependencies and checks the verification key. It does not validate the separately
delivered bundle, load a model, unlock the
vault, contact Gmail, decrypt prompt resources, or prove inference works.
The compiled launcher also supports the MCP transport through a child instance
of itself, so no external Python interpreter is needed.

Customers must configure Gmail app-password credentials and, optionally,
Telegram credentials through `--setup`. Install the appropriate signed bundle
after placing the license in the data directory. Never include a developer vault
or private signing key in customer artifacts.

OCR functionality additionally requires Tesseract/Poppler system executables;
these are not included by this build. Audio summaries use gTTS and are not an
offline-only feature.

## Licensing Findings

Estimated expense-record generation previously lacked enforcement. It now checks the signed
license before item processing and immediately before writing a generated JSON
record (the internal `receipts` entitlement). Generated records are estimates,
not merchant-issued receipts, tax documents, or verified accounting entries;
review extracted details and totals against original records. A trial denial
leaves the email unread at that boundary. Existing
receipt attachment downloads are a separate feature and remain available.

The account cap now comes from the signed license, not the editable
`LICENSE_TIER` environment variable. Current behavior is one trial account and
unlimited accounts for Pro, matching the existing signed-license evaluator.
Pro licenses do not expire; `updates_until` is update eligibility, not subscription
expiry. A signed, device-bound trial has a 30-day validity period and a limit of
50 processing attempts per local calendar day. Without a usable license, email
processing is disabled. See [licensing](LICENSING.md) for issuance and recovery.
Monthly/yearly Telegram report commands enforce the `reports` entitlement and
require a configured authorized user in a private chat.

## Public Release Gates

- Run native builds and clean-machine tests without Python installed; if CI is
  added, run and verify the corresponding native jobs too.
- Test actual GGUF inference, vault provisioning, Gmail processing, and MCP startup.
- Sign Windows binaries and sign/notarize macOS distributions before public delivery.
- Add dependency license notices and verify redistribution terms for native libraries.
- Freeze reviewed dependency versions per platform after successful native builds.
- Verify model redistribution terms if providing a model download; do not bundle one here.
- Test an upgrade with existing customer prompts and document resource migrations.
- Test trial activation, keyring access and recovery on every supported platform.

The existing build script does not provide signed installers or notarization.


# Step 1: Initialize the signing key (do this once)
python scripts/license_tool.py init

# Step 2: Now you can build the release
python scripts/build_release.py --dry-run
python scripts/build_release.py
python scripts/build_release.py --output-dir ./custom-build --artifact-dir ./custom-dist

install: 

winget install --id Microsoft.VisualStudio.2022.BuildTools --exact --override "--wait --passive --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"

cmd.exe /c 'call "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat" && powershell.exe -NoExit'
#2026-1207
#Update the public key

On each trusted issuer machine, from the application repository root, derive the public key from that issuer’s existing private key:
$ python -c "from pathlib import Path; from scripts.license_tool import load_private_key; from cryptography.hazmat.primitives import serialization; k=load_private_key(Path('/path/to/signing-key-directory')); print(k.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex())"
Replace the path with the directory containing private_key.pem. The command prompts for its passphrase if needed. Confirm the Pro issuer's result equals `PUBLIC_KEY_HEX` and the Free issuer's result equals `FREE_PUBLIC_KEY_HEX` in this application; the two keys must differ. Configure the free issuer with LICENSE_KEY_DIR and the Pro issuer with LICENSE_SIGNING_KEY_DIR.

Before release

1. On each target machine, run the packaged app with --device-id. Issue a real free license for that ID through the free issuer and a Pro license through the Pro issuer.
2.From the application repository root, verify both against their edition-specific source keys:
$ python scripts/license_tool.py verify /path/to/free.lic --device-id DEVICE_ID
$ python scripts/license_tool.py verify /path/to/pro.lic

Add --device-id DEVICE_ID for a device-bound Pro license.

3.Build separately on Ubuntu, Windows, and macOS, using the same source revision. On a clean machine for each OS and architecture, run the packaged app’s --smoke-test, then --install-license with each actual issuer-produced license. Test rejection of a modified license and a free license for another device. The smoke test checks both key formats and that they differ, not that they match the issuers.
4. Install the Free bundle for a trial and a matching personalized Pro bundle for each Pro license, then exercise the application. Follow the platform checklist in RELEASES.md, including signing and macOS notarization.

#update public key after generated in free-issuer
On Windows, set `FREE_PUBLIC_KEY_HEX` in `utils/license_pubkey.py` to the verified 64-character public key derived from the Linux free issuer's existing private key. From the application repository root, check the result with:
py -3.12 -c "from utils.license import _free_public_key_hex; print(_free_public_key_hex())"
The output must match the Linux public key. Then rebuild the Windows release. Do not copy the private key to the customer build or run init again.
