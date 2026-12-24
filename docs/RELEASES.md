
---

# RELEASES.md

# MailTiday Release Guide

## 1. Purpose and release model

This document describes how to prepare, build, test, and publish MailTiday desktop releases.

The release launcher is `release_main.py`. Native releases are built with Nuitka in
onefile mode and include the Python runtime, compiled application modules,
dependencies, and native `llama.cpp` libraries. Customers do not need to install
Python or Ollama.

The release ZIP contains the executable, customer `USER_INSTALL.md`, sanitized
configuration template, and platform setup launcher. Publisher documentation
is not included. The Google
Desktop client configuration and signed resource bundle are embedded in the
executable. A private `.env`,
developer credentials, signing keys, customer licenses, and model files must not
be included.

The build and distribution audit require the installation guide, setup launcher,
and a nonempty executable, and verify its embedded bundle and OAuth configuration.
The audit also rejects
development-only directories such as
`tests/`, `testcase/`, `scripts/`, `secret/`, `doc/`, and `docs/`. Build and
architecture documentation remains in the source repository.

## 2. Security and intellectual-property expectations

Nuitka compilation increases reverse-engineering effort, but it is not DRM and
does not guarantee source-code confidentiality. Plaintext prompts and locally
enforced license checks can be recovered or patched by a determined user.

Release builds enable link-time optimization and omit Python docstrings. Selected
module files and supported imports are renamed in a temporary staged source tree
using `release/obfuscation_map.yaml`. The working checkout and Git history retain
readable filenames. The preparation step rejects missing files, collisions,
unsupported imports, and literal dynamic references it cannot safely rewrite.
Review dynamic imports and package attribute access whenever the mapping changes.

These measures are deterrents, not encryption or tamper-proof protection. Do not
put secrets in the application binary. Keep private signing keys, vaults, and
credentials outside all customer artifacts.

To inspect a staged source copy separately:

```sh
python scripts/build_prepare.py --output-dir /path/to/new/staged-source
```

## 3. Build prerequisites

Use Python 3.12 and install `requirements-release.txt` in a clean environment.
Build natively on each target OS and architecture; this script does not
cross-compile. Before building, set `BUILD_DATE` and `APP_MAJOR_VERSION` in
`utils/license.py`, and `APP_VERSION` in `utils/update_check.py`, to the
release's actual build date, major version, and semantic version. Keep the
major versions consistent and ensure the announced update metadata uses the
same version and release date. These values are not set by the build script;
it rejects an invalid update version or a major-version mismatch.

On the trusted issuer machine, generate and sign a complete Pro resource bundle:

```sh
python scripts/build_prompts.py --config secret/categories.yaml
python scripts/build_resource_bundle.py --edition pro --version 2026.12.20.1 \
  --source-dir config --output /secure/path/resources.bundle
```

The signing key defaults to `~/.mailtiday/private_key.pem` and must match the
public verification key in the application. Do not copy the private key to
build machines or customer packages. Transfer the signed bundle to the build
machine and obtain a publisher-owned Google Desktop OAuth client JSON. It must
not contain user access tokens, refresh tokens, service-account credentials, or
a confidential web client. The Desktop client secret is required and embedded in the
executable and can be extracted by anyone receiving it. Keep the input JSON and
build intermediates out of Git and secure them on the build machine.
Build separately on each target platform:

```sh
python scripts/build_release.py --dry-run
python scripts/build_release.py --output-dir build/nuitka \
  --resource-bundle /secure/path/resources.bundle \
  --oauth-client /secure/path/google-oauth-client.json
python scripts/build_release.py --audit-dir build/nuitka/release_main.dist
```

The builder validates the inputs, stages source separately, audits the
distribution, runs the packaged `--smoke-test`, and creates the ZIP and
SHA-256 sidecar under `dist/`. `--audit-dir` repeats the completeness and
content checks and runs the executable to check its embedded resources and OAuth mode; only
audit binaries you trust. `--dry-run` prints the command without compiling. Use a fresh
output directory. No Free or Trial license is bundled.
On the first launch of a release with a different embedded bundle, recognized
profile resource files are backed up and replaced; unrelated profile files
and the separately downloaded, checksum-locked model remain untouched.

On a clean target machine, extract the ZIP and follow its `USER_INSTALL.md`. Verify
the model, real browser consent and refresh, Trial and Pro license installation,
and update notification delivery in a user session. Unit tests do not establish
real Google or native notification behavior. Sign releases and notarize macOS
packages as appropriate, then publish the checksum through a trusted channel.

## 4. Trial and perpetual Pro

The 30-day Trial starts on first application launch, with all Pro features and
no daily email or account cap. After expiry, mail processing stops; existing
user data and license installation remain available. Trial state uses local
device-associated protected storage. Offline controls cannot guarantee that a
trial will never be restarted if all local state is removed.

Pro licenses are not device-bound. They allow perpetual use of eligible builds;
`updates_until` and the covered major versions determine build eligibility,
not the time for which an eligible build may be used. The purchase includes
12 months of updates and technical support; publish approved support terms
before sale. Install a purchased license with `--install-license`.

## 5. Gmail authentication

Installation starts Google browser OAuth when no existing Gmail credentials are
available. The installer obtains the verified email address after browser
consent and does not ask for mailbox credentials. Refresh credentials are
stored in the protected keyring. Existing credentials remain
available, and a keyring may require its own unlock. A canceled or failed
sign-in is reported but does not prevent setup from completing; the user can
retry `--connect-gmail --gmail-auth oauth`. Validate Google verification and
test-user restrictions before release.

## 6. Update metadata

The publisher must serve `https://www.cyzm.ca/mailagent/updates.json` over HTTPS.
Example:

```json
{"version":"1.0.1","release_date":"2026-12-20","eol_major_versions":[]}
```

List a major version in `eol_major_versions` only when it is end-of-life. The
checker sends no license, device, mailbox, or email data, runs in the background,
and does not download or install updates. It compares release dates and major
versions with a Pro license before indicating whether additional coverage may
be required. The download agreement must disclose the automatic check before
distribution. The website and agreement must be published separately.