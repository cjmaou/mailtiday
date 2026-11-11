# MailTiday Native Releases

## Scope

MailTiday's release launcher is `release_main.py`. Nuitka standalone mode packages the
Python runtime, compiled application modules, dependencies, and native llama.cpp
libraries. Encrypted prompt resources are a separate `resources.bundle` beside the
executable, so resource-only updates do not require recompiling the app. A customer
does not need Python or Ollama. Keep the entire extracted distribution together,
not just the executable. Only the public root README is included as documentation.
`tests/`, `testcase/`, `scripts/`, `secret/`, `doc/` and `docs/` are excluded and
rejected by the distribution audit, including empty directories. Build/development
and architecture documentation remains in the source repository.

Nuitka increases reverse-engineering effort; it is not DRM or a guarantee of
confidentiality. Locally decrypted prompts and locally enforced licensing remain
recoverable or patchable by a determined user.
Release builds enable link-time optimization and omit Python docstrings. These
reduce unused metadata and may improve optimization, but are not encryption or
strong obfuscation.

## Build

Use Python 3.12 and a native C/C++ toolchain on each target OS and architecture.
Linux also needs patchelf (installed by the release requirements). On Windows,
install Visual Studio Build Tools with the C++ workload; on macOS, install Xcode
Command Line Tools. The build tool does not cross-compile.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-release.txt
.venv/bin/python -m pytest tests/test_release.py -q
.venv/bin/python scripts/build_release.py --dry-run
.venv/bin/python scripts/build_release.py
```

On Windows use `.venv\Scripts\python.exe` instead of `.venv/bin/python`.
Local llama.cpp builds may optimize for the build machine. For portable CPU
artifacts, use the `CMAKE_ARGS` from the workflow before installing dependencies,
force a source build of llama-cpp-python, and avoid reusing a previously cached
native wheel. GPU/Metal builds should be distinct, separately tested artifacts.

Run the manually triggered **MailTiday Native Release** GitHub Actions workflow for
Linux x64, Windows x64, macOS Intel, and macOS Apple Silicon builds. Each job tests,
compiles, audits the output, runs the executable's credential-free smoke test,
and uploads an unsigned archive plus its SHA-256 checksum. Linux builds target
Ubuntu 22.04 or compatible newer glibc systems, not every Linux distribution.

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
  resources.bundle
  <native runtime libraries and dependency data>
```

There are three named application/data files at the root, plus platform-dependent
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
  llm/qwen2.5-1.5b-instruct-q4_k_m.gguf
  config/                    staged encrypted prompt resources
  data/
  cache/
  logs/
```

Set `GMAIL_AGENT_DATA_DIR` to relocate this directory. `GMAIL_LICENSE_FILE`
overrides the signed-license location and `GMAIL_AGENT_CONFIG_FILE` overrides the
user configuration path. The old `GMAIL_LICENSE=.../license.json` setting is not
the signed Ed25519 licensing mechanism. Release binaries never fall back to a
developer license in the installation directory.

After extraction:

```sh
./mailtiday --smoke-test
./mailtiday --setup
./mailtiday
```

Use `mailtiday.exe` on Windows. Archives are named
`mailtiday-<os>-<architecture>`. The smoke test imports native/runtime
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
Licenses do not expire; `updates_until` is update eligibility, not subscription
expiry. There is no daily processing quota. Monthly/yearly report commands still
need explicit enforcement of the declared `reports` entitlement; the startup
message alone does not enforce it. These are not added as part of this build.

## Suggested Free Policy

These are recommendations, not new enforced limits:

| Policy | Free | Pro |
| --- | --- | --- |
| Validity | Permanent basic edition | Existing perpetual license + update window |
| Gmail accounts | 1 | Consider 3 for personal use; separate business tier |
| Unique emails/day | 25; 5 is too small for a useful evaluation | No artificial daily limit |
| Generated expense estimates | Disabled | Enabled |
| Existing receipt downloads | Available within processing quota | Available |
| Monthly/yearly reports and bulk export | Disabled | Enabled |
| Privacy and safety controls | Always enabled | Always enabled |

An optional 14-day Pro trial can demonstrate expense estimates and reports. It needs a
new signed entitlement with `expires_at`; do not reinterpret existing perpetual
licenses. Prefer authenticated time for activation/renewal, with documented
offline grace. Offline counters and clock checks are deterrents, not tamper-proof.

A quota implementation must persist across restarts, count unique
account/message identities rather than retries or processing cycles, synchronize
startup/manual/IDLE work atomically, and define UTC reset behavior. Once exhausted,
stop fetching/processing and never mark excess mail read. Keep enough quota for
users to evaluate accuracy; avoid limits that compromise safety or privacy.

## Public Release Gates

- Run native CI jobs and clean-machine tests without Python installed.
- Test actual GGUF inference, vault provisioning, Gmail processing, and MCP startup.
- Fix report entitlement enforcement before advertising it as a paid restriction.
- Sign Windows binaries and sign/notarize macOS distributions before public delivery.
- Add dependency license notices and verify redistribution terms for native libraries.
- Freeze reviewed dependency versions per platform after successful native builds.
- Verify model redistribution terms if providing a model download; do not bundle one here.
- Test an upgrade with existing customer prompts and document resource migrations.

No signed installers or notarization are provided by this workflow.