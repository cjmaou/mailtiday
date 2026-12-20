# MailTiday Licensing

This is technical documentation, not an EULA. Seller-approved commercial terms
and support scope must be supplied before sale.

## Trial

The full-featured Trial starts on first application launch and expires after 30
elapsed UTC days. It has no mailbox or daily email caps. After expiry, mail
processing stops; configuration, user data and license installation remain
available. Pro does not require the trial keyring.

Trial state lives in `~/.mailtiday/trials`, with a device-associated key in the
user's protected keyring. Reinstalling the app or using another profile does
not restart the trial while that state remains. Missing or damaged established
state blocks the trial instead of starting another. A keyring unlock may be
required. Offline state cannot reliably prevent resets when all copies are
deleted or the machine identity changes.

## Perpetual Pro

Pro is a signed, non-device-bound license. It allows perpetual use of eligible
builds, including after update coverage ends. `updates_until` covers build
dates; `major_versions` selects compatible major versions. Neither field limits
how long an eligible build can run. A later ineligible build requires extended
coverage or an eligible earlier build.

Initial purchase includes 12 months of updates and technical support. Updates
and support may be extended separately; neither renewal is required to keep
using an eligible build. Retain old installers for customers.

Save a purchased license using `mailtiday --install-license /path/to/pro.lic`.
The default location is `~/.gmail_agent/pro.lic`; `GMAIL_AGENT_DATA_DIR` and
`GMAIL_LICENSE_FILE` provide existing overrides.

## Issuance

The seller tool is not included in customer releases. Keep the existing private
key outside the distribution and securely backed up. Do not initialize a new
key for an existing deployment.

```sh
python scripts/license_tool.py issue --email buyer@example.com --months 12
python scripts/license_tool.py verify /path/to/license.lic
```

`--months` controls update coverage, not subscription duration. Advance the
application build date for each public build. See [RELEASES.md](RELEASES.md)
for signed resource bundles and release procedures.
