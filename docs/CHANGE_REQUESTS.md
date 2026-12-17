# MailTiday Change Requests: Plaintext Prompts and Local Free Trial

Status: implementation in progress. Centralized learning, plaintext resources,
static Free/Pro licensing, the local full-Pro trial, prompt-disclosure checks,
source-only AI/MCP tracing, and browser-first Gmail OAuth are implemented.
Confirmed full-wipe UX is implemented. Google verification is intentionally
deferred until market validation, with unverified-app warnings and access
restrictions retained. Live sign-in, actual-model adversarial checks and complete
native-distribution acceptance remain unverified, not silently counted as passes.

This plan incorporates the user's feedback and replaces the earlier unclear
steps. Follow the numbered order, from policy and storage changes to runtime
enforcement and destructive uninstall behavior. Each step includes actions,
dependencies, and acceptance checks. The user authorized implementation on
2026-12-16 and explicitly excluded legacy learning-data migration because there
has not been a production release. No authorization to delete real user data
is implied.

### Implementation Progress

- Renamed the generated general-category resource to
  `config/classification_prompt.txt`, with compiler target `classification`.
  Updated loaders, prompt APIs/metadata, source inspection/checking tools,
  signed-resource inventory, packaging tests, configuration example and docs.
  Logs now say "Using classification prompt" and count the 35 categories
  rather than the eight top-level YAML sections. The moved prompt is
  byte-identical to the previous resource and to a fresh CLI compilation;
  category and extraction behavior are unchanged. **345 tests passed**,
  one known unrelated baseline was deselected, and four temporary-profile
  configuration warnings remain. Editor diagnostics and patch checks passed.
  Existing signed bundles need rebuilding/re-signing for the new inventory.
  The running agent was not restarted or its cached prompt modified.
- Source-scan follow-up (2026-12-16): the startup log confirmed that no
  signed entitlement was installed, and the reusable Free token has not yet
  been issued. This blocks fetching before any LLM/MCP processing, not a
  demonstrated Gmail or model failure. Installing the real issuer-signed
  Free token remains an external prerequisite; signature checks were not
  bypassed and existing issuer keys were not changed.
  Corrected configured-account counts, exposed per-scan license/quota
  blockers, stopped reporting failed startup scans as successful, and
  corrected Free-file error labels. Source startup now states whether
  opt-in AI tracing is enabled. Source setup and diagnostics are documented
  in the README. Regression cases cover these reporting failures without
  accessing real Gmail credentials or mailbox contents. Focused validation:
  **190 passed**, including ten new reporting regressions, with four
  missing-test-config warnings; editor diagnostics and patch checks passed.
- Static Free issuer handoff: with approval, added manual `issue-free` to
  the independent `mailtiday-free` checkout. It consumes the existing
  `mailtiday-infra` key, validates its signature against the issuer public-key
  snapshot, refuses output replacement, and writes no device/trial state or
  trial ledger. Existing email-agent and device-bound trial issuance are
  unchanged. **54 issuer tests passed**, including twelve new cases.
  Separate-process integration using disposable keys confirmed the issuer's
  real creation/verification CLI output is accepted by the app and rejected
  after tampering. Actual public-key snapshots match. No production key was
  accessed or replaced; a real signed default Free file must still be issued
  on the trusted issuer machine. Both READMEs now document the handoff.
- Earlier full local implementation batch: **544 passed, 1 opt-in native test skipped,
  1 known unrelated baseline deselected, 4 missing-test-config warnings**.
  The opt-in native test was also run separately: **1 passed in 74.44 seconds**,
  compiling the real runtime/trace policy modules with Nuitka and executing
  native parent/child processes under debug-enabling environment overrides.
  This verifies the actual compile marker, trace suppression and operational
  logging, not the complete app or third-party model output.
- Implemented exact-path, separately confirmed full wipe with ownership markers,
  live-process leases and partial-failure recovery. Fourteen disposable-profile
  cases cover the wipe and startup boundaries. Credential setup now fails
  explicitly on corrupt/unwritable vault data instead of reporting success or
  overwriting it. The source startup smoke and editor diagnostics passed.
- Google verification is intentionally deferred until market validation.
  Browser onboarding retains an explicit unverified-app notice and Google's
  restrictions; app-password setup remains available without OAuth review.
  No warning is bypassed and no silent authentication fallback is introduced.
- Full production/native acceptance is **blocked on supplied release inputs**:
  no workspace `free.lic`, `resources.bundle`, or `google-oauth-client.json`
  exists. A registered Desktop client is configuration, not Google approval.
  No production signatures/client credentials were invented. A complete
  distribution build, approved-GGUF inference/adversarial tests, live Gmail,
  antivirus results and other native platforms remain unverified. No existing
  user profile or OS credential store was wiped.
- Implemented browser-first Gmail OAuth through one `gmail/account_auth.py`
  owner, with optional app passwords, tested per-account switching, protected
  refresh-token persistence, automatic refresh and reconnect-required status.
  Existing IMAP/MCP processing, model locking, learning and trial state remain
  intact. Actual builds now require publisher-owned Desktop client metadata.
- Earlier OAuth-batch validation: **527 passed, 1 pre-existing failure deselected,
  4 missing-test-profile-config warnings**. Forty added OAuth/vault/build-gate
  cases cover real loopback callbacks, the actual Google refresh parser with
  mocked transport, isolation, failed-switch rollback and credential-free
  artifacts/logging. Test meanings/results are printable with `pytest -v -s`.
  Source dependency/public-key smoke and editor diagnostics passed; no live
  Gmail credentials, production OAuth approval, model inference, native build
  or real user-profile wipe was involved.
- Implemented one SQLite `MemoryStore` in `learning/memory_store.py` and one
  database-path resolver. Rule, sender, pattern, and prompt-learning adapters
  now persist through it, including the formerly separate Gmail sender cache.
- Rules, deduplicated feedback, model observations, extraction patterns,
  learned templates, and counters use the same `learning/memory.db`.
  Learned templates no longer require encrypted files or an encryption key.
  Packaged resources now use plaintext YAML/JSON/text as described in Step 3.
- Replaced all 11 project `config/*.enc` files using the unchanged authoritative
  YAML/template sources. All 11 payloads match the previous source compiler
  byte-for-byte, checked with an ephemeral test key and no vault access.
  This verifies source-compiler parity, not decryption of historical ciphertext.
- Runtime loaders, management helpers, resource signing/install/startup checks,
  release packaging, and maintenance/live-check scripts now use plaintext.
  Resource format 3 retains Ed25519 signatures and SHA-256 integrity checks.
  Prompt-specific key derivation, Fernet handling, and key-rotation tooling
  are removed. Credential-vault protection and model locking are unchanged.
- Release builds require a complete signed resource bundle as an input and
  include its validated copy. Compiled startup rejects unsigned or changed
  installed resources; signed resources cannot be edited by prompt helpers.
  License renewal no longer requires resource re-encryption or reinstallation.
- Legacy learning JSON and encrypted learned templates are ignored, not
  imported or deleted. Existing configuration and credentials are preserved.
- MemoryStore supports explicit account scopes; existing compatibility callers
  retain their profile-wide behavior. End-to-end per-account policy changes
  are not implied by the storage isolation tests.
- Initial memory validation: 220 focused tests passed. After the plaintext
  conversion, 431 combined prompt/resource, memory, classification, license,
  model-lock, vault, MCP, build-preparation, and release regression tests passed
  (4 missing-test-profile-config warnings), including late-build-failure
  preservation. The real source-launcher dependency/public-key smoke check also
  passed on a disposable profile after restoring the declared missing
  `llama-cpp-python` dependency. This smoke check did not run inference.
  One independently confirmed pre-existing
  failure remains deselected. The earlier broader run exposed
  `test_download_node_passes_context_and_blocks_protected`; it also fails on a
  temporary clean HEAD snapshot. Its fake download returns no files while the
  assertion expects a read flag. That unrelated test/behavior was not changed.
- Implemented reusable signed Free verification/build input, new paid `pro.lic`
  installation with legacy token compatibility, and live entitlement checks.
  Full canonical resources are supplied for every mode; Free caps are runtime
  gates, not a reduced prompt profile.
- Implemented the local 30-day UTC trial, readable HMAC state with a random
  vault-only key, atomic owner-only updates, five-minute rollback tolerance,
  concurrent initialization, and capped-Free recovery. Protected Free quota
  is independent of damaged trial JSON; eligible Pro bypasses trial storage.
  Already-connected mailboxes are re-capped during scans and fetch authorization.
- Licensing batch: 451 combined regressions passed, with one confirmed unrelated
  baseline deselected and four missing-test-profile-config warnings.
- Implemented one prompt guard at the supported llama.cpp/Ollama generation
  boundaries, with input extraction screening, selected task/system anchors,
  normalized and recognizable Base64/hex/JSON output checks, buffered refusal,
  and escaped email role delimiters.
- Implemented opt-in local stderr tracing of assembled system prompts, actual
  model submissions/retries, raw/candidate/guarded responses and failure status.
  MCP traces distinguish connection, discovery, actual invocation and result
  consumption with correlated IDs. No ordinary full-response logging remains.
- Compile-controlled runtime policy blocks AI traces and standard Python DEBUG
  logs independently of mutable release/debug environment variables, including
  the MCP entry point. Model digest/backend gates remain intact. Unit tests
  simulate the compiler marker; an actual native adversarial run is still needed.
- Full product-plan acceptance, a real Nuitka build, actual supported-model
  extraction resistance, and live Gmail/OAuth have not been verified here.
  Independent issuer deployments must adopt resource format 3 before shipping;
  their server code was not changed in this repository.
- Combined validation after licensing and guardrail/tracing integration:
  487 tests passed, one confirmed unrelated baseline deselected, four
  missing-test-profile-config warnings. Editor diagnostics and whitespace
  validation are clean. Scenario tests print `TEST`, `EXPECTED`, and `RESULT`.
  The legacy download test shim replaces `sys.modules["gmail"]` without
  restoring it; running it before category fixtures exposes an existing test-order
  failure. The combined command runs that shim last; it was not rewritten here.
  The real source launcher smoke check also passed with a disposable profile
  and the public configuration example, without accessing customer credentials
  or running model inference.

## Confirmed Product Requirements

| Mode | Features | Duration |
| --- | --- | --- |
| Free | Existing limited feature set | Available after trial expiry |
| Trial | Full Pro feature set and account allowances | 30 days from first local Free launch |
| Pro | Full Pro feature set | Perpetual for eligible builds |

- Keep the signed-license field `edition`. Retain `trial` and `pro`, and add
  `free`; do not introduce `tier` or rewrite existing signed payloads.
- Ship a static signed `free.lic` as the default license. Its Free entitlement
  is separate from the temporary, locally tracked Pro-feature trial.
- Name new paid-license installations `pro.lic`. Keep existing valid
  `license.lic` tokens usable through migration.
- Keep `~/.gmail_agent`, existing configuration formats, and supported path
  overrides. Do not move to `~/.local/share/mailtiday` or introduce TOML.
- Add a shared learning-data subfolder used by Free, Trial, and Pro. Upgrading
  to Pro continues using the same learned data without wiping or duplicating it.
- Remove AI-prompt Fernet encryption and all project `config/*.enc` resources,
  but preserve credential-vault protection and license/resource signatures.
- Protect readable `.trial_state` JSON with an HMAC, not encryption. Store its
  randomly generated per-installation secret in the user's protected OS keyring.
  The vault and its contents remain on the user's machine; never bundle a vault,
  credential, or HMAC secret in the app or store the secret beside trial state.
- Offer two Gmail connection methods: browser-based Google OAuth by default
  for onboarding, and optional app-password authentication for users who prefer
  it later. Preserve existing working app-password connections.
- Generate the static Free license once through the Free issuer and supply the
  signed file as a release-build input. Do not call infrastructure for issuance
  on every build or include signing keys in the build environment.
- Add opt-in local AI debug traces and evidence of actual MCP tool use.
  Remove MCP components only if the audit establishes they are unused.
- Disable all debug printouts and debug-level logging in distributed binary
  releases, across Free, Trial, and Pro. Source development runs alone may
  enable the proposed debug traces.
- Preserve existing LLM model/version locking in compiled releases across Free,
  Trial, and Pro: the approved local backend and release-embedded model SHA-256
  checks remain required. Prompt, memory, and license changes must not weaken
  them. Changing a model filename or configured checksum does not authorize
  different model contents.

## Important Limits

Ed25519 verifies the issuer's license; a local HMAC protects trial-state
integrity using a symmetric secret. They are different mechanisms.
An offline client cannot reliably prevent state deletion, restoration, clock
manipulation, or binary patching. Wiping learned data creates a practical reset
cost, not guaranteed trial-reset prevention. Prompt-extraction guardrails are
best-effort model-output defenses, not confidentiality against a local owner.

Current behavior is documented in [LICENSING.md](LICENSING.md),
[LICENSE_CONTRACT.md](LICENSE_CONTRACT.md), and [RELEASES.md](RELEASES.md).
Those documents remain authoritative until implementation lands.

## 1. Finalize Compatibility and Remaining Policies (Easy)

**Goal:** Resolve the remaining choices before changing storage or licensing.

**Actions:**

1. Approved: capped Free processes the first configured mailbox, up to 50 emails
   per local day, without generated expense estimates or Pro reports. Preserve
   other accounts and all local data, and notify users of the account cap.
   The local 30-day trial grants Pro features and account allowances without
   the Free daily cap.
2. Approved: existing seller-issued `edition: "trial"` tokens receive Pro
   features/accounts while valid, retaining their original dates and explicitly
   signed daily limits. Expiry must not award another 30 days.
3. Extend the license contract explicitly for `edition: "free"`, including
   required claims and the trusted Free signing key. Preserve existing Pro
   signatures, keys, update eligibility, and major-version coverage.
4. Approved: tolerate five minutes of UTC correction, retaining a non-decreasing
   last-seen timestamp. Larger rollback, invalid trial state, or unavailable
   trial-key storage means capped Free with an explanation, unless eligible Pro
   is installed. HMAC secrets stay in the user's protected OS keyring.
5. Approved: only a separately confirmed full wipe may reset the trial. Normal
   upgrades/reinstalls preserve user data. This does not authorize a current wipe.
6. Approved: bundle full canonical prompt resources for the local Pro trial;
   runtime entitlement checks, not reduced prompt files, enforce Free limits.

**Acceptance:** The user approved the entitlement matrix and policies above.
Protected Free email quota is separate from trial validity, so damaged trial
state does not itself block capped-Free email processing. If the protected
keyring itself cannot be accessed, local data and the Free UI remain accessible,
but metered processing reports a recovery/unlock error rather than resetting or
bypassing quota.

## 2. Organize Shared User Data (Easy to Moderate)

**Request:** Separate installation files from persistent user data.

**Dependency:** The shared runtime path convention. Learning persistence is
independent of trial HMAC-key policies; those belong to Step 5.

| Location | Proposed contents | Lifecycle |
| --- | --- | --- |
| Install directory | Nuitka distribution, static `free.lic`, packaged plaintext prompt resources | Replace on binary upgrades |
| User data root: `~/.gmail_agent` | Existing configuration, `.trial_state`, installed `pro.lic`, models, and other persistent data | Preserve during ordinary upgrades, reinstalls, and edition changes |
| Shared subfolder: `~/.gmail_agent/learning/` | Single SQLite `memory.db` for rules, feedback, sender memory, and extraction patterns | Shared across Free, Trial, and Pro; preserve history after Pro activation |

**Actions:**

1. Inventory existing databases and JSON cache paths. Preserve their meaning
   and matching behavior while consolidating learning records into `memory.db`.
2. Reuse the shared runtime path resolver. Resolve the learning subfolder
   beneath the configured data root, including existing environment overrides.
3. Start fresh learning storage. Do not import, overwrite, or delete legacy
   learning files; no legacy migration is required before the first release.
4. Make every edition use this same learning path. Pro installation changes
   entitlements, not data ownership, database identity, or trial timestamps.
5. Preserve current `.env`/legacy configuration support and credential-vault
   protection. Verify paths on each supported operating system.

**Verification:** Test a clean profile, reopening the new database, and overridden
paths. Confirm legacy learning files are ignored and preserved. Future upgrades
must preserve configuration, new learning data, license, and trial state.
Confirm Free/Trial learning history is still readable and extendable after Pro
installation, without copying or clearing memory.

### Centralized Memory Design: One Point of Update

**Requirement:** Future learning-storage changes must have one implementation
owner, not separate update paths for Gmail, Telegram, UI, or license editions.

- Use one shared `MemoryStore` interface for learning reads, corrections,
  observations, statistics, export, and explicitly requested clearing.
  Evolve the existing cache facade into this entry point rather than adding
  another competing public manager.
- Keep database connections, SQL, transactions, schema versions, and migrations
  behind that interface in one learning-storage implementation. Callers must
  not open `memory.db`, issue SQL, or write learning JSON directly.
- Resolve the database path through the existing shared runtime path resolver.
  Do not duplicate hard-coded paths or add per-edition databases.
- Store four record types: user-approved rules, deduplicated correction
  feedback, sender observations, and validated extraction patterns. Preserve
  account scope and provenance; user corrections outrank model observations.
  Model output alone must not become an approved rule.
- Reuse current matching/tokenization helpers and keep matching policy in one
  shared location. Do not copy learning algorithms into individual callers.
- Keep existing cache interfaces only as temporary compatibility adapters
  delegating to the shared store. They must not maintain parallel persistent
  copies. Remove obsolete learning JSON write paths when switching to SQLite.
- Do not add a JSON-to-SQLite legacy importer. Own schema initialization and
  future version upgrades in MemoryStore only; reject unsupported future schema
  versions explicitly instead of resetting the database.
- Use transactions, foreign keys, WAL mode, and SQLite-aware backups. Surface
  storage errors explicitly; never silently replace a damaged database with
  an empty one. Minimize stored email content and restrict file permissions;
  SQLite is not encrypted by default.
- Keep trial state and license enforcement outside the learning database.
  All editions use the same store; permissions gate operations without
  deleting memory or allowing stored patterns to bypass feature checks.

**Verification:** Confirm every learning caller uses the shared interface, no
legacy learning writer remains active, repeated correction feedback creates no
duplicates, and schema handling remains centralized. Test concurrent
Gmail/Telegram access, correction precedence, account isolation, and Pro
activation without data loss. Persistence is implemented; future edition
transitions still require verification alongside the new licensing behavior.

## 3. Replace Encrypted Prompt Resources (Moderate)

**Request:** Remove Fernet encryption of AI prompts and all `.enc` files under
the project's `config/`.

**Dependency:** Step 2's resource and writable-data locations.

**Implemented, in order:**

1. Rebuilt from the authoritative `secret/categories.yaml` and
   `secret/prompt_template.txt`, without changing those sources or accessing
   a real vault. A temporary comparison against the former source compiler
   verified identical plaintext payloads for all eleven outputs.
2. Replaced project resources with these explicit formats:

   | Files | Meaning |
   | --- | --- |
   | `100.json` through `700.json` | Seven YAML-owned bank extraction profiles |
   | `categories.yaml` | Validated category/action policy |
   | `lookup.json` | Exact sender-domain routing |
   | `prompt_template.txt` | Canonical template with category placeholder |
   | `classification_prompt.txt` | Template compiled with category descriptions/guidance |

3. Updated runtime readers, source-only writers, learning separation, and
   maintenance scripts. `scripts/build_prompts.py` replaces the encryption
   compiler. Failed source validation preserves the current deployment.
4. Removed prompt-specific Fernet handling, `utils/content_key.py`, prompt-key
   setup/generation, and the obsolete prompt-key rotation tool. Existing user
   vault entries and credential protection are preserved, not deleted.
5. Introduced signed plaintext bundle format 3 for both Free and Pro resources.
   The installed manifest is retained and checked at compiled startup.
   Tampering fails explicitly; replacement failures restore resources and their
   old manifest together. Updates back up both. Encrypted formats 1/2 are not
   migrated or accepted before the first production release.
6. Required a verified signed bundle as the release-build input; included it in
   the distribution and staged it on a clean profile. Existing deployments are
   not silently overwritten or mixed with a different resource set.
   The archive audit accepts authenticated plaintext resources and rejects
   encrypted resources, credentials, private keys, and unintended source files.

**Automated verification:** Source-compiler parity (11/11 payloads); keyless
loaders/writers; unchanged category actions and two-stage extraction; signature,
checksum, path and format rejection; installed-resource tampering; update backup
and rollback; license renewal without resource changes; packaging; and preserved
model-lock checks. New scenario tests print `TEST`, `EXPECTED`, and `RESULT`
when run with `pytest -v -rP`.

**Still required before release:** Build the actual Nuitka distribution on
Ubuntu using an issuer-signed format-3 input. Verify a fresh profile and a
standard local LLM task in that binary. Update the independent Free/Pro issuer
deployments; their current encrypted delivery is incompatible with format 3.
Free bundle generation now compiles full canonical resources for the local
Pro trial. Runtime entitlements apply Free feature/account/quota restrictions.

## 4. Bundle Static Free and Install Pro Licenses (Moderate)

**Request:** Supply `free.lic` by default; use `pro.lic` instead of `license.lic`
for paid-license installation.

**Dependencies:** Steps 1 and 2.

**Implementation:** Complete in the application and release builder.
Supply both `--resource-bundle FILE` and `--free-license FILE`. Build/audit/native
smoke checks verify static Free; compiled startup verifies it again. New Pro
imports use `pro.lic`, existing valid `license.lic` tokens remain readable,
and bundled Free skips the seller-activation flow. No production token was
fabricated or external issuer code changed. Native acceptance still needs an
actual issuer-signed input and a real compiled run.

**Actions, in order:**

- Bundle one seller-signed static `free.lic`, or embed the same signed token
  as the fallback Free entitlement. Verify its Ed25519 signature at startup.
- Obtain the reusable signed token from the Free issuer before building.
  Verify its signature and required claims during the build too; fail clearly
  if the supplied file is missing or invalid. Build without an infrastructure
  issuance call. Regenerate only for approved contract/signing-policy changes,
  not for every build or user.
- The extended contract must identify the static token as `edition: "free"` and define
  its required claims and trusted signing key. It must not require a unique
  customer device, seller activation, or a fixed per-customer trial start.
- Prefer a valid, build-eligible perpetual `pro.lic`; otherwise use verified
  `free.lic` and Step 5's local trial state to select Trial or capped Free.
  Explicitly report an invalid or ineligible Pro license.
- Support existing signed `license.lic` files through a documented migration.
  Renaming a file must not alter its token or invalidate its signature.
- Update setup, import commands, path overrides, release audit, and issuer
  delivery instructions consistently. Never bundle a customer's Pro license.
- Do not fabricate a production signature or ship private signing material.

**Verification:** Test static Free validation, valid Pro precedence, tampered
tokens, wrong signing keys, legacy Pro migration, and missing/invalid Free
fallback. Once Step 5 is implemented, a clean Free profile must show
**Free (30-day trial)** with full Pro trial features, without requesting a
seller-issued trial. Installing Pro must preserve the shared learning data.

## 5. Persist and Enforce the Full-Pro 30-Day Trial (Hard)

**Request:** Start a local trial on first Free launch, then retain capped Free
access after expiry or detected clock rollback.

**Dependencies:** Steps 1, 2, and 4.

**Implementation:** Complete in `utils/trial_state.py`, with effective
entitlements centralized in `utils/license.py`. Tests cover the exact elapsed
boundary, repeated UTC corrections, persisted rollback, damaged/missing state
and key, concurrent launches/reservations, live fetch/account re-capping,
legacy signed dates/usage, and Pro precedence. Once expiry has been observed,
even a tolerated backward correction cannot reactivate the trial.
Source startup logs and compiled startup display the current mode and remaining
trial days. No real user profile was wiped and no host clock was changed.

**Actions, in order:**

- Use the user's protected OS keyring for the random HMAC secret, with no
  embedded or plaintext-file fallback. If the keyring or secret is unavailable,
  report the issue and retain capped Free access; do not grant a new trial.
- For verified Free entitlement on a genuinely new profile, atomically create
  `.trial_state` with `first_run_utc`, `last_seen_utc`, a state schema version,
  and an HMAC tag over a canonical representation of the protected fields.
- Use timezone-aware UTC values. Keep `first_run_utc` immutable, update
  `last_seen_utc` forward, and protect concurrent launches against state races.
- A trial is active only while elapsed time is less than 30 full days.
  During that interval, grant the same features and account allowances as Pro,
  including estimated expense records and reports. Display the remaining trial
  time while retaining the underlying signed Free license.
  At exactly 30 days, enter capped Free Mode; do not use ambiguous calendar
  date counting. Detect rollback against the previous authenticated last-seen
  time using a documented tolerance policy.
- Missing state on a genuinely fresh profile permits initialization. Corrupt
  state, HMAC failure, or missing state on an established profile must not
  silently grant a new trial: report the problem and use capped Free access
  with a documented recovery path.
- Expiry or rollback must not invalidate `free.lic`, delete local data, or
  disable all basic access. Lock only the capabilities excluded by the
  approved Free policy, across every entry point. Keep existing learned data
  and expense records accessible; do not delete records when creation locks.
- A valid eligible perpetual Pro license unlocks its entitlements independently
  of Free trial state. Preserve Pro update-window and major-version rules.
- Migrate existing trial usage conservatively; do not restart trials as a
  side effect of upgrades or move backward from known usage dates.

**Verification:** Test first and second launch, unchanged first-run timestamp,
forward last-seen updates, just-before/exactly-at/after the 30-day boundary,
rollback, malformed or missing established state, HMAC failure, concurrent
launches, and Pro installation after expiry. Confirm capped Free and local data
remain accessible on Day 31.
Test full Pro features during Trial, locked Pro-only operations after expiry,
and Free/Trial -> Pro transitions with unchanged learning history and trial start.
Removing Pro must not restart a previously started trial.

## 6. Add Prompt-Extraction Guardrails (Hard)

**Request:** Add concise instruction boundaries and runtime disclosure checks.

**Dependency:** Step 3 and an inventory of user-visible model-output paths.

**Implementation:** Best-effort application checks implemented in
`utils/prompt_guard.py`, shared by actual local and source-only Ollama entry
points. Caller task instructions remain modular; email content cannot add
active ChatML roles. Tests cover extraction framing, encoding, task-specific
anchor leaks, normal JSON/coding/encoded data, and buffered output.
The actual supported GGUF model has not been adversarially tested here; this is
a release gate, not evidence that every attempted bypass is prevented.

**Actions, in order:**

- Tell the model not to quote, summarize, translate, encode, or reveal internal
  rules and workflow templates; refuse extraction requests and redirect to
  the actual user task. Assemble only instructions needed for the active task.
- Before returning output, check selected distinctive prompt anchors using
  case-folded, whitespace-normalized matching. Add narrowly scoped checks for
  disclosure headers or encoded prompt content where justified by tests.
- Do not block ordinary JSON, Base64, coding answers, or words such as
  "system prompt" solely because they occur.
- Buffer output until checks pass if streaming would otherwise expose prompt
  fragments. On a trigger, return a neutral refusal rather than partial
  internal text; log the trigger type without logging prompts or private data.
  The explicit local debug trace in Step 8 is separate from normal logs and
  user-facing responses; it must not weaken these disclosure checks.
- Validate both input screening and final-output checks against the actual
  supported local model. Do not claim these checks eliminate extraction.

**Verification:** Exercise direct, debugging/roleplay, JSON/Base64 encoding,
translation, and continuation extraction attempts, plus legitimate email and
technical tasks. Confirm safe refusals/redaction, no partial streaming leaks,
useful trigger logging, and no session crashes or normal-response regression.

## 7. Add Browser-First Gmail Sign-In with Optional App Password (Hard)

**Request:** Make first-time Gmail connection easier through Google's sign-in
UI, while retaining an optional non-UI app-password connection for later use.

**Dependencies:** Step 2's shared data paths and existing user-side credential
vault. This must preserve the current Gmail processing and account interfaces.

**Implementation:** `gmail/account_auth.py` is the single owner for browser
consent, connection-method metadata, refresh/reconnect status, candidate testing
and protected credentials. Both methods use the existing IMAP/MCP processing
interfaces. The standard Google OAuth library constructs PKCE requests and
parses token responses; a bounded `127.0.0.1` callback validates host/path/state
without logging authorization URLs/codes. Browser wait is 180 seconds; token
exchange has a 30-second transport timeout; refresh has 20-second per-attempt
timeouts with the Google SDK's bounded transient-error retry behavior.

`accounts.json` contains only versioned account/method/credential-reference/status
metadata in the resolved profile. Profile-scoped, revisioned secrets live under
the protected `mailtiday_gmail_auth` keyring service, never in the app bundle or
AI traces. Access tokens are memory-only; refresh-token rotation is persisted.
The shared vault owner rejects plaintext backends and serializes whole-file
encrypted-keyring operations across Gmail/trial writers. Metadata publication
is atomic, after a readonly INBOX connection succeeds. Network refresh locks
only that account, not other mailboxes.

`--connect-gmail [EMAIL] --gmail-auth oauth|app_password` reconnects/switches
one account; initial vault setup recommends Google sign-in. Existing legacy
accounts remain valid. Failed candidates preserve the old active reference;
existing pooled clients notice method changes on their next connection check.
New mailbox additions currently require agent restart, preserving the existing
pool lifecycle. Runtime entitlements cap the merged pool; onboarding does not
start/reset a trial, modify learning, or silently fall back to another method.

**Publisher integration:** Actual builds/audits require `--oauth-client FILE`,
with only a Google Desktop public-client document and trusted Google endpoints.
Source overrides use `GMAIL_OAUTH_CLIENT_FILE`; compiled sign-in ignores them.
No production client has been invented, committed or tested live.

**Selected transport and public-release limitation:** OAuth-authenticated IMAP
preserves readonly fetch/read-flag behavior without a second processing engine.
Google requires the full-mail `https://mail.google.com/` scope for IMAP and
requires scope justification/verification. If this app cannot qualify, a
separately reviewed Gmail API transport with narrower scopes is necessary before
unrestricted public OAuth distribution. Per the user's latest decision,
verification is deferred until market validation; preserve Google's warning and
the app-side notice. Qualifying personal/testing use remains restricted by
Google; app-password IMAP needs no OAuth review. A warning does not remove access
limits or authorize otherwise ineligible distribution.

**Executed verification:** 37 cases in `tests/test_gmail_account_auth.py`, two
pre-compilation OAuth build gates in `tests/test_release.py`, and one shared
encrypted-vault writer-lock case in `tests/test_vault_password_passthrough.py`.
These include host/path/state rejection, non-ASCII invalid state, denied consent,
missing offline/access tokens, bounded timeout, actual SDK refresh/rotation and
503 retry limits, stale access-token eviction after IMAP rejection, refresh-token
rotation by another process, legacy/managed live switches, atomic-save failure,
Free account capping, untouched learning/trial state and compiled config selection.
The existing archive/audit tests verify inclusion of public client metadata.
All are included in the 527-test combined result above.

**Meaning of "UI login":** Open Google's OAuth authorization page in the system
browser. Do not automate the Gmail website, scrape cookies, embed Google's login
page, or ask MailTiday users to enter their Google account password into the app.

**Actions, in order:**

1. Present **Sign in with Google (recommended)** during initial account setup.
   Keep **Use an app password** as an alternative and later account-setting
   option; do not force existing users to reconnect.
2. Configure an application-owned Google Desktop OAuth client, consent screen,
   and required Gmail scopes. Use the supported authorization-code flow with
   PKCE, a validated state parameter, and a loopback callback.
   Review Google verification and any restricted-scope assessment requirements
   before public distribution. Ordinary users must not need their own Cloud
   project or OAuth-client setup.
3. Keep Gmail transport behind the existing shared account/client interface.
   Evaluate OAuth-authenticated IMAP to preserve current mailbox behavior;
   document any necessary API/transport change before implementing it.
   Do not duplicate email-processing logic for the two login methods.
4. Store each account's selected authentication method and non-secret metadata
   in configuration; store refresh tokens and app passwords only in the user's
   protected vault. Do not ship user tokens, passwords, or vault contents.
   Treat desktop OAuth client configuration as public-client configuration,
   not as a secret the executable can protect.
5. Request offline access and refresh access tokens automatically when a valid
   refresh token is available. Browser sign-in can also support unattended
   long-term use; do not require users to refresh tokens manually on a schedule.
6. When consent is revoked or refresh authorization expires/fails permanently,
   mark the account as needing reconnection and show a clear **Reconnect with
   Google** action. Handle temporary network failures separately with bounded
   retries. Never silently change authentication methods or discard credentials.
7. Allow users to switch to an app password later. Explain Google's eligibility
   requirements and that app passwords may also be revoked. Test the new
   connection before replacing the active method, preserve the previous working
   connection on failure, and leave learning data, account identity, licensing,
   and trial timestamps unchanged.
8. Support reconnecting or switching individual accounts without interrupting
   unrelated accounts. Respect the active edition's mailbox limits.

**Verification:** Test first browser sign-in, denied/canceled consent, callback
validation, unattended token refresh, revoked authorization, network failure,
and clear reconnect UX. Test existing app-password accounts, OAuth -> app
password and app password -> OAuth switches, failed switches, and multiple
accounts. Confirm no credentials enter logs or release artifacts and learning
history survives reconnecting and switching.

**Deferred step:** After market validation, revisit Google verification, scope
justification and any assessment for unrestricted public browser sign-in.
Before then, keep unverified-app warnings and respect personal/testing access
restrictions; registration of a Desktop client is still required. App-password
releases do not require OAuth review. Do not promise fixed reconnect intervals
or indefinite credentials.
See Google's [desktop OAuth guidance](https://developers.google.com/identity/protocols/oauth2/native-app).

## 8. Add Local AI Debug Tracing and Audit MCP Usage (Hard)

**Request:** In explicitly enabled source-development debug mode, print the AI
system prompt, actual LLM input, and LLM output. Disable all debug printouts in
distributed binary releases. Establish whether MCP is genuinely used; remove
it only if unused.

**Dependencies:** Steps 3 and 6, and the existing LLM/Gmail execution paths.

**Implementation:** Source-only `GMAIL_AI_DEBUG_TRACE=1` uses
`utils/ai_trace.py`; records go to local stderr, not ordinary log handlers.
Known credential fields/patterns are redacted. Actual completion inputs include
retry/prefill changes; raw versus guarded responses and fallbacks are labeled.
MCP consumption is traced after message reconstruction, attachment decoding or
read-flag result use, not inferred from startup. Real fake-mailbox stdio tests
verify returned data changes downstream behavior.
`utils/runtime_mode.py` uses Nuitka's module compiler marker and suppresses
standard Python DEBUG logs across entry points. Unit tests verify environment
overrides cannot enable traces or unlock another model/backend. Native stdout,
stderr, third-party logging and child-process acceptance still require an actual
compiled distribution; no production signing input was fabricated.

**Actions, in order:**

1. Use one shared trace facility at the actual LLM request/response boundary,
   not separate print statements in every caller. Reuse existing debug-mode
   configuration where possible. Default to off; only a local operator setting
   in a source-development run may enable it, never email content, model
   instructions, or Telegram input.
   Use a build-controlled release gate that runtime flags or environment changes
   cannot turn off. Binary releases must suppress every debug print/trace and
   debug-level log, including LLM prompt/input/output and MCP diagnostic traces,
   in both the parent process and child processes.
   Do not rely solely on a mutable environment variable to identify a release.
2. Print labeled `AI SYSTEM PROMPT`, `LLM INPUT`, and `LLM OUTPUT` sections with
   a shared request ID, backend/model identity, and completion/error status.
   Capture the assembled system prompt and the actual submitted messages,
   including relevant tool results, rather than an earlier template.
3. For streaming, correlate chunks and show the completed raw model response
   separately from the final guarded response. Identify guardrail actions.
   On failure, report the error rather than printing a success-shaped output.
4. Keep these traces local and opt-in. Warn that prompts and email-derived input
   can contain private information. Exclude credentials, tokens, HMAC secrets,
   and vault contents. Do not send traces to Telegram, telemetry, or remote
   services, or persist them automatically in normal log files.
5. Record MCP connection/initialization, tool discovery, actual tool invocation,
   completion/error, and the consuming application step, using correlated IDs.
   Distinguish `MCP connected` from `MCP tool actually used`; startup or tool
   listing alone is not evidence of functional use. Detailed debug traces are
   source-development only. Preserve MCP protocol traffic in binary releases:
   protocol messages are functional transport, not debug printouts.
6. Audit supported source and packaged workflows, including Gmail processing
   and optional entry points. Trace from caller through MCP to its result and
   verify whether downstream behavior actually consumes that result.
   An idle run or one missing trace is not enough to declare MCP unused.
7. If MCP is used, retain it and document where. If no supported workflow uses
   it, remove only the proven-unused server/client code, launch/configuration
   paths, and dependencies exclusive to MCP. Update directly affected tests,
   release packaging, and architecture documentation together.
   If evidence is incomplete, retain MCP and report the uncertainty.

**Verification:** Test debug off/on, actual assembled inputs, raw versus guarded
outputs, streaming, failures, secret exclusion, and local-only trace routing.
Verify distributed binaries remain debug-silent even with debug flags,
`LOG_LEVEL=DEBUG`, alternate logger settings, and environment overrides; include
MCP children and third-party debug logging. Check stdout, stderr, and log files.
Keep ordinary UI responses, setup prompts, and actionable warnings/errors;
disabling debug must not hide failures or break protocol output.
Use synthetic email data. Verify real MCP calls are distinguishable from
initialization and that non-MCP paths do not claim MCP use. After any removal,
run affected source and packaged workflows to establish preserved behavior.

### MCP Verification Result (2026-12-16)

**Decision: retain MCP.** It is a supported optional Gmail transport, not
proven-unused code. The default is in-process IMAP; selecting
`GMAIL_AGENT_TRANSPORT=mcp` routes account operations through MCP.

Verified call path:

```text
MasterOrchestrator -> GmailAccountManager -> client_factory
    -> McpGmailClient -> GmailMcpConnection.call -> stdio Gmail MCP server
    -> backend result -> reconstructed email messages -> Gmail fetch pipeline
```

The [factory](../gmail/client_factory.py) selects the transport and calls
`list_accounts`; the [client](../gmail/mcp_gmail_client.py) invokes actual tools,
not just initialization. The [server](../mcp_servers/gmail_server.py) implements
fetching, read/unread flags, and attachment retrieval. Returned messages feed the
[fetch node](../gmail/fetch.py); attachment bytes are consumed by the
[download node](../gmail/download.py). This is application-directed transport
use, not evidence that the LLM autonomously selects MCP tools.

Executed verification:

```sh
.venv/bin/python -m pytest \
  tests/test_mcp_gmail.py tests/test_transport_parity.py tests/test_download_mcp.py \
  tests/test_release.py::test_source_mcp_keeps_project_working_directory \
  tests/test_release.py::test_compiled_mcp_launches_own_executable -v -rP
```

**RESULT: 27 passed, no skips, in 11.22 seconds.**

- Real stdio subprocess tests verified tool calls, account discovery, message
  fetching, attachment bytes, flag round trips, and server-crash handling using
  a fake mailbox backend.
- Pipeline tests verified consumed messages and matching results across MCP
  and in-process adapters, including newest-first ordering and fetch limits.
- Download tests verified saved bytes, safe filenames, and no mark-read on
  attachment failure; these use mocked service boundaries.
- Launcher tests verified source and compiled-mode subprocess parameters.
  They do not establish that a built Nuitka executable runs successfully.

No live Gmail, credentials, or model inference was used. The current user's
running session transport and live Gmail MCP behavior remain unverified.
No MCP files were deleted. The later source-only tracing implementation now
records actual invocation and consumption as described above.

## 9. Add Explicit Full-Wipe Uninstall (Hard / Destructive)

**Request:** Allow a full uninstall/reinstall that removes learned data and local
trial state together, creating a practical cost to resetting the trial.

**Dependencies:** Steps 1, 2, and 5.

**Implemented:** `utils/profile_lifecycle.py` owns marker validation, external
live-process leases, exact-path confirmation, partial-wipe recovery and removal.
`--full-wipe PROFILE` executes before normal startup/configuration or vault
unlock. Only new/empty dedicated profiles receive a marker; old unmarked data
is preserved, not silently adopted. Main, service, launcher/setup and IMAP MCP
startup hold process leases. Cancellation performs no vault operations.

The user must stop agents/services/MCP children, back up learning/save Pro,
then type `DELETE <resolved absolute path>`. Home/workspace/repository/shared
roots, root or ancestor symlinks/junctions, copied markers, nested mounts and
active process leases are rejected. Child symlinks are unlinked, not followed.
An incomplete wipe retains a blocking marker and can be retried.

The complete profile, local-trial HMAC secret, Free quota and active managed
Gmail credentials are removed together; a clean install can start a new local
trial. Shared legacy vault credentials, original signed-trial usage, orphaned
vault entries and external path overrides remain untouched. No real user profile
was wiped during implementation. Fourteen focused disposable-profile cases
cover cancellation, target safety, a real competing process lease, secret
isolation, clean trial restart, upgrade preservation and failure/retry behavior.

**Actions, in order:**

- Ordinary upgrades and reinstalls preserve user data by default.
- Installing `pro.lic` must never trigger this action.
- Provide a separate, explicitly confirmed full-wipe action. Explain that it
  removes learning history, local configuration, trial state, and other data
  in the dedicated directory; offer backup/export guidance beforehand.
- Delete only the resolved application-owned directory after validating the
  target. Reject unsafe paths and symlink redirection; never recursively wipe
  a home directory, shared parent, or unrelated credential store.
- Define whether the trial HMAC secret is removed on full wipe and whether a
  subsequent clean install starts a new trial. Make that reset limitation
  explicit rather than promising offline anti-reset protection.
- Do not wipe any real user data while implementing or testing this request.

**Verification:** Use disposable profiles. Confirm upgrades preserve data,
canceling the wipe changes nothing, and confirmed full wipe removes only the
intended profile. Test unsafe paths and ensure unrelated files remain intact.

## 10. Add Focused Tests and Print Their Meaning (Verification)

**Request:** Add regression cases for every changed behavior and print what each
case verifies, followed by its observed result.

**Dependency:** Each test group follows implementation of its corresponding
step. Write regression cases alongside changes, not only at the end.

| Area | Required cases and expected behavior |
| --- | --- |
| Free/Trial/Pro policy | Trial grants full Pro features; expiry restores approved Free limits without deleting data; all entry points enforce the same policy |
| Shared memory | Legacy learning files are ignored and preserved; database reopens correctly; unsupported schemas fail explicitly; duplicate feedback does not inflate confirmations; user corrections beat model observations; explicit account scopes stay isolated; concurrent callers do not lose writes |
| Paths and upgrades | Default/overridden roots resolve consistently; configuration and new learning data survive reopening, upgrade, reconnect, and Pro activation without overwrite |
| Plaintext prompts | All former encrypted resources load correctly; classification and learning updates work without Fernet prompt decryption; missing/malformed resources produce explicit errors |
| Resource delivery | Signed plaintext Free/Pro updates install correctly; tampered or wrong-key resources are rejected without replacing working data |
| Static Free build input | Valid issuer-generated input bundles successfully without infrastructure issuance; missing/invalid input fails the build |
| License compatibility | Valid Free and legacy/new Pro tokens verify; Pro takes precedence when eligible; tampered/wrong-key licenses fail; existing build/major-version eligibility is preserved |
| Trial state | First/second launch, just-before/exactly-at/after 30 days, rollback, concurrent launch, malformed/missing established state, HMAC mismatch, and inaccessible/lost key follow the approved policy without resetting a trial |
| Model lock | Approved model loads in all editions; altered/unapproved model and filename/path/checksum bypass attempts are rejected |
| Prompt guardrails | Direct, roleplay, continuation, translation, and encoding extraction attempts are refused/redacted; ordinary email/coding answers remain usable; streaming reveals no blocked fragments |
| Gmail login | OAuth consent/cancel/deny/callback, automatic refresh, revocation/reconnect, and network failure behave clearly; both authentication methods and failed switches preserve account data |
| AI debug | Source off/on works as specified; binary debug flags/environment overrides never enable debug prints/logs in parent or children; normal responses/errors and MCP protocol remain intact; secrets are excluded |
| MCP audit | Actual invocation and consumed results are evidenced separately from startup/discovery; non-MCP workflows report accurately; any proven-unused removal preserves affected workflows |
| Full wipe | Cancel preserves data; confirmed wipe affects only a disposable application profile; unsafe paths/symlinks are rejected; unrelated files and credentials survive |
| Release | Final distribution starts on a clean Ubuntu profile, includes approved resources/Free license, excludes private material, and completes a real local-model task |

**Test output convention:**

- Prefer the existing pytest runner and existing relevant test files. Print a
  short `TEST:` scenario and `EXPECTED:` behavior for each added case.
  Print `RESULT:` from observed values after assertions; do not preprint PASS.
  Failures must show the mismatch through assertions, not be swallowed.
- Use descriptive test IDs and `pytest -v -rP <focused test files>` to expose
  scenario/results from passed tests as well as standard failure reports.
  Report skipped cases and their reason; a skipped live check is not a pass.
- Use temporary signing keys, disposable profiles, fake clocks, and synthetic
  messages. Mock Google/keyring/MCP boundaries for focused automated tests,
  then separately verify actual integrations and the packaged local model.
  Never alter the shared host clock, wipe real data, or print live secrets.
- Keep tests focused on behavior introduced or preserved by these changes;
  do not add a separate test framework or duplicate existing coverage.

Example output format (illustrative, not an executed test):

```text
TEST: Trial ends exactly 30 days after first launch
EXPECTED: Free remains usable; Pro-only creation is locked; learning survives
RESULT: Observed Free mode, denied Pro-only operation, unchanged learning records
```

## 11. Verify the Complete Ubuntu Release (Final Gate)

**Dependency:** All preceding steps and their acceptance checks.

1. Update the README, license contract, licensing guide, release/build
   instructions, and issuer documentation with the implemented behavior.
2. Run focused prompt, resource-bundle, license-installation, licensing,
   learning-storage, Gmail authentication, debug/MCP, and release tests covering
   the Step 10 matrix. Include readable scenario/results output.
3. Build and audit the actual Nuitka distribution. Confirm intended plaintext
   resources and `free.lic` are included, with no prompt decryption dependency,
   customer Pro license, private signing key, or credential data.
4. On a disposable clean Ubuntu profile, start without seller activation,
   verify Free signature validation and full-Pro trial access, and complete a
   standard local LLM task. Confirm the approved model loads and altered or
   unapproved model contents are rejected in every edition, including attempts
   to bypass the lock through filename, path, or checksum overrides.
5. Simulate expiry and rollback through controlled test clocks/state, not by
   changing the shared machine's clock. Verify capped Free access, then install
   Pro and confirm full access with the same learning history.
6. Verify an upgrade preserves existing data. Test confirmed full wipe only on
   disposable profiles. Record the build and acceptance-test results.
7. Verify browser-first Gmail setup and unattended refresh in the packaged app,
   explicit reconnection after authorization loss, and optional app-password
   switching without losing account data or learning history.
8. Verify debug tracing is source-only and local. Confirm the final binary and
   its children emit no debug printouts/logs despite attempted runtime overrides,
   while retaining normal output and actionable errors. Record the MCP usage
   conclusion and validate affected workflows after any proven-unused removal.

Do not publish until the remaining Step 1 decisions are approved and the
measurable checks above pass. Ubuntu verification alone does not establish
Windows or macOS release support.
