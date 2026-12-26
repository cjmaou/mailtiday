# Change Request: Category Consolidation

Status: proposed. This request defines the target category model for email
classification and the migration of legacy categories.

## Goal

Consolidate the classification catalog into a smaller set of practical,
mutually distinguishable categories. Preserve important finance, security,
travel, work, government and healthcare distinctions while reducing overlap
between low-value and less common categories.

## Scope

This change applies to:

- Category definitions and display names.
- Legacy-category merge rules.
- Classification prompts and keyword/rule guidance.
- Category configuration validation and tests.
- Existing processed and learned data that contains legacy category names.

This change does not introduce new mailbox actions, message deletion,
provider behavior or UI permissions.

## Target categories

| New category | Legacy categories merged into this category | What belongs in this category |
| --- | --- | --- |
| `FINANCE_EXPENSE` | — | Completed payments and receipts. |
| `FINANCE_BILL` | — | Money that is still owed. |
| `FINANCE_ALERT` | `FINANCE_STATEMENT`, `FINANCE_INCOME`, `FINANCE_INVESTMENT` | Other account and money activity. |
| `FINANCE_TAX` | — | Tax matters. |
| `URGENT_ACTION_REQUIRED` | — | Actions that must be taken promptly to prevent loss or escalation. |
| `ACCOUNT_SECURITY` | `IDENTITY_CREDIT` | Security, fraud, identity and credit matters. |
| `ORDER_CONFIRMATION` | `SHIPPING_UPDATE`, `RETURNS_REFUNDS` | Unpaid order confirmations, delivery updates and returns. |
| `TRAVEL_BOOKING` | `TRAVEL_STATUS` | Reservations and trip information. |
| `PERSONAL` | — | Email from people known to the user. |
| `PERSONAL_ADMIN` | `LIBRARY_ACCOUNT`, `HOME_SERVICES`, `REFERENCE_ARCHIVE`, `OTHER` | Known administrative mail such as library notices, home services and reference documents. |
| `WORK_IMPORTANT` | `WORK_NOTIFICATION` | Information about the user's current job. |
| `JOB` | — | Interviews, offers and recruiter communications. |
| `JOB_SEARCH` | — | Suggested openings and job-search opportunities. |
| `GOVERNMENT` | `GOVERNMENT_HEALTH`, `GOVERNMENT_LEGAL` | Other government mail. |
| `HEALTHCARE` | — | Medical care and healthcare matters. |
| `SOFTWARE_SUBSCRIPTIONS` | `STREAMING_SUBSCRIPTIONS`, `CLOUD_POLICY` | Routine service and policy notices. |
| `MARKETING` | `SPAM_LOW_VALUE`, `NEWS_DIGESTS`, `SOCIAL_MEDIA` | Promotions and low-priority marketing mail. |
| `NEEDS_REVIEW` | Unknown or unrecognized category names | Unknown category names and unclear emails that require human review. |

## Merge and compatibility requirements

- Treat each legacy category in the table as an input alias for the corresponding
  target category.
- `LIBRARY_ACCOUNT`, `HOME_SERVICES` and `REFERENCE_ARCHIVE` normalize to
  `PERSONAL_ADMIN`.
- Legacy `OTHER` is a compatibility alias only and must not remain in new
  classifications. Ambiguous legacy `OTHER` records may normalize to
  `NEEDS_REVIEW` unless their content can be verified as known administrative
  mail; historically recognizable library, home-service or reference documents
  normalize to `PERSONAL_ADMIN`.
- Store the normalized target category for new classifications.
- Normalize legacy names when reading existing configuration, prompts, reviews,
  summaries, state, learning records or test fixtures.
- Do not silently drop or create duplicate categories during normalization.
- Preserve the original category only when historical audit data requires it;
  otherwise, use the target category consistently.
- Update classification guidance and examples so that each legacy meaning has
  an explicit destination. Avoid category descriptions that overlap with the
  target category's boundaries.

## Classification boundaries

- `FINANCE_EXPENSE` means a completed payment or receipt; `FINANCE_BILL` means
  a balance or obligation that is still due.
- `FINANCE_ALERT` covers account activity that does not fit a completed
  expense, bill, tax or explicitly named finance category.
- `ACCOUNT_SECURITY` includes fraud, account takeover, identity and credit
  alerts. It takes precedence over a generic finance or government category
  when security action is the primary purpose.
- `ORDER_CONFIRMATION` includes order, shipping and return communications.
  A completed charge may belong under `FINANCE_EXPENSE` as well as be
  represented by an order record, without classifying the original email into
  both if the system supports only one category.
- `PERSONAL_ADMIN` is for recognized, recurring administrative mail, including
  libraries, home services and reference documents. It must not become a
  catch-all for uncertain emails.
- `NEEDS_REVIEW` is for unknown category names and unclear or insufficient
  evidence. These emails must always remain unread and set `needs_review=True`.
  `NEEDS_REVIEW` must override normal category actions, including keep, read or
  delete policies.
- `MARKETING` is for promotions and low-priority mail, not service-critical,
  security, medical, government or account-action messages.

## Implementation changes

- Replace legacy category names in authoritative category configuration and
  prompt/compiler inputs.
- Add `PERSONAL_ADMIN` and `NEEDS_REVIEW` to category configuration and remove
  `OTHER` from the supported target category list.
- Add or update normalization logic in the category utilities and loaders.
- Unknown model/category output must normalize to `NEEDS_REVIEW`, never to a
  silent fallback category. Insufficient evidence must produce `NEEDS_REVIEW`
  rather than guessing.
- `NEEDS_REVIEW` processing must preserve unread status and set
  `needs_review=True` on every code path, including MCP, local classification,
  review queues, replay and learning updates.
- Update category keyword rules, few-shot examples and prompt text to match the
  target list.
- Add migration or compatibility coverage for every alias in this request.
- Update tests and documentation that assert category counts or exact category
  names.
- Rebuild signed resource bundles only after the underlying category resources
  and release tooling have been updated and validated.

## Acceptance criteria

- The supported target category list matches the table exactly and contains no
  `OTHER` category.
- Every legacy category listed in this request resolves to its target category.
- Unknown category names normalize to `NEEDS_REVIEW` instead of a silently
  chosen fallback category.
- New classifications never emit `OTHER` or any legacy category name.
- Library, home-service and reference-document mail can be classified as
  `PERSONAL_ADMIN` rather than an unknown category.
- Every `NEEDS_REVIEW` email remains unread and has `needs_review=True` in the
  classification result and persisted/replayed state.
- Existing data remains readable after normalization, with no loss or deletion.
- Classification tests cover direct target categories and all merge aliases.
- Prompt, configuration and UI category counts remain consistent.
- Existing signed bundles remain unchanged until this category change is
  explicitly incorporated into a new build and resource signature process.

## Validation

Run the relevant category, prompt, resource, migration and regression tests.
Confirm source and packaged prompts expose the target category set and that
resource integrity checks accept the rebuilt bundle.