# Email Processing Pipeline – Technical Design Document

Status: describes the current implementation, not a proposal for a new rules
engine. Last reviewed: 2026-12-31. For the earlier consolidation request, see
[CR-20261226-02](CR-20261226-02-email-processing-stack.md); where that request
describes intended ML behavior, the implementation below is authoritative.

## Goals and boundaries

Classify incoming mail, aim to keep protected or uncertain mail unread, optionally
generate estimated expense records, and let users correct classifications. User
corrections should reduce repeated model calls without allowing a learned rule
to bypass read or expense-approval safeguards. The pipeline is orchestrated by
[`GmailPipeline`](../gmail/graph.py); provider setup, licensing and Telegram
transport are outside this document.

```mermaid
flowchart TD
  F[Fetch and claim] --> C[Preprocess and classify]
  C --> M{Municipal rule}
  M -- no --> U{User rule, unless DMARC failed}
  U -- no --> G{Government rule}
  G -- no --> ML{Eligible public ML}
  ML -- active eligible prediction --> S[Category and safety checks]
  ML -- abstain or shadow --> L[LLM classification]
  L --> S
  M -- match --> S
  U -- match --> S
  G -- match --> S
  S --> D[Download attachments]
  D --> E[Expense generation and approval gate]
  E --> P[Process receipts]
  P --> A[Act: read or keep, with safety checks]
  A --> K[Keep and collect results]
  K --> R[Review and correction]
  R -- changed category --> UR[Build or update user rule]
  UR -. later email .-> U
```

## Pipeline and data flow

The ordered graph is **fetch → classify → download → generate → process → act
→ keep → collect**. Each node merges its output into the shared state; an
uncaught node exception propagates to the caller. See
[`gmail/graph.py`](../gmail/graph.py) and [`gmail/state.py`](../gmail/state.py).

| Stage | Responsibility |
| --- | --- |
| Fetch | Fetch normally unread mail, filter/claim via the processed tracker when an account is available, sort newest first and cap the batch. Explicit recent reprocessing can include read mail. [`fetch.py`](../gmail/fetch.py) |
| Classify | Extract and preprocess sender, subject and body; apply the routing below and produce category, action, confidence, reason and optional expense fields. [`classify.py`](../gmail/classify.py) |
| Download | Download applicable attachments. [`download.py`](../gmail/download.py) |
| Generate | Apply the expense gate and generate an estimated expense record where permitted. Failed generation is kept for review. [`generate.py`](../gmail/generate.py), [`generate_gate.py`](../gmail/generate_gate.py) |
| Process | Send receipt paths to the configured expense processor. [`process.py`](../gmail/process.py) |
| Act | Recheck read safety and generation state before mailbox changes; learn sender observations after eligible reads. [`action.py`](../gmail/action.py) |
| Keep / collect | Count kept messages and aggregate results. [`keep.py`](../gmail/keep.py), [`collect.py`](../gmail/collect.py) |

## Classification routing

1. A hardcoded municipal collection rule can classify as government/keep.
2. User-taught rules are matched, except when an explicit DMARC failure is
   present. A hit bypasses classification by ML and the LLM.
3. A government-sender rule can classify as government/keep. User rules are
   checked before this rule, but final safety checks still apply.
4. The bundled public ML classifier is evaluated if the mail is eligible.
   The embedding model is attempted first, with the legacy public model as a
   load fallback. ML abstains on explicit DMARC failure or protected mail.
   It validates the result against configured categories and a 0.90 confidence
   threshold. `GMAIL_ML_CATEGORIES` is an explicit category allowlist; empty
   means shadow mode. Generate categories cannot become active ML decisions.
5. Otherwise the LLM classifies. Category normalization and deterministic
   classification guards apply to the ML/LLM path. Generate categories may
   require an additional LLM extraction call. A user-rule hit can also use
   local text extraction for generate fields.
6. Final read policy runs on **every** result, including early rule hits, and
   is checked again by the action stage. Category policy, sensitive senders,
   subjects and confidence can prevent a read, with the important force-read
   exception below. Expense generation has its own approval and validation gate.

**Safety limitation:** The current `force_read` category override returns before
sender, subject and confidence protections in `evaluate_read()` and can also
change the action to read in `enforce_read_policy()`. The checked-in policy
currently force-reads `MARKETING`. A mistaken rule or classification in such a
category can therefore bypass those protections; final safety is not an
unconditional guarantee. Review forced-read categories and test this precedence
before relying on the pipeline for sensitive mail. User-rule hits also default
to confidence 1.0 when the match confidence is a non-numeric label; that value
is not a calibrated probability.

See [`classify.py`](../gmail/classify.py), [`ml_classifier.py`](../gmail/ml_classifier.py),
[`safety.py`](../gmail/safety.py), [`classification_guard.py`](../gmail/classification_guard.py)
and [`config/categories.yaml`](../config/categories.yaml). The generic
[`rule_engine.py`](../gmail/rule_engine.py) implements ordered first-match
rules, but the live user-rule matcher is a separate scoring implementation;
do not assume all hardcoded or learned rules run through that generic engine.

## User-rule lifecycle

The review queue creates a rule when the user changes a category, not merely
when they confirm the current category. The category policy supplies the
default action, subject to protected-message restrictions. The builder stores
the normalized sender and optional alias, a subject regex with numbers
generalized, subject tokens, selected body keywords, category, action, usage
metadata and an audit hash. Similar corrections merge into an existing rule;
feedback for the same source email is deduplicated. See
[`review_queue.py`](../gmail/review_queue.py), [`rule_builder.py`](../learning/rule_builder.py)
and [`user_rule_store.py`](../learning/user_rule_store.py).

Matching scores sender, subject and body evidence and selects the best score,
breaking ties by last update. A different sender at the same non-generic base
domain may match with stronger content evidence. After sufficient consistent
specific rules, a sender-wide rule can be suggested, but `auto_promoted`
suggestions remain **inactive**. Actual matching details are defined in the
store, not in the generic engine.

The explicit DMARC-failure check is not proof of sender authenticity when no
failure is reported. Rule matching is heuristic: sender reuse, changed content,
over-generalization, and evolving category policy can cause mistakes. Rules
are useful for predictable, repeated mail and reduce LLM calls, but are not a
replacement for safety gates, review, logging or evaluation. In particular,
force-read precedence and full confidence on user-rule hits need attention.
Monitor rule hits and user corrections; prefer specific rules, and inspect
unusual outcomes.

## Storage, scope and security

Learning records share `<data-root>/learning/memory.db`, accessed through
[`MemoryStore`](../learning/memory_store.py). The data root uses
`GMAIL_AGENT_DATA_DIR`, then `AGENT_DATA_DIR`, then `~/.gmail_agent`.
Rows are scoped by `account_id`, record kind and ID; current compatibility
callers use the shared `profile` scope, not necessarily one scope per mailbox.
Rules, stats and correction feedback are separate from sender observations,
patterns, templates and other learning records. Transactions serialize writes;
SQLite backup includes committed WAL data. Backups contain **all** scopes and
learning kinds, not only rules. They may contain sensitive matching terms and
must be protected like the original database.

## User-rule maintenance

Run the utility from the source checkout with its Python environment. Stop the
agent first to avoid concurrent decisions and newly learned rules during
maintenance. The utility does not load the application's configuration file:
use the same exported data-directory environment as the agent, or pass its
actual data root with `--data-dir`. Check the printed database path and scope
before proceeding. The examples below use `.venv/bin/python`.

```sh
# List rules and their IDs; no changes.
.venv/bin/python scripts/user_rules.py --data-dir /path/to/data list

# Preview and then create a backup at the default location.
.venv/bin/python scripts/user_rules.py --data-dir /path/to/data backup
.venv/bin/python scripts/user_rules.py --data-dir /path/to/data backup --execute

# Preview and then update one rule's outcome. If category changes and action
# is omitted, its configured default action is used.
.venv/bin/python scripts/user_rules.py --data-dir /path/to/data update RULE_ID --category GOVERNMENT
.venv/bin/python scripts/user_rules.py --data-dir /path/to/data update RULE_ID --category GOVERNMENT --execute

# Preview and then clear rules, rule statistics and feedback in this scope.
.venv/bin/python scripts/user_rules.py --data-dir /path/to/data clear
.venv/bin/python scripts/user_rules.py --data-dir /path/to/data clear --execute

# Preview and then restore this scope's rules from the same default backup.
.venv/bin/python scripts/user_rules.py --data-dir /path/to/data restore
.venv/bin/python scripts/user_rules.py --data-dir /path/to/data restore --execute
```

`update` also accepts `--action READ|KEEP|GENERATE`; category overrides and
generation policy are validated. Final safety policy can still prevent a
read, except where force-read takes precedence as described above. Updating an
inactive suggestion does not activate it. A changed rule
invalidates sender-wide suggestions for that sender. `--account SCOPE` selects
an explicit scope; the default is `profile`. `--execute` may be placed before
or after the subcommand; `--excecute` is accepted as a compatibility spelling.
Without it, even backup is a preview and creates no backup. Backup and restore
default to `<data-root>/learning/memory-backup.db`; an optional positional path
selects a different file. Restore's full-database safety backup defaults to
`<data-root>/learning/memory-before-restore.db`, or can be specified with
`--safety-backup`. The database must already exist. Each backup destination
must be new and its parent must exist; existing backups are never overwritten.
Each invocation reads current data again; an earlier dry run is not a locked
snapshot for a later execution. The update transaction rejects a rule changed
between the execute invocation's read and its write. Restore reads the three
record groups from one backup snapshot, requires a new full-database safety
backup on execution, and commits the selected scope's three groups atomically.
An empty rule set is rejected unless `--allow-empty` is provided. If restore
fails after safety backup creation, the safety backup remains available.
`clear` leaves other kinds, other scopes, hardcoded safety rules, review
history and ML models intact. It does not reprocess already handled messages.
Restore similarly replaces only these three kinds in the selected scope, not
the whole learning database. Restart the agent after maintenance.

## Validation and operational checks

- Run `tests/test_user_rules_cli.py` for dry-run behavior, scoped updates,
   clearing and restoration, validation, read-only access and consistent backup.
- Run classification, user-rule, safety and memory tests when changing routing
  or safeguards. Check `classification_routing`, match reasons and ML trace
  logs without exposing message content in shared logs.
- Validate end-to-end mailbox actions, review and expense approvals using a
  disposable test account before release; unit tests do not prove live provider
  behavior or classification accuracy.