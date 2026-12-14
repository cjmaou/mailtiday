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
`LEGACY_PRO_PUBLIC_KEY_HEXES`, and trial licenses with `FREE_PUBLIC_KEY_HEX`,
in `utils/license_pubkey.py`. A signature from the wrong edition's key is
rejected. The active Pro key remains the trust anchor for resource bundle
signatures. Nonconfidential Free bundles are reusable; Pro bundles are encrypted
for one license. Private keys remain seller-side.
Never generate replacement production keys just to split repositories.

## Entitlements

- Pro tokens use `edition: "pro"`, an ISO `updates_until` date and major-version
  coverage (`major_versions`, with legacy `major` accepted). Optional `device_id`
  binds a license to a device. Coverage limits eligible builds, not the lifetime
  of an already eligible build.
- Trials use `edition: "trial"`, `device_id`, ISO `trial_start` and `trial_until`
  dates, and a positive `daily_limit` not exceeding the application's ceiling.
  Optional `initial_used` must be between zero and that limit.
- Current application policy caps trials at one mailbox and 50 emails per local
  day; the signed token can impose a smaller daily limit. Paid features and
  account limits are evaluated by the existing verifier.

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
