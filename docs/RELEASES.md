# MailTiday Native Releases

## Scope

MailTiday's release launcher is `release_main.py`. Nuitka standalone mode packages the
Python runtime, compiled application modules, dependencies, and native llama.cpp
libraries. A complete signed plaintext resource bundle is a required build input
and is included in the distribution; later signed updates do not require
recompiling the app. A customer
does not need Python or Ollama. Keep the entire extracted distribution together,
not just the executable. The public root README, sanitized configuration template
and platform setup launcher are included; private `.env` is never packaged.
`tests/`, `testcase/`, `scripts/`, `secret/`, `doc/` and `docs/` are excluded and
rejected by the distribution audit, including empty directories. Build/development
and architecture documentation remains in the source repository.

Nuitka increases reverse-engineering effort; it is not DRM or a guarantee of
confidentiality. Plaintext prompts and locally enforced licensing remain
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
   tests, then run `scripts/build_prompts.py --config secret/categories.yaml`.
   Category-only changes may select `--only categories --only classification`.
   The generated category prompt is `classification_prompt.txt`; rebuild and
   re-sign older bundles that used the previous prompt filename.
3. Confirm all 11 plaintext resources in `config/` exist. No prompt key, vault,
   license token or decryption step is required to build them.
4. Arrange secure access to the existing release signing key on each trusted
   issuance machine. The separate bundle builder uses `~/.mailtiday/`
   by default; its `--key-dir` selects another directory.
   The signing key must match the application's verification key. Never put
   private keys, vaults or credentials in an artifact. Sign a format-3 bundle on
   the trusted issuance machine and pass only that bundle to the release builder.
   The build validates the copied input against the application's public key.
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
.venv/bin/python scripts/build_release.py --output-dir build/nuitka-linux --resource-bundle /secure/path/free-resources.bundle --free-license /secure/path/free.lic --oauth-client /secure/path/google-oauth-client.json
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
.\.venv\Scripts\python.exe scripts/build_release.py --output-dir build/nuitka-windows --resource-bundle C:/secure/free-resources.bundle --free-license C:/secure/free.lic --oauth-client C:/secure/google-oauth-client.json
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
.venv/bin/python scripts/build_release.py --output-dir build/nuitka-macos --resource-bundle /secure/path/free-resources.bundle --free-license /secure/path/free.lic --oauth-client /secure/path/google-oauth-client.json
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
- [ ] Install the reusable Free and Pro bundles and test setup, vault access, license and trial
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
customer licenses, private-key file extensions, encrypted resources, stray authoring
prompts, and models. Intended plaintext resources are allowed only under `config/`
with a valid complete signed manifest; the packaged `resources.bundle` is also
authenticated by the audit.
This is a filename safeguard, not a content scanner or proof of secrecy.

### Distribution structure and file counts

```text
mailtiday-<os>-<architecture>/
  mailtiday                  mailtiday.exe on Windows
  README.md
  .env.example
  setup.sh                  setup.cmd on Windows
  resources.bundle          signed plaintext prompts plus manifest
  <native runtime libraries and dependency data>
```

There are five named application/data files at the root, plus platform-dependent
Nuitka/runtime/dependency files. Application Python modules (including the retained
MCP transport) are compiled, not shipped as `.py` files. Each separately delivered
bundle contains 11 plaintext resources (7 bank profiles plus categories,
classification prompt, lookup and prompt template) and one signed manifest. Archives also have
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

For Pro, build one signed bundle per reviewed resource version, reusable across
licenses. First rebuild the plaintext `config/` resources, then sign on a trusted
issuance machine:

```sh
.venv/bin/python scripts/build_resource_bundle.py \
  --edition pro --version 2026.11.09.1 \
  --source-dir config \
  --output /secure/path/pro-resources.bundle
```

No prompt encryption key or customer license is an input. Resource signing is
separate from license verification; readable Pro prompts are not a DRM boundary.

The builder loads the Ed25519 private key from `~/.mailtiday/` by
default and prompts for its passphrase if protected. Keep that private key off
customer machines and out of all archives. The same key currently signs licenses
and resource manifests, so it must be handled as a release-critical secret.

The release builder requires `--resource-bundle FILE`, `--free-license FILE`,
and `--oauth-client FILE`. It validates resource/license signatures and claims,
checks the Google Desktop client's fields/endpoints, and includes validated copies
in the distribution. Supply the publisher-owned Google Desktop JSON, not user
tokens, a service-account key or a Web client. Missing client configuration or
unexpected token/private fields stop the build before compilation.
Native smoke checks also load the bundled public-client configuration; this is
not proof that Google accepts the client or has verified its requested scopes.
Google verification is deferred until market validation. Keep the unverified-app
warning and the app-side notice: qualifying personal/testing OAuth remains
subject to Google's access limits and limited testing-token lifetime. A warning
does not authorize unrestricted public OAuth distribution. App-password IMAP
requires no OAuth review; verification/scope justification and any applicable
assessment are future prerequisites for unrestricted public browser sign-in.
A real browser/refresh/revocation test still requires a registered client and
eligible Google account; local tests do not establish it.
See [Gmail sign-in](../README.md#gmail-sign-in-and-reconnection).

Profile removal is a separate `--full-wipe PROFILE` operation, never an install
or upgrade side effect. See [full-wipe safeguards](../README.md#full-wipe-uninstall).

Real compiled debug-policy verification (Linux, standalone probe only):

```sh
MAILTIDAY_NATIVE_ACCEPTANCE=1 .venv/bin/python -m pytest tests/test_native_runtime.py -v -s
```

This compiles the actual runtime/trace policy modules with Nuitka and executes a
native parent and child under debug-enabling environment overrides. It does not
replace a complete signed distribution build, supported-GGUF inference, live
Gmail checks, or an antivirus scan. The default test run skips this expensive
opt-in test with an explicit reason.
Obtain the reusable static Free token once from the independent Free issuer.
Never invoke license issuance on each build or supply production private keys
to the native build machine. Compiled smoke/startup checks authenticate `free.lic`.
First startup or setup stages it without overwriting an existing deployment.
Free bundle generation now compiles the full canonical prompt resources for the
local Pro trial. Free restrictions are enforced by live runtime entitlements,
not placeholder bank templates or a reduced seven-category policy.
For a resource update, the customer runs:

```sh
./mailtiday --install-resource-bundle /path/to/resources.bundle
```

Use `mailtiday.exe` on Windows. Installation verifies the Ed25519 signature and
SHA-256 of every resource before writing anything. It backs up replaced resources
and their manifest under `resource-backups/` and restores them if replacement
fails. Compiled startup rechecks the installed signed manifest and all 11 hashes.
Partial bundles are not accepted. Prompt editing helpers cannot modify signed
deployments. Feature entitlements still require a separately verified license.

Renewal does not change resource bytes or require reinstalling a bundle.
Encrypted formats 1 and 2 are intentionally unsupported before the first
production release. Existing user files and old vault entries are not deleted.
The independent issuers must adopt [format 3](LICENSE_CONTRACT.md#resource-bundle-format-3)
before deployment; their server code was not changed here.

```text
~/.gmail_agent/
  pro.lic                    optional paid license; legacy license.lic still accepted
  .trial_state               readable HMAC-authenticated local trial state
  .free_usage                protected quota activation marker (not a secret)
  .env                 optional user overrides
  llm/Qwen2.5-7B-Instruct-Q4_K_M.gguf
  config/                    plaintext resources and signed manifest.json
  resource-backups/          plaintext resources and manifests replaced by updates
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
python scripts/build_release.py --resource-bundle /secure/path/resources.bundle --free-license /secure/path/free.lic --oauth-client /secure/path/google-oauth-client.json
python scripts/build_release.py --output-dir ./custom-build --artifact-dir ./custom-dist --resource-bundle /secure/path/resources.bundle --free-license /secure/path/free.lic --oauth-client /secure/path/google-oauth-client.json

install: 

winget install --id Microsoft.VisualStudio.2022.BuildTools --exact --override "--wait --passive --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"

cmd.exe /c 'call "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat" && powershell.exe -NoExit'
#2026-1207
#Update the public key

On each trusted issuer machine, from the application repository root, derive the public key from that issuer’s existing private key:
$ python -c "from pathlib import Path; from scripts.license_tool import load_private_key; from cryptography.hazmat.primitives import serialization; k=load_private_key(Path('/path/to/signing-key-directory')); print(k.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex())"
Replace the path with the directory containing private_key.pem. The command prompts for its passphrase if needed. Confirm the Pro issuer's result equals `PUBLIC_KEY_HEX` and the Free issuer's result equals `FREE_PUBLIC_KEY_HEX` in this application; the two keys must differ. Configure the free issuer with LICENSE_KEY_DIR and the Pro issuer with LICENSE_SIGNING_KEY_DIR.

Before release

1. Obtain one reusable static `edition: "free"` token from the Free issuer, with
   no device ID or customer trial dates, following `LICENSE_CONTRACT.md`.
   Obtain a Pro test license separately. Do not issue Free again on every build.
2. From the application repository root, verify both against their edition-specific source keys:
$ python scripts/license_tool.py verify /path/to/free.lic
$ python scripts/license_tool.py verify /path/to/pro.lic

Add --device-id DEVICE_ID for a device-bound Pro license.

3. Build separately on Ubuntu, Windows, and macOS, using the same source revision
   and explicit signed resource/Free inputs. On a clean profile for each target,
   run `--smoke-test`, then launch with bundled Free and verify the full local
   trial. Install Pro with `--install-license`. Test tampered signatures, wrong
   edition keys, and an incompatible major version. Device rejection applies to
   optional device-bound Pro and legacy signed trials, not reusable static Free.
   The compiled smoke test authenticates the bundled Free token as well as key formats.
4. Both Free and Pro use full signed canonical resources, not personalized
   bundles. Verify Day-31 caps, Pro feature gates and preserved local learning.
   Follow the platform checklist, including signing and macOS notarization.

#update public key after generated in free-issuer
On Windows, set `FREE_PUBLIC_KEY_HEX` in `utils/license_pubkey.py` to the verified 64-character public key derived from the Linux free issuer's existing private key. From the application repository root, check the result with:
py -3.12 -c "from utils.license import _free_public_key_hex; print(_free_public_key_hex())"
The output must match the Linux public key. Then rebuild the Windows release. Do not copy the private key to the customer build or run init again.
