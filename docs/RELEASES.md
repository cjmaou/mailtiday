# MailTiday Native Releases

## Scope

MailTiday's release launcher is `release_main.py`. Nuitka standalone mode packages the
Python runtime, compiled application modules, dependencies, and native llama.cpp
libraries. Encrypted prompt resources are a separate `resources.bundle` beside the
executable, so resource-only updates do not require recompiling the app. A customer
does not need Python or Ollama. Keep the entire extracted distribution together,
not just the executable. The public root README, sanitized configuration template
and platform setup launcher are included; private `config.env` is never packaged.
`tests/`, `testcase/`, `scripts/`, `secret/`, `doc/` and `docs/` are excluded and
rejected by the distribution audit, including empty directories. Build/development
and architecture documentation remains in the source repository.

Nuitka increases reverse-engineering effort; it is not DRM or a guarantee of
confidentiality. Locally decrypted prompts and locally enforced licensing remain
recoverable or patchable by a determined user.
Release builds enable link-time optimization and omit Python docstrings. These
reduce unused metadata and may improve optimization, but are not encryption or
strong obfuscation.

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
3. Confirm that all 11 encrypted inputs in `config/` exist and are encrypted
   with the intended customer resource key. Test secure key provisioning; an
   automatically generated customer key cannot decrypt an existing bundle.
4. Arrange secure access to the existing release signing key on each trusted
   build machine. The builder signs the resource bundle and uses
   `~/.gmail_agent_license/` by default; `--key-dir` selects another directory.
   The signing key must match the application's verification key. Never put
   private keys, vaults, credentials or plaintext prompts in an artifact.
5. Install Python 3.12 and the native C/C++ toolchain for the target. Use a fresh
   virtual environment and a fresh `--output-dir` for every build. Before public
   delivery, review and freeze the dependency versions actually tested.

### 1. Ubuntu/Linux

Build on Ubuntu 22.04 or an appropriately chosen oldest supported Linux
environment, on the target architecture. Install a native C/C++ toolchain;
`requirements-release.txt` includes Linux `patchelf`.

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

The builder creates the signed resource bundle, audits filenames, runs a
credential-free smoke test and creates the archive and checksum. A successful
build is not a complete customer test. On each target, check the following:

- [ ] Verify the archive checksum and extract the entire distribution.
- [ ] Run `./mailtiday --smoke-test` or `.\mailtiday.exe --smoke-test`.
- [ ] Run the packaged setup launcher and confirm missing-model download,
  checksum validation and real inference; run `--verify-model` again on restart.
- [ ] Test interrupted download, invalid model, insufficient RAM/disk, paths
  containing spaces, and an upgrade preserving user config and existing models.
- [ ] Provision the matching resource key and test setup, vault access, license
  and trial activation, and recovery.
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
  config_env_template.txt
  setup.sh                  setup.cmd on Windows
  resources.bundle
  <native runtime libraries and dependency data>
```

There are five named application/data files at the root, plus platform-dependent
Nuitka/runtime/dependency files. Application Python modules (including the retained
MCP transport) are compiled, not shipped as `.py` files. `resources.bundle`
contains 11 encrypted resources (7 bank profiles plus categories, fallback, lookup
and prompt template) and one signed manifest: 12 internal ZIP entries, counted as
one file in the distribution. Archives also have a separate SHA-256 sidecar.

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

Native releases keep prompt resources in a separate `resources.bundle` beside the
executable, rather than compiling them into the application. The bundle contains
the existing Fernet-encrypted `.enc` resources plus a versioned Ed25519-signed
manifest. Filenames, version, signature, and checksums are visible, but
prompt/category contents remain encrypted. The app verifies the signature against
its embedded release public key before installing any resource.
The app stages bundled resources only when a user's config is missing them. It
never silently overwrites existing customer resources.

For a category or prompt-only patch, first regenerate the affected encrypted files
using the customer's matching resource key. Then build a partial bundle:

```sh
.venv/bin/python scripts/build_resource_bundle.py \
  --version 2026.11.09.1 \
  --include categories.enc \
  --include fallback.enc \
  --include prompt_template.enc \
  --output dist/mailtiday-resources-2026.11.09.1.bundle
```

The builder loads the Ed25519 private key from `~/.gmail_agent_license/` by
default and prompts for its passphrase if protected. Keep that private key off
customer machines and out of all archives. The same key currently signs licenses
and resource manifests, so it must be handled as a release-critical secret.

Ship that bundle separately. The customer applies it with the updated app:

```sh
./mailtiday --install-resource-bundle mailtiday-resources-2026.11.09.1.bundle
```

Use `mailtiday.exe` on Windows. The installer validates the format, allowlisted
filenames, Ed25519 signature, Fernet-token structure, and checksums before
replacing resources, and restores originals if a write fails. This CLI requires
an app release that supports `--install-resource-bundle`.
The customer must still have the matching Fernet key; this bundle format does not
solve customer-specific key provisioning. Do not build a patch until the encrypted
resources have been regenerated successfully from their plaintext sources.

```text
~/.gmail_agent/
  license.lic
  config.env                 optional user overrides
  llm/Qwen2.5-7B-Instruct-Q4_K_M.gguf
  config/                    staged encrypted prompt resources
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
./mailtiday
```

On Windows use `.\setup.cmd`, then `.\mailtiday.exe`.
Archives are named `mailtiday-<os>-<architecture>.zip` on all platforms.
On Ubuntu/macOS the setup script restores execute permission on the binary
because ZIP extraction tools may not preserve it. These scripts install the
user environment beside a portable extracted app; they do not copy the app
to a system directory, register a service, modify PATH, or require administrator
access. Platform signing/notarization is still a separate release gate.

Setup first runs the credential-free smoke test, then `--install`. Installation
creates missing user configuration from the sanitized public template, stages
missing encrypted resources, creates data/cache/log directories, downloads a
missing GGUF from `LLM_MODEL_URL` and verifies real inference before running
vault setup. It never copies the developer's private `config.env`.
The configuration path is chosen before loading configuration: by default
`<initial data directory>/config.env`, or `GMAIL_AGENT_CONFIG_FILE`. If that file
sets a different `AGENT_DATA_DIR`, the file remains at its original path so
subsequent launches can still discover it. For a fully relocated layout, set
`GMAIL_AGENT_DATA_DIR` or `GMAIL_AGENT_CONFIG_FILE` before running setup.

The public template uses a revision-pinned Qwen2.5 7B Q4_K_M download and its
publisher-reported SHA-256. The model is about 4.7 GB on disk; budget additional
RAM for the configured 16384-token context. Change `LLAMA_MODEL_PATH`,
`LLM_MODEL_URL`, and `LLM_MODEL_SHA256` together for another model. SHA-256 is
optional for custom models, but without a trusted checksum the GGUF header,
load and inference checks do not prove publisher authenticity.
Downloads use HTTPS and a temporary file in the destination folder; failed
downloads are cleaned up and are never installed as completed model files.
Existing models are validated, not overwritten. A bad existing model must be
explicitly moved/removed by the user before retrying download.

`--verify-model` validates the configured file and runs native inference without
downloading, unlocking the vault or contacting Gmail. Both model modes fail
with a nonzero exit status rather than accepting the application's fallback
response as proof of working inference. `--setup` remains a vault-only command.
The smoke test imports native/runtime
dependencies, checks the verification key, and validates the packaged resource
bundle's signature and ciphertext structure. It does not load a model, unlock the
vault, contact Gmail, decrypt prompt resources, or prove inference works.
The compiled launcher also supports the MCP transport through a child instance
of itself, so no external Python interpreter is needed.

Customers must configure Gmail app-password credentials and, optionally,
Telegram credentials through `--setup`. **Prompt-key provisioning is still a
release prerequisite:** packaged `.enc` resources require their matching Fernet
key in the customer vault. Setup's auto-generated key cannot decrypt existing
resources. Provision the matching key through an approved secure channel or
implement authenticated customer-specific resource/key delivery before selling
a "license and model only" experience. Never include a developer vault or
private signing key. First-run prompt staging does not overwrite customer files;
prompt updates need an explicit migration policy.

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
Monthly/yearly report commands still
need explicit enforcement of the declared `reports` entitlement; the startup
message alone does not enforce it. These are not added as part of this build.

## Public Release Gates

- Run native builds and clean-machine tests without Python installed; if CI is
  added, run and verify the corresponding native jobs too.
- Test actual GGUF inference, vault provisioning, Gmail processing, and MCP startup.
- Fix report entitlement enforcement before advertising it as a paid restriction.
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

