# MailTiday Licensing Overview

This document describes MailTiday's technical licensing behavior. It is not a
software copyright license, an EULA, or a grant of rights to redistribute the
source code. Seller-approved commercial terms must be provided separately before
public sale.

## Trial and Pro

Without a valid signed license, MailTiday runs in trial mode with one Gmail
account. Generating estimated expense records requires the `receipts` entitlement.
Downloading existing receipt attachments is a separate, currently available feature.

MailTiday Pro currently permits unlimited Gmail accounts and enables the
`receipts` and `reports` entitlements. Monthly/yearly report commands still need
explicit `reports` enforcement; do not advertise that restriction as implemented.
There is no enforced daily email quota or time-limited trial.

## Perpetual Use and Updates

A Pro license permits perpetual use of eligible builds. Its `updates_until`
field limits the build dates it unlocks, not how long an eligible build can run.
For example, a license covering updates through 2027-11-08 remains valid for an
eligible older build after that date. A later build falls back to trial mode
unless the license is renewed. An update window is not a subscription expiry.

Existing license tokens remain valid after the MailTiday rename. Their signed
payload format, entitlement identifiers, and verification public key are unchanged.
Do not edit the signed payload or regenerate the seller's key pair for a rebrand.

## Customer Installation

Save the supplied file as `~/.gmail_agent/license.lic`, or place it in
`GMAIL_AGENT_DATA_DIR`. `GMAIL_LICENSE_FILE` can select an explicit file path.
Compiled releases do not read a developer license from the installation directory.
Source runs retain a project-root fallback. Restart the application after replacing
the license file. The legacy `GMAIL_LICENSE=.../license.json` configuration does not
control this signed licensing system.

## Seller Workflow

The seller tool is not included in customer release artifacts. Continue using the
existing private key under `~/.gmail_agent_license/` and the existing verification
public key. Back up the private key securely and never ship or commit it.

For an existing installation, issue a license without rerunning `init`:

```sh
python scripts/license_tool.py issue --email buyer@example.com --months 12
python scripts/license_tool.py verify path/to/license.lic
```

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
materials. See [release prerequisites](RELEASES.md) for signing, prompt-key
provisioning, dependency notices, and remaining production gates.