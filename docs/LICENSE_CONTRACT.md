# MailTiday License Contract: v1

This document describes the Pro wire format and signed resource format.
Independent issuer deployments must be coordinated separately.

## Encoding and verification

The token is `base64url(payload_bytes).base64url(signature_bytes)` without
base64 padding. The signature is Ed25519 over the exact UTF-8 JSON payload bytes,
not over the base64 text or a reserialized payload.

The payload is an object containing `v: 1`, `lic` (license identifier) and `email`.
Issuers currently serialize JSON with sorted keys and compact separators.
The customer application verifies Pro licenses with `PUBLIC_KEY_HEX` or
`LEGACY_PRO_PUBLIC_KEY_HEXES` in `utils/license_pubkey.py`. The active Pro
key remains the trust anchor for resource bundle signatures. Bundles contain plaintext resources and are reusable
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
  coverage (`major_versions`, with legacy `major` accepted). They must not
  contain `device_id`. Coverage limits eligible builds, not the lifetime of an
  already eligible build.
- The 30-day Trial is initialized locally and has full Pro functionality,
  without daily or account caps. After expiry, processing stops. Eligible Pro
  overrides trial-state or keyring failures.

The executable implementation is `utils/license.py`; the source repository's
licensing tests exercise signature validation, devices, dates and entitlements.
The split does not change those rules or guarantee that all optional claim
combinations are supported.

## Coordinated changes

Each issuer should test generated tokens against this contract using temporary
test keys, never production signing material. Run the application verification
tests before distributing a new issuer or application release. Independent
issuers have not been changed by this repository.

Changing the algorithm, claim meaning, accepted key or required fields requires
an explicit compatibility/release plan across affected repositories. The
product has not been sold; no customer-license migration is currently required.
