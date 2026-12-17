# MailTiday License Contract: v1

This document describes the existing wire format, not a new token format.
The application and independent `mailtiday-free` / `mailtiday-pro` repositories
must remain compatible without importing each other's source trees.

## Encoding and verification

The token is `base64url(payload_bytes).base64url(signature_bytes)` without
base64 padding. The signature is Ed25519 over the exact UTF-8 JSON payload bytes,
not over the base64 text or a reserialized payload.

The payload is an object containing `v: 1`, `lic` (license identifier) and `email`.
Issuers currently serialize JSON with sorted keys and compact separators.
The customer application verifies Pro licenses with `PUBLIC_KEY_HEX` or
`LEGACY_PRO_PUBLIC_KEY_HEXES`, and static Free/trial licenses with `FREE_PUBLIC_KEY_HEX`,
in `utils/license_pubkey.py`. A signature from the wrong edition's key is
rejected. The active Pro key remains the trust anchor for resource bundle
signatures. Both Free and Pro bundles contain plaintext resources and are reusable
across licenses; no license-derived content key exists. Private keys remain seller-side.
Never generate replacement production keys just to split repositories.

## Resource bundle format 3

The ZIP contains exactly `100.json` through `700.json`, `categories.yaml`,
`classification_prompt.txt`, `lookup.json`, `prompt_template.txt`, and `manifest.json`.
The generated general category prompt was renamed before production release;
old bundles with `fallback.txt` are not accepted. Rebuild and re-sign using the
new inventory rather than editing a signed manifest or renaming installed files.
The manifest has exactly `format_version: 3`, a nonempty `version`, `files`
(resource filenames mapped to lowercase SHA-256 hex), and `signature`.
Sign sorted compact UTF-8 JSON of the manifest without `signature` using the
active Pro Ed25519 key. Encode the signature with the existing unpadded base64url
helper. Resource bytes are UTF-8 plaintext, not Fernet tokens.

The application verifies the signature and every hash before installation,
keeps the manifest alongside the installed files, and rechecks the complete set
at compiled startup. Renewal does not alter resource bytes. Encrypted formats
1 and 2 are unsupported; there is no production-data migration. Independent
Free/Pro issuers must update their bundle delivery to this contract before
shipping; this repository does not change those external deployments.

## Entitlements

- Pro tokens use `edition: "pro"`, an ISO `updates_until` date and major-version
  coverage (`major_versions`, with legacy `major` accepted). Optional `device_id`
  binds a license to a device. Coverage limits eligible builds, not the lifetime
  of an already eligible build.
- Static Free tokens use `edition: "free"` and nonempty string `lic` and `email`
  claims identifying the reusable issuance, not an individual customer.
  `major_versions` selects supported majors (legacy omitted coverage defaults
  to 1). Do not include `device_id`, `trial_start`, `trial_until`, or
  `updates_until`: these would personalize or date-limit a reusable entitlement.
  The Free issuer supplies this signed file once as an explicit build input;
  builds never invoke issuance. Both trusted edition keys must be distinct.
  First local use starts the HMAC-authenticated 30-day Pro-feature trial.
- Trials use `edition: "trial"`, `device_id`, ISO `trial_start` and `trial_until`
  dates, and a positive `daily_limit` not exceeding the application's ceiling.
  Optional `initial_used` must be between zero and that limit.
- Existing signed trials retain their signed start/end dates, daily limits and
  initial usage, with full Pro features and unlimited accounts while valid.
  They do not receive another local 30 days.
- The new local trial has Pro features/accounts and no Free daily cap. Expiry,
  rollback beyond five minutes, or invalid trial state selects capped Free:
  the first configured mailbox, 50 emails/local day, no `receipts` or `reports`.
  Eligible Pro overrides trial-state/keyring failures.

The executable implementation is `utils/license.py`; the source repository's
licensing tests exercise signature validation, devices, dates and entitlements.
The split does not change those rules or guarantee that all optional claim
combinations are supported.

## Coordinated changes

Each issuer should test generated tokens against this contract using temporary
test keys, never production signing material. Run the application verification
tests before distributing a new issuer or application release. Cross-repository
integration can pass tokens and public keys between test processes; do not add
sibling checkout paths to Python imports.

Changing the algorithm, claim meaning, accepted key or required fields requires
an explicit compatibility/release plan across all three repositories. Future
incompatible formats require an intentional version change, not silent drift.
Keep existing customer licenses usable unless an explicitly planned migration
requires otherwise.
