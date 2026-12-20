# Change Request: Browser Authentication

Status: partially implemented. Gmail is the initial-release provider; Outlook
is deferred.

## Initial release

- Installation connects Gmail using Google's browser OAuth flow without asking
  for a mailbox address, password or app password in the installer. The verified
  address is obtained from Google after browser consent.
- Store refresh credentials in the existing protected keyring automatically.
  Existing keyring credentials remain available as a fallback and are not deleted.
- An OS keyring may separately require the user to unlock protected storage.
- Cancellation, denied consent, and network failures must leave existing
  credentials unchanged and explain how to reconnect.

## Future Outlook release

- Use Microsoft browser OAuth and MSAL for Microsoft accounts, not for Google.
- Persist the MSAL token cache in protected storage and retain existing
  credentials in the keyring as a fallback. Never ship a client secret.
- Specify supported Microsoft account types, consent, refresh/reconnect
  behavior, and protected cache failure handling before implementation.
