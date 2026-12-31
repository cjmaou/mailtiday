# Change Request: Email Processing Stack Consolidation

For the current implementation, including public-ML routing and user-rule
maintenance, see [DESIGN_EMAIL_PROCESSING_PIPELINE.md](DESIGN_EMAIL_PROCESSING_PIPELINE.md).
The ML section below records the earlier request and is not the current design.

Status: implementation with stand-in validation complete; live test-mailbox
validation remains required before release.

## Goal

Consolidate the email-processing modules into one deterministic, auditable
pipeline, while retaining the existing Gmail/provider, licensing, memory,
Telegram and expense workflows.

## Processing stack

| Step | Responsibility | Primary modules |
| --- | --- | --- |
| 1. Fetch | Read unread mail | `gmail/gmail_api.py`, `gmail/gmail_agent.py` |
| 2. Preprocess | Extract headers/body and detect forwards | `gmail/preprocessor.py` |
| 3. Municipal rule | Keep government collection notices | `gmail/classification_guard.py` |
| 4. User rules | Match sender, subject and body | `learning/user_rule_store.py`, `gmail/rule_engine.py` |
| 5. Government rule | Keep messages from government senders | `gmail/safety.py` |
| 6. LLM | Classify and, when applicable, extract expense fields | `gmail/classify.py` |
| 7. LLM guards | Correct finance, guard promotions and enforce read safety | `gmail/classification_guard.py`, `gmail/promo_guard.py`, `gmail/safety.py` |
| 8. Final safety | Apply read policy to every result | `gmail/safety.py` |
| 9. Expense gate | Require first approval; later allow only passing checks | `gmail/generate_gate.py`, `gmail/expense_approval.py` |
| 10. Act | Mark read, keep or write expense | `gmail/action.py` (single action owner) |
| 11. Review | Correct category and approve/reject expenses | `telegram_agent.py`, `gmail/expense_approval.py` |

A match at steps 3, 4 or 5 bypasses the LLM but must still pass steps 8 and 9.

Supporting modules include `gmail/rule_engine.py` for municipal, finance and
promotion rules, `utils/secrets_vault.py` for credentials, and
`utils/telegram_pairing.py` for Telegram setup.

## Uploaded-code integration

The uploaded package is an integration candidate, not a verified release.
Merge these modules into their existing paths:

- Replace `gmail/classification_guard.py`, `gmail/classify.py`,
  `gmail/gmail_agent.py`, `gmail/process.py`, `gmail/promo_guard.py`,
  `learning/user_rule_store.py` and `learning/memory_store.py` when the
  uploaded behavior is reviewed and passes tests.
- Replace `utils/secrets_vault.py` and `telegram_agent.py` only after
  credential, pairing and Telegram regression checks pass.
- Add `gmail/expense_approval.py`, `gmail/generate_gate.py`,
  `gmail/ml_classifier.py`, `gmail/rule_engine.py`,
  `utils/logging_setup.py` and `utils/telegram_pairing.py`.
- Preserve existing public APIs and import compatibility unless a migration
  patch explicitly updates every caller.
- Do not silently replace or discard existing code that has unrelated behavior
  not covered by the upload; review diffs against the current files first.

## ML shadow mode

Wire `gmail/ml_classifier.py` in after steps 5 and before step 6.

- Start in shadow mode only: record prediction and confidence, but do not allow
  it to choose or suppress the LLM result.
- Use user-confirmed corrections only as training examples.
- Abstain below the configured confidence and minimum-known-feature thresholds.
- Never let the ML classifier choose an action or change unread status.
- Keep account-scoped data; do not infer a cross-account default.

## Startup logging

Call `setup_logging()` at application startup before mailbox or Telegram
processing begins. Logging configuration must not expose email bodies,
credentials, OAuth tokens or full model prompts.

## TODO completion status

1. Completed: `process_emails` no longer marks mail read from sender-cache state
   alone; it fetches only and delegates actions to `gmail/action.py`.
2. Implemented: Review Queue correction/approval/rejection paths persist updates
   and Telegram review code verifies entries; final live end-to-end confirmation
   remains a release prerequisite.
3. Completed: explicit DMARC failure results block user-rule matches and route
   the message through normal classification and safety handling.
4. Completed: both Gmail API implementations delegate mark-read decisions to
   `EmailActionExecutor`, the sole mailbox action owner.
5. Completed: the preprocessor preserves `--` and ordinary separator text instead
   of truncating the body at it.
6. Completed: `processed_tracker.py` writes a flushed temporary file and atomically
   replaces the tracker, with temporary-file cleanup after failures.
7. Completed: confirmed Telegram corrections now add examples to the account-
   scoped shadow ML classifier; `learn_pattern` remains extraction-only and is
   not allowed to change read/category decisions.

## Safety invariants

- A rule match bypasses the LLM only; it must still run final read policy and
  expense approval gates.
- Unknown categories and unclear emails must use `NEEDS_REVIEW`, remain unread
  and set `needs_review=True`.
- No sender cache, ML shadow prediction or LLM result may mark a protected or
  uncertain email read.
- Expense records require review/approval according to the gate and audit rules.
- Temporary fetch, parse or persistence failures must not be reported as
  successful processing.

## Testing

Before release, add and run stand-in tests covering:

- The complete ordered stack and step-3/4/5 LLM bypass behavior.
- Final safety on rule-match and direct-classification paths.
- Expense gate approval and later automatic generation conditions.
- Telegram review approve/reject and persistence end to end.
- Sender cache without read-side effects.
- DMARC/fraud-resistant user-rule matching.
- Both Gmail API implementations using the same mark-read policy.
- Preprocessor handling of `--`, forwards and multipart bodies.
- Atomic processed-tracker saves, including interruption and corruption cases.
- ML shadow mode: predictions are logged but never acted upon.
- User-rule learning and `learn_pattern` correction persistence.
- Vault and Telegram pairing credential isolation and failure rollback.

## Live validation

The uploaded code has compile and stand-in coverage only. Release requires:

- A real test mailbox and disposable test account.
- Live fetch, classification, safety, expense and review tests.
- Confirmation of sender-cache, read, keep and unread behavior.
- No use of the production mailbox or real expense approvals during testing.

## Acceptance criteria

- The pipeline follows the documented step order and has no unguarded bypass.
- ML is active in shadow mode and cannot alter production decisions.
- Logging starts once and excludes sensitive data.
- All known open defects have passing automated tests or an approved, tracked
  exception.
- The live test-mailbox run completes without marking disputed, unknown or
  protected mail read.
- Existing Telegram, vault, Gmail, license and memory behavior has no regression.
- The release build is rebuilt and signed only after resource and code gates pass.
