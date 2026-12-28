# Change Request: Multi-Provider / Non-Gmail Launch

Status: **generic IMAP and personal Outlook implemented experimentally,
including provider-aware MCP and a non-Google release-build option;
live-provider and native packaged-release acceptance remain outstanding**.

## Goal

Validate whether people will pay for MailTiday using Fastmail, iCloud Mail,
Proton Mail Bridge, personal Outlook.com, and other compatible IMAP hosts.
Reduce the initial dependency on Gmail and its unexpected launch costs without
removing or breaking Gmail. Build on the working Gmail processing pipeline,
the existing Outlook proposal, and the shared credential store.

**$0 / immediate is a planning target, not a verified cost or a promise of
free provider accounts.** Record the actual Gmail cost and cause before
assuming this change avoids it. Provider subscriptions, test accounts,
Microsoft registration/verification, distribution, support, and payment
processing can still cost money. No paid infrastructure or subscription
purchase is authorized by this request.

## Recommendation and release sequence

Use IMAP as the common mailbox transport. Deliver in small, independently
testable slices, rather than holding all providers until Outlook is ready:

1. **Foundation and pilot:** preserve Gmail and add secure, manually configured
   IMAP. Fastmail and iCloud presets are outside the currently authorized
   provider scope. First prove the entire processing
   workflow with real consenting test accounts; add a provider to launch
   materials only after its own acceptance checks pass.
2. **Proton Mail Bridge:** add the local Bridge-specific connection and
   certificate flow, then test it separately. It requires the user to run
   Bridge and have an eligible paid Proton plan.
3. **Personal Outlook.com:** use browser OAuth with MSAL, as proposed in
   [CR-20261220-03-outlook.md](CR-20261220-03-outlook.md). Recommend OAuth
   IMAP to reuse the common transport;
   verify Microsoft registration, consent,
   scopes, and live behavior before committing to it. Reconsider Graph only if
   OAuth IMAP proves blocked or unsuitable. Business/school accounts and shared
   mailboxes remain a separate phase.

These are launch targets, not claims that support already exists. The first
slice can be piloted while later providers are still in progress; label each
provider's status accurately. Generic IMAP means only hosts whose connection,
authentication and behavior have been verified, not a guarantee of
compatibility with every IMAP service.

## Provider setup and prerequisites

| Target | Proposed incoming connection | User prerequisites and limitations |
| --- | --- | --- |
| Fastmail | `imap.fastmail.com:993`, implicit TLS; app password | Full Fastmail username, including domain. Fastmail Basic does not include third-party IMAP access. |
| iCloud Mail | `imap.mail.me.com:993`, implicit TLS; app-specific password | Apple documents the mailbox name as the usual username, with the full address as an alternative. Allow a separate login username. |
| Proton Mail Bridge | User-configured **local** Bridge host and port, with Bridge's selected SSL or STARTTLS mode and Bridge credentials | Bridge must already be installed, signed in and running on the same machine; an eligible paid Proton plan is required. Do not use the Proton account password or connect directly to Proton as ordinary remote IMAP. |
| Outlook.com personal | Microsoft OAuth2 / MSAL and IMAP, subject to live validation | Publisher-owned Microsoft app registration and working user consent are required. Outlook.com requires modern authentication; do not offer ordinary password login as a workaround. |
| Other IMAP | User-supplied host, port, login username and secure connection mode; password/app password when the host permits it | The user must know the provider's settings and have IMAP access enabled. Providers requiring their own OAuth flow are not automatically supported. |

Use explicit provider selection, including for custom domains; email domain
alone is not reliable provider discovery. Preserve and display the mailbox
address separately from the IMAP login username. Do not add SMTP, sending,
calendar, contacts, POP, or server-side folder management.

Provider documentation checked 2026-12-21:
[Fastmail settings and plan limits](https://www.fastmail.com/help/articles/1500000278342/),
[iCloud settings](https://support.apple.com/en-us/102525),
[Proton Bridge settings](https://proton.me/support/comprehensive-guide-to-bridge-settings),
[Proton Bridge plan requirements](https://proton.me/support/bridge-linux-login-error),
[Outlook.com IMAP settings](https://support.microsoft.com/en-gb/outlook/settings-for-imap4-access-to-microsoft-personal-email-accounts),
and [Microsoft OAuth for IMAP](https://learn.microsoft.com/en-us/exchange/client-developer/legacy-protocols/how-to-authenticate-an-imap-pop-smtp-application-by-using-oauth).
Recheck provider settings and plan requirements before shipping.

## Current code and proposed changes

- Organize provider-specific implementations in separate folders: for example,
  `providers/outlook/` for Microsoft authentication and setup, and
  `providers/imap/` for the shared standard IMAP client and generic-host
  configuration. Fastmail and iCloud can use IMAP presets; Proton Bridge
  needs its own provider-specific setup within this structure. Keep common
  protocol operations shared rather than copying the IMAP client into each
  folder. Keep the existing `gmail/` entry points and integrations compatible;
  moving Gmail is not required for the initial milestone.
- [`gmail/ports.py`](../gmail/ports.py) defines the mailbox-facing port;
  [`gmail/client_factory.py`](../gmail/client_factory.py) selects in-process
  Gmail IMAP or the Gmail MCP transport. Extend the mailbox boundary and
  factory to route by provider without duplicating classification, download,
  expense generation, review or licensing logic.
- [`gmail/imap_client.py`](../gmail/imap_client.py) already implements IMAP
  `UNSEEN`, `BODY.PEEK`, message fetching and flag changes, but is coupled to
  Gmail authentication, host assumptions, implicit TLS and Gmail account
  management. Extract/reuse the common IMAP operations; explicitly configure
  host, port, TLS mode and provider-specific authentication. Avoid a separate
  copy of the pipeline per provider.
- [`gmail/account_manager.py`](../gmail/account_manager.py) runs the existing
  pipeline separately per account and polls on a background thread, but indexes
  clients by email. Use a provider-qualified account identity throughout
  discovery, routing, summaries, review, license limits and cleanup so equal
  addresses or overlapping IMAP UIDs cannot target another account. Preserve
  existing Gmail records and readable review history. Map IMAP message
  references to account, mailbox and UIDVALIDITY plus UID; reject stale
  references rather than modifying a different message after a mailbox reset.
- [`utils/credential_store.py`](../utils/credential_store.py) already supports
  provider-qualified metadata and protected credentials, but only Gmail has
  production authentication. Add and test the necessary provider adapters,
  preserving Gmail's existing credentials and connection methods. Its v2
  metadata is not readable by older releases: warn and back up the profile
  before adding a non-Gmail account; document rollback rather than silently
  discarding metadata or credentials.
- Add connection and account-management UX in the existing entry points,
  including [`release_main.py`](../release_main.py), setup and user docs.
  Keep existing Gmail commands and data paths working. The current native
  build requires Google client configuration; make non-Gmail-only packaging
  possible without it, while requiring valid Google configuration whenever
  Gmail OAuth is offered. Test source and packaged setup, not just adapters.
- Preserve `GMAIL_AGENT_TRANSPORT=mcp` for Gmail. For non-Gmail accounts,
  either add equivalent provider-aware MCP routing in this milestone or
  explicitly report that the selected transport does not support them; never
  silently skip accounts, downgrade transport, or send their credentials to
  the Gmail MCP server. In-process IMAP is the recommended first pilot.
- Review current shared learning behavior before deciding whether any new
  isolation is required: the memory store supports account scopes, but existing
  compatibility callers may use profile-wide learning. Do not promise
  per-account learning isolation until it is implemented and tested.

## Connection and data safety

- Keep secrets in the existing protected store, not account metadata, CLI
  arguments, logs, traces, crash reports, or release artifacts. Accept
  passwords using a hidden prompt or another protected input. Validate a new
  connection before publishing it; failed switches retain the old working
  account and credential.
- For remote IMAP, require implicit TLS or STARTTLS with certificate and host
  name verification before authentication; reject plaintext and failed TLS
  negotiation. Never automatically retry with weaker security. Bind OAuth
  tokens to the intended provider's endpoint and scopes.
- For Bridge, accept only loopback connections in the first release. Support its
  configured SSL/STARTTLS mode and explicit user-approved trust of the
  exported Bridge certificate, scoped to that connection. A changed or invalid
  certificate must fail visibly and require renewed user verification; do not
  globally disable certificate checks or export/store Bridge's private key.
  Verify the chosen trust method against real Bridge behavior on each
  supported platform.
- Distinguish invalid/revoked credentials from network, TLS, Bridge-offline and
  provider outage failures. Report actionable account-specific errors, retain
  usable credentials on temporary failures, and retry with bounded backoff.
  Do not report failed fetches as empty successful mailboxes.
- Keep existing mailbox semantics: process unread `INBOX` messages; fetch
  without marking read; apply existing safety and classification policy before
  changing flags. KEEP remains unread and can be processed again. No message
  deletion, sending or new mailbox actions are introduced.
- Extend profile wipe and credential removal to new accounts without removing
  unrelated credentials. Preserve current licensing, account caps and quota
  enforcement across all providers, including mixed-provider accounts.

## Threading recommendation

**Do not add per-provider or per-account worker threads for launch.** The
current manager already uses one background polling thread and processes
accounts sequentially. Continue polling instead of adding IMAP IDLE or push;
the foreground caller, Telegram and polling must coordinate so only one scan
can process an account at a time, including across processes where applicable.
Define and test lock ownership, shutdown and cancellation; an IMAP connection
must never be used by concurrent commands. A slow/offline account must time out
and report failure without preventing later accounts from being attempted.

Measure account count, end-to-end scan duration, and responsiveness using
synthetic mail and consenting testers. Consider bounded concurrency only if
measurements show an unacceptable delay, after specifying model/LLM safety,
quota reservation, credential refresh, review writes, rate limits and
per-account connection ownership. Do not run multiple model calls in parallel
without establishing that the configured backend supports it.

## Implementation and acceptance

Each slice is complete only after automated tests **and** an explicitly
recorded live test for that provider; mock results do not prove provider
compatibility.

1. Define provider/account identity, mailbox operations, error results,
   connection configuration and transport behavior. Test mixed providers,
   identical addresses/UIDs, UIDVALIDITY changes, license limits, review
   routing, partial failures and existing Gmail behavior.
2. Add secure IMAP setup and connection tests for TLS verification, timeouts,
   app passwords, alternative usernames, bad credentials, failed switches,
   secrets redaction and non-destructive reconnect/removal. Test UNSEEN/PEEK,
   explicit flag changes, MIME bodies and real attachments using fixtures.
3. Live-test Fastmail and iCloud independently, then a separately identified
   generic IMAP host. Verify setup, unread fetch, classification, attachment
   handling, correct read/KEEP behavior, reprocessing, review, reconnect and
   failure reporting. Use consented, disposable test messages; report host,
   platform and provider plan without publishing private mailbox data.
4. Live-test Bridge offline/start/restart, user-selected port and TLS mode,
   certificate trust/change, Bridge credential and flag/attachment behavior.
   Never assume ordinary public CA validation works for its local certificate.
5. Test MSAL browser sign-in, user cancellation/denial, OAuth IMAP and token
   refresh with personal Outlook.com. Define protected cache ownership and
   cross-process locking, including token rotation, failed persistence and
   confirmed revocation, per
   [CR-20261220-04-provider-credential-store.md](CR-20261220-04-provider-credential-store.md).
   Complete live consent and reconnection tests before calling Outlook supported.
6. Exercise mixed Gmail/non-Gmail operation, polling/manual/Telegram overlap,
   startup and shutdown, account removal and wipe, profile upgrade/rollback,
   account limits, existing Gmail in-process and MCP flows, and actual release
   packaging. A failure in one account must be visible and not prevent other
   accounts from being attempted. Document provider-specific setup, paid-plan
   prerequisites, troubleshooting, compatibility and known limitations.

Run focused automated regressions for each slice and the relevant existing
Gmail, credential, license, MCP and packaging suites before release. Record
the commands and results, including untested providers or platforms.

## Willingness-to-pay validation and decisions

Recruit consenting pilot users from the target providers without requiring
Gmail. Track, with consent and without message contents or credentials:
provider, setup attempted/completed, successful first scan, repeat use,
support friction, quoted price, and actual paid conversion or explicit
purchase commitment. Specify cohort size, duration, proposed price and a
success threshold **before** interpreting results; do not invent conversion
numbers. Existing Trial/Pro licensing must remain intact; actual payment
collection, price changes, telemetry and outreach require separate approval.

The owner selected generic IMAP and personal Outlook, with provider-aware MCP,
for implementation. Before launch, decide:

1. What is the actual Gmail cost and its source, and what spending is approved
   for test accounts, registration, distribution and payments?
2. What price, pilot size, duration and paid-conversion threshold count as
   willingness-to-pay validation?

The owner subsequently authorized implementation for generic IMAP and
personal Outlook, with provider-aware MCP. This does not authorize purchases
or access to live accounts without consent.
