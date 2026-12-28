# Change Request: Provider-Agnostic Credential Store

Status: shared storage and the Gmail adapter are implemented and tested with
mocked provider responses. Outlook/MSAL support remains deferred from the
initial release.

## Current implementation and limits

- Gmail-only profiles continue to read and write the existing version 1
  `accounts.json`, use the same keyring service and credential keys, and use
  the same locks. Existing OAuth and app-password connections need no
  migration or reconnection.
- The shared store supports version 2 metadata keyed by `(provider, account
  identity)`. Adding a non-Gmail identity atomically upgrades the metadata
  while retaining existing Gmail keys. Older releases cannot read version 2;
  back up the profile before introducing another provider. Provider keyring
  services use the reserved `mailtiday_<provider>_auth` namespace and
  profile-scoped keys.
- Gmail currently uses its normalized email as its legacy account identity.
  An immutable Google account ID and an explicit migration for renamed Gmail
  addresses remain future work; the shared store does not silently merge
  identities.
- Gmail's adapter serializes refresh credentials without access or ID tokens.
  It marks a connection for reconnection only for a confirmed invalid grant
  or token; transient and configuration failures preserve its state.
  A protected-storage failure during refresh is reported, but if the provider
  already invalidated a rotated token before the replacement can be saved,
  reconnection may be required.
- Profile wipe enumerates all provider-scoped credentials while preserving
  shared legacy vault entries. Synthetic adapters exercise provider isolation;
  they do not constitute Outlook support or a test of MSAL's shared cache.
- A future MSAL adapter must define cache ownership and cross-process locking
  for caches containing multiple accounts before enabling Outlook. Live Google
  sign-in and refresh remain unverified in this test environment.

## Goal

Extract the reusable storage and account-state responsibilities from
`AccountAuthStore` so Gmail and future Outlook adapters can use the same
protected credential store.

## Design

- Define a provider adapter with `to_serialized()` and `from_serialized()`
  operations. Gmail serializes Google OAuth credentials; Outlook serializes
  the MSAL token cache. Preserve Gmail's existing app-password fallback.
- Share account metadata validation, locking, atomic metadata writes,
  protected keyring access, candidate-credential publication, cleanup, and
  `ready` / `needs_reconnect` state transitions.
- Keep authorization, token acquisition and refresh, provider-specific error
  classification, scopes, and reconnect instructions in the relevant adapter.
  Serialization alone does not capture those provider differences.
- Distinguish retryable network or service errors from authorization failures:
  only an appropriate provider-confirmed failure marks an account as
  `needs_reconnect`. Preserve credentials on transient failures.
- Identify accounts by provider and stable account identity rather than email
  alone. Define MSAL cache scope and locking so concurrent operations cannot
  overwrite each other's changes, including when a cache contains multiple
  accounts. Persist changed cache data through the protected keyring; do not
  write tokens to plaintext files or logs.
- Publish a replacement credential only after validating the candidate. Keep
  the previous usable credential if validation or publication fails. Surface
  storage errors and report any failure to remove an obsolete credential.
- Preserve existing Gmail `accounts.json`, keyring entries, account state, and
  working sessions through an explicit, versioned compatibility or migration
  strategy. Coordinate metadata, per-account, and keyring locks during that
  change; never reset or silently discard existing credentials.
- Update profile credential enumeration and wipe handling for every supported
  provider without deleting unrelated accounts or shared legacy vault entries.

## Acceptance criteria

- Existing Gmail OAuth and app-password connections continue to work without
  reconnecting after the store change.
- Gmail and Outlook credential serialization round-trips through protected
  storage without exposing tokens in metadata or logs.
- Concurrent refreshes and account changes preserve the latest credentials;
  operations on one account do not damage another provider's account or cache.
- Temporary failures leave the account usable for retry; confirmed
  authorization failures set only the affected account to `needs_reconnect`.
- Corrupt metadata, unavailable keyrings, and failed writes are reported
  without silently replacing data. Failed switches preserve the old credential.
- Profile wipe and credential cleanup cover all configured providers while
  preserving unrelated or shared credentials.

Implement and test the shared store against Gmail first. Implement and test the
MSAL adapter when Outlook is added, including real provider-specific consent,
cache refresh and failure behavior.
