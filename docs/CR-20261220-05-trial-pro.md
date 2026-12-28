# Change Request: Trial and Perpetual Pro Licensing

Status: implementation in progress. This request does not authorize key
rotation, deletion of customer data, or changes to independent issuer deployments.
The product has not yet been sold, so no customer-license migration is required.

## Review findings

These findings describe the draft reviewed before implementation; they are not
instructions for the new release model.

1. **High - build examples can be mistaken for accepting a Trial token.**
   The examples pass `trial.lic` to `--free-license`, but the
   [builder](../scripts/build_release.py) calls `load_free_license`, which
   requires a signed `edition: "free"` token. A signed `edition: "trial"`
   token is rejected regardless of its filename. Use `free.lic` in examples
   and explicitly identify the required edition.
2. **High - the 50-attempt limit is attributed to the wrong trial.** The
   current local 30-day Pro-feature trial has no Free daily cap. Existing
   device-bound signed trials have a signed daily limit of at most 50; capped
   Free has a separate 50-email daily limit. The current guide conflates these
   paths, which can lead to incorrect release decisions. See
   [LICENSING.md](LICENSING.md#free-trial-and-pro).
3. **Medium - Gmail setup guidance names the wrong command.** The guide says
   `--setup` configures Gmail app passwords, but it configures the vault.
   `--connect-gmail` selects browser OAuth by default and supports
   `--gmail-auth app_password`; update the customer instructions accordingly.
4. **Medium - resource-bundle issuance instructions were removed.** The
   guide requires a signed bundle but no longer shows how to create it with
   [build_resource_bundle.py](../scripts/build_resource_bundle.py), including
   the required `--edition`, `--version`, and `--output` options and the
   existing signing-key requirement. Restore an actionable trusted-issuer
   example without suggesting that private keys be copied to build machines.
5. **Low - a documentation link no longer resolves.**
   [LICENSING.md](LICENSING.md#offline-validation-and-device-use) links to the
   removed `prompt-resource-updates` heading in the release guide. Update the
   link or preserve a compatible anchor.
6. **High - the release guide describes the superseded annual subscription.**
   Its Pro expiration, common Trial/Pro expiry schema, and renewal requirements
   conflict with the new perpetual offer and the
   [current Pro contract](LICENSE_CONTRACT.md#entitlements). Correct the guide
   rather than implementing that superseded model.

## Requested outcome

- Sell **MailTiday Trial** (30 days, full Pro feature set) and
  **MailTiday Pro Perpetual** (paid license, buy once, use eligible versions
  perpetually). Pro is not a subscription, and no annual renewal is needed to
  keep using an eligible version with all Pro functionality.
- Include 12 months of software updates and 12 months of technical support
  with the initial Pro Perpetual purchase. Define the support scope and terms
  before sale.
- After update coverage ends, already eligible versions remain usable.
  Customers may purchase an update extension or support renewal separately;
  neither is required to continue using their eligible version.
- Do not offer a 365-day Pro SKU. The product has no per-token or per-request
  server cost: inference runs locally, there is no always-on licensing server,
  and support is already time-boxed separately. A 365-day license would create
  a forced renewal and reinstall event with no revenue or cost benefit, and it
  conflicts with the offline, local-first design. Keep the payload schema
  flexible so a term license can be issued later for enterprise pilots or a
  future hosted tier, but do not make it a customer-facing Pro SKU now.
- Consider an introductory US$79 price for Pro Perpetual followed by US$99
  after establishing demand. These prices are proposed, not a commitment or an
  automated price change; assess support costs, taxes, and market conditions
  before publishing.

## Trial and license coverage

- Start the full-feature Trial locally on first launch, without a license file.
  It ends after 30 elapsed UTC days; no daily or mailbox caps apply.
- Associate local trial state with the device to discourage repeated installs.
  This is an offline measure, not a guarantee against a user resetting all local
  state. Never include a device ID in a Pro license.
- After Trial expires, stop email processing but preserve configuration, data,
  and access to license installation. Eligible Pro bypasses trial-state errors.
- Pro licenses continue to cover the signed major versions and build dates
  through `updates_until`. Eligible builds remain usable after that date.