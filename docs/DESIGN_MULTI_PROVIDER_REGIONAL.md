# Design: Multi-Provider Mail and Regional Catalogs

Status: generic IMAP and personal Outlook provider paths are implemented with
mocked-provider tests, including MCP routing. Experimental static regional
selection is implemented; legacy remains the default. Regional bank membership,
real-model quality and token evaluation remain unverified. An experimental
release build can omit Google OAuth configuration; native packaging and
live-provider acceptance remain outstanding.

## Agreed scope

- Add generic secure IMAP and personal Outlook.com, including provider-aware
  MCP. Fastmail, iCloud and Proton-specific integrations are outside this
  implementation scope.
- Use static user-selected core, Canada, US or Canada+US guidance and related
  banking resources. Existing profiles retain legacy behavior; new profiles
  are intended to start with core-only once the prompt quality gate is met.
- No benchmark thresholds were provided. Measure and report; do not claim a
  token or model-quality acceptance gate has passed without agreed thresholds.

The original requests provide the detailed behavioral and testing requirements:
[multi-provider](CHANGE_REQUEST_MULTI_PROVIDER.md) and
[regional catalogs](CHANGE_REQUEST_REGIONAL_CATALOGS.md).

## Mail architecture

```text
CLI / Telegram / polling
        |
account manager -- provider-qualified account identity
        |
mailbox port -- in-process adapter OR MCP client/server
        |
shared IMAP operations -- provider authentication
                         |-- Gmail (existing)
                         |-- generic IMAP: explicit host, port, TLS, username
                         `-- Outlook: Microsoft OAuth2 / MSAL
```

Provider implementations belong in `providers/imap/` and
`providers/outlook/`; keep Gmail entry points compatible. The factory discovers
accounts from the shared credential store and selects an adapter. MCP must
carry the same provider-qualified identities and expose the existing narrow
mailbox operations; credentials and token caches stay in the server process.
Do not silently route a non-Gmail account to Gmail or drop it in MCP mode.

Generic IMAP stores the password in the protected credential store. Connection
settings need an explicit, validated per-account configuration with atomic
publication and rollback coordinated with credential activation. Require
certificate-verified implicit TLS or STARTTLS before authentication. A
candidate must connect successfully before replacing a prior account.

Outlook uses a publisher-supplied Microsoft public-client ID, browser consent
and delegated IMAP OAuth. The encrypted/protected MSAL cache and refresh
updates are scoped and locked so one process or account cannot overwrite
another. Never embed a client secret or use password authentication as a
fallback. Registration, permissions and live sign-in must be verified with a
real personal Outlook.com account before claiming support.

Message actions must retain their originating provider, account, mailbox,
UIDVALIDITY and UID; reject stale references. This identity must survive
in-process and MCP flows, reviews and license checks. Continue sequential
polling and coordinate overlapping scans; preserve Gmail behavior and
credentials. A single account's network failure must not stop other accounts.
Currently both `GmailAccountManager` and the MCP IMAP backend index clients by
email, while IMAP flag changes accept bare UIDs. Those existing interfaces must
be migrated together; adding a new connection class alone is insufficient and
can target the wrong account or message.

## Regional resources

The existing YAML remains the legacy baseline and shared policy. Separate core,
Canada and US selector files identify examples to remove or regional guidance
to add. Core is composed by removing the selected fragments from the baseline.
The baseline is deliberately not yet a physically separate core-only YAML:
moving its embedded examples would need a lossless authoring migration.
All category IDs, action and safety rules, aliases and generic receipt policy
remain shared. Overlays cannot override actions or silently enable a bank.

At build time validate all combinations and embed regional metadata and a
baseline prompt checksum in the category resource. Runtime composition is
deterministic and verifies that checksum and the bank lookup. The existing
signed inventory and bundle format remain unchanged; old bundles work in
legacy mode but cannot enable regional profiles. Install a newly signed
bundle for regional selection. Older applications ignore the additional YAML
metadata and continue using the legacy prompt. Selection is persisted outside
signed resources and takes effect after all running processes restart. Before
rolling back to an old bundle, select `legacy`; otherwise a new application
will stop with an explicit missing-regional-resources error.

The legacy selection preserves the current classification prompt and banking
routing. Core-only uses generic receipt extraction. Canada/US selections can
use reviewed enabled templates associated with selected regions; currently no
bank membership is verified, so every regional profile uses generic extraction.
The sender lookup and category checks remain in place for future reviewed
memberships. Missing or mismatched selected resources fail explicitly.

`classification_prompt.txt` currently contains category descriptions and
examples; bank JSON files are loaded separately for receipt extraction.
Measure assembled classification input tokens separately from receipt
extraction tokens, and compare actual model outcomes against a labeled
cross-region corpus before changing the default prompt.

The current compiled prompt lengths are 19,597 characters for legacy, 17,454
for core, 18,321 for Canada, 17,677 for US and 18,544 for Canada+US. These
are not token counts or quality results.

## Delivery checks and external prerequisites

- Automated tests: provider and credential isolation, IMAP TLS/auth, MCP
  routing, stale message identities, licensing, regional composition and
  selection, receipt routing, resource signing and migration, plus existing
  Gmail regressions.
- Live integration: a compatible IMAP account and a personal Outlook.com
  mailbox with a publisher-owned Microsoft app registration are needed.
  Until tested, label both provider paths unverified rather than supported.
- Regional quality: real supported model, tokenizer, representative
  consented/synthetic examples and agreed numeric quality/size thresholds are
  needed. Do not equate mocked tests or byte counts with model acceptance.
