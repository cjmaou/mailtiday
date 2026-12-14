# MailTiday Licensing Overview

This document describes MailTiday's technical licensing behavior. It is not a
software copyright license, an EULA, or a grant of rights to redistribute the
source code. Seller-approved commercial terms must be provided separately before
public sale.

## Trial and Pro

Email processing requires a signed Pro or trial license. A seller-issued trial
is bound to one device and permits one Gmail account and up to 50 emails per
local calendar day, for 30 days starting on the license's signed start date.
The end date is exclusive. Existing unsigned trials require a new signed trial.
Generating estimated expense records requires the `receipts` entitlement.
Downloading existing receipt attachments is a separate, currently available feature.

MailTiday Pro currently permits unlimited Gmail accounts and enables the
`receipts` and `reports` entitlements. Monthly/yearly Telegram reports require
the `reports` entitlement, a configured `TELEGRAM_USER_ID`, and a private chat
with that user. The same checks apply to slash and natural-language commands.

## Perpetual Use and Updates

A Pro license permits perpetual use of eligible builds. Its `updates_until`
field limits the build dates it unlocks, not how long an eligible build can run.
For example, a license covering updates through 2027-11-08 remains valid for an
eligible older build after that date. A later build requires a renewed license;
an existing Pro license does not automatically grant a trial. An update window
is not a subscription expiry.

Existing license tokens remain valid after the MailTiday rename. Their signed
payload format, entitlement identifiers, and verification public key are unchanged.
Do not edit the signed payload or regenerate the seller's key pair for a rebrand.

## Major-version policy

Each major release should have an explicit compatibility boundary. For example,
a license issued for MailTiday 1.x should unlock eligible 1.x builds only. Releasing
2.0 should not silently turn an existing 1.x license into a 2.x license.

A 1.x license must continue to work with eligible 1.x builds indefinitely, even
after the license's update window ends. Moving to 2.x requires a new or upgraded
license, with the user's existing license preserved for their 1.x installation.

Existing version-1 license payloads without major-version information default to
major version 1. Eligible builds still respect the update-eligibility date.

## Offline validation and device use

License validation should remain local: the application verifies a signed license
file with its embedded public key and does not require a seller server or
continuous internet connection.

Trial licenses require a device ID; Pro licenses may optionally be bound to one.
The ID is a hash derived from machine information, not a raw machine identifier.
Resources are installed from separate signed bundles. Free uses a reusable
nonconfidential demo bundle; Pro uses a bundle personalized for its license.
Trial recovery requires reinstalling the Free bundle; renewal or reissue of a
Pro license requires a newly personalized bundle. See the
[bundle issuance and installation instructions](RELEASES.md#prompt-resource-updates).
On macOS, the ID is derived from the platform UUID and does not change with the
hostname, processor architecture reported by the runtime, or unrelated registry
properties. On other platforms, machine or hostname changes may require reissue.
Changing the Mac's platform UUID also requires reissue.

Older Mac-bound licenses used the full `ioreg` output to calculate the ID. They
remain valid when that legacy ID still matches, but changing registry output can
make them fail. For a lasting fix, install an updated build and obtain its new
`--device-id` output, then have the seller reissue the license for that ID.

Trial usage is kept in the configured credential keyring, with an activation
marker in the user data directory. Missing or invalid state blocks processing and
requires seller-assisted recovery. The keyring must be accessible and protected;
supported backends are Secret Service, macOS Keychain, Windows Credential Locker,
and keyrings.alt's encrypted file backend. Plaintext and unsupported backends are
rejected. Email slots are reserved before classification,
so a failed processing run may still consume its reserved slots. A detected
clock rollback blocks processing.

This is not tamper-proof: a local user can remove both state and marker, restore
old state, change the clock, or patch the application. An offline client cannot
reliably prevent these actions or verify real time. Deleting the legacy
`trial_usage.json` file does not reset the new counter.

## Upgrade pricing

At a major release, existing customers should receive an upgrade discount code
or an in-product upgrade path. The offer should clearly state:

- The major versions covered by the existing license.
- The major version and update period covered by the upgrade.
- Whether the purchase changes or replaces the existing license.
- Whether both the old and new major versions remain available and usable.

No server or account lookup is required for the upgrade to validate an issued
license. Renewal and upgrade files can be delivered or activated through a
local signed-license workflow.

## Customer Installation

Save the supplied file as `~/.gmail_agent/license.lic`, or place it in
`GMAIL_AGENT_DATA_DIR`. `GMAIL_LICENSE_FILE` can select an explicit file path.
Compiled releases do not read a developer license from the installation directory.
Source runs retain a project-root fallback. Restart the application after replacing
the license file. The legacy `GMAIL_LICENSE=.../license.json` configuration does not
control this signed licensing system.

The packaged `setup.sh` / `setup.cmd` flow runs `--setup-license` after app
installation. If no usable license is found in the configured user license
location, MailTiday opens a prefilled request draft addressed to
`LICENSE_REQUEST_EMAIL` (default: `freelicense@cyzm.ca`). The user must review
and send it. After receiving the signed license, enter its downloaded path when
prompted; MailTiday verifies its signature and device binding before installing
it as `license.lic` in the user's data directory (or at `GMAIL_LICENSE_FILE`).

If the license arrives later, run `./mailtiday --install-license
/path/to/license.lic` (Windows: `.\mailtiday.exe --install-license <path>`).
`./mailtiday --setup-license` can also be rerun; it skips the email request when
a usable license is already installed. `--device-id` remains available for
manual support requests. Unlock the credential keyring when prompted. Trial
usage and its activation marker must be kept together; if either is lost,
contact the seller rather than deleting the other. Recovery uses the original
expiration date and conservatively consumes the recovery day's quota.

## Seller Workflow

The seller tool is not included in customer release artifacts. Continue using the
existing private key under `~/.mailtiday/` and the existing verification
public key. Back up the private key securely and never ship or commit it.

For an existing installation, issue a license without rerunning `init`:

```sh
python scripts/license_tool.py issue --email buyer@example.com --months 12
python scripts/license_tool.py verify path/to/license.lic
```

Issue and verify a trial for a customer-provided device ID:

```sh
python scripts/license_tool.py issue-trial --email buyer@example.com --device-id DEV-0123456789ABCDEF0123
python scripts/license_tool.py verify path/to/license.lic --device-id DEV-0123456789ABCDEF0123
```

The seller-side trial ledger prevents accidental duplicate issuance. For a
reviewed recovery on the same device, repeat `issue-trial` with `--recovery`;
it retains the original start and end dates and uses the first day's quota.
Protect and back up the seller ledger. Device replacement requires seller review;
the local ledger alone does not establish a customer's identity or prevent
repeated trials across devices.

To migrate a trial previously issued under a legacy Mac ID, use `issue-trial`
with the new `--device-id`, `--recovery`, and `--previous-device-id` set to the
old ID from the trial ledger. The original signed trial period is retained; the
first day the recovered license is used has no remaining quota. Conflicting
trial history on the target ID requires manual review. For a Pro license, issue
a replacement bound to the new ID using the original update-eligibility date and
major-version coverage. Never regenerate the signing key for this migration.

`--months` specifies update coverage, not subscription duration. New license files
have a MailTiday Pro introduction and remain compatible with the existing verifier.
Only a completely new deployment without a signing key should run
`python scripts/license_tool.py init`. Advance `BUILD_DATE` for each public build.

## Expense and Privacy Disclosures

Generated expense records are estimates, not merchant-issued receipts or verified
bookkeeping entries. Customers must verify extracted information and totals against
original records. A paid license does not guarantee extraction accuracy.

Local AI inference does not make email access or optional Telegram/audio features
offline. Describe the external services and data flows accurately in commercial
materials. See [release prerequisites](RELEASES.md) for signing, Free and Pro
bundle issuance, dependency notices, and remaining production gates.

## Installation Flow Tests

Run the focused automated tests for license-request setup and downloaded-license
validation from this application's repository root:

```sh
python3 -m pytest -v -rP tests/test_license_install.py
```

`-rP` prints each test's `TEST:` scenario and `RESULT:` outcome, including output
from passed tests. The Pro payment issuer has separate mock-only tests documented
in the separate `mailtiday-pro` repository's README. No sibling checkout is
required to run this application's tests.