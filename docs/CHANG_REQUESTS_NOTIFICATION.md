# Change Request: Update and End-of-Life Notifications

Status: implementation in progress; platform delivery still needs release
testing. No automatic download or installation.

- Check `https://www.cyzm.ca/mailagent/updates.json` in the background on
  first run, then every 29–31 days. Retry failed checks after one day.
- Do not send license, device, mailbox, or email data. Startup and processing
  never depend on the update server.
- Notify once per new version, and once per end-of-life major version.
  Keep undelivered notices pending. Explain when Pro update coverage may be
  required and that eligible versions keep working.
- Windows uses an interactive user-session scheduled task because services
  cannot display notifications in Session 0. Other platforms use their desktop
  notification tools; delivery errors are logged.
- Persist check timing and notification deduplication locally. A database is
  not necessary.

The publisher must publish the metadata endpoint and disclose automatic checks
in the download terms before distribution. The user selected download-term
acceptance rather than an in-app opt-in prompt; legal sufficiency has not been
established.

No license-revocation enforcement was found in the application checkout.
Independent issuer/server deployments and the EULA are outside this change and
have not been verified or altered. No customer-license migration is needed
before the first sale.
