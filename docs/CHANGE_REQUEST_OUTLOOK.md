# Change Request: Outlook Support

Status: deferred until after the initial Gmail release.

Start with personal Outlook.com accounts and browser OAuth using MSAL. Preserve
Gmail support and the existing credential store. Add a provider-aware account
model and mailbox adapter supporting unread fetch, read/unread changes, and
attachments. Prefer polling initially; evaluate OAuth IMAP against Microsoft
Graph before implementation. Define work/school tenant consent and shared
mailboxes as a separate phase.

Credential storage should follow the
[provider-agnostic credential store request](CHANGE_REQUEST_PROVIDER_CREDENTIAL_STORE.md).
