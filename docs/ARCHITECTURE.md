# MailTiday Architecture

Overview of MailTiday and its currently supported Gmail flows. Internal `gmail`
modules and legacy data/vault identifiers are retained for compatibility.
For the MCP transport details see
[ARCHITECTURE_MCP.md](ARCHITECTURE_MCP.md).

## Principle: the mailbox is the single source of truth

The agent keeps no record of which emails it handled. Every run processes all `UNSEEN` mail in `INBOX`.
Marking an email NEW (unread) again makes the agent treat it as new and redo it. The review queue is only a log
of past decisions for the user to browse and correct; it never decides what to process.

## Category policy source

`secret/categories.yaml` is the sole category/action catalog. Production reads its
generated plaintext `config/categories.yaml`; authoring YAML is a logged source-only
bootstrap fallback. Compiled releases authenticate the full resource set against
its installed Ed25519-signed manifest before loading it. Resource installation
and startup check SHA-256 hashes; no prompt encryption key is needed.
`CategoryConfig` validates policy at load/build time. `force_read` bypasses read
heuristics and learned KEEP actions; `force_keep` and `never_read` enforce KEEP.
Overlapping or unknown override entries are rejected. No category name is a special
action exception in Python. The current YAML forces MARKETING to READ; removing that
entry restores the normal read guards.

Paid merchant confirmations belong to FINANCE_TRANSACTION, the only category that
generates estimated expense records (internally called receipts). These are not
merchant-issued receipts; extracted details and totals require customer review.
Unpaid/unproven order confirmations and returns/refunds stay KEEP, preventing
empty records and refunds being counted as new spending. Government health and
identity-credit categories are explicitly defined and protected in the YAML.
Routine statements, shipments and subscription updates are separated from bills,
delivery exceptions and expiration/deactivation notices requiring action.

## Components

### Learning persistence

All learning persistence is owned by
[`MemoryStore`](../learning/memory_store.py). Existing rule, sender, pattern,
and prompt-learner interfaces delegate to it; the cache-management facade
exposes current committed records for statistics, export, and clearing.
The duplicate sender store formerly inside `gmail_agent.py` now uses the shared
sender adapter rather than maintaining another JSON file.

The shared runtime path resolver selects
`<data-root>/learning/memory.db`. One versioned SQLite schema stores records
indexed by `(account_id, kind, record_id)` with JSON object payloads for existing
matching fields. `BEGIN IMMEDIATE` serializes read/modify/write transactions;
WAL mode permits concurrent readers. Connections are short-lived and owned
only by MemoryStore. Explicit account scopes are isolated; current compatibility
callers continue using the shared `profile` scope.

Rules, correction feedback, sender observations, extraction patterns, domain
observations, learned templates, and counters are separate logical record groups.
User corrections do not become model observations, and model observations do not
automatically create approved user rules. Repeated feedback for the same source
email does not add another confirmation. Learned templates persist as database
records, separate from the signed packaged prompt resources.

New database/backup files are created with owner-only permissions on POSIX.
Use the SQLite backup API through `MemoryStore.backup()` for consistent copies.
The database contains no license state, credential vault, or trial HMAC secret.
Invalid storage/schema errors propagate explicitly; there is no silent empty
replacement. Before the first production release, legacy learning files are
ignored and left intact, with no legacy import path.

```mermaid
flowchart TD
    subgraph Entry["Entry points"]
        TG[telegram_agent.py<br/>/review, /recent, category picker]
        MO[master_orchestrator.py]
    end

    subgraph Transport["Gmail transport (GMAIL_AGENT_TRANSPORT)"]
        IMAP[GmailIMAPClient<br/>INBOX, UNSEEN only]
        MCP[McpGmailClient]
        SRV[mcp_servers/gmail_server.py]
        MCP --> SRV --> IMAP
    end

    subgraph Mgr["gmail/account_manager.py"]
        GAM[GmailAccountManager<br/>process_pending_emails]
        VIEW[_SingleAccountView<br/>fetch_all_unread]
        GAM --> VIEW
    end

    subgraph Pipe["UnifiedGmailAPI / GmailPipeline"]
        F[fetch<br/>sort newest, cap] --> C[classify<br/>rules, LLM, promo guard, never-read policy]
        C --> D[download] --> G[generate<br/>guardrails, expenses] --> COL[collect results]
    end

    RQ[(ReviewQueue<br/>review_queue.json<br/>decision log)]
    RS[(Rule store / bank templates<br/>categories scope)]
    LLM[LLM client]

    MO --> GAM
    TG -->|run / IDLE callback| GAM
    GAM --> Pipe
    VIEW -->|fetch unread| IMAP
    C --> LLM
    C --> RS
    COL -->|processed_emails| GAM
    GAM -->|record_decisions| RQ
    TG -->|confirm / correct| RQ
    RQ -->|correction creates rule| RS
```

| Component | File | Role |
|---|---|---|
| Account manager | `gmail/account_manager.py` | Runs the pipeline per account and writes the decision log |
| Fetch / classify / download / generate / collect | `gmail/*.py` | Pipeline steps (`GmailPipeline`) |
| IMAP client | `gmail/imap_client.py` | Searches `UNSEEN` in `INBOX` only |
| Review queue | `gmail/review_queue.py` | Decision log of every processed email; uncertain ones are pending |
| Telegram bot | `telegram_agent.py` | `/review`, `/recent` and the category picker |

## Flow 1: normal processing run

```mermaid
sequenceDiagram
    participant M as GmailAccountManager
    participant V as _SingleAccountView
    participant I as IMAP client
    participant P as Pipeline
    participant RQ as ReviewQueue
    M->>V: orchestrator.run(max_results)
    V->>I: fetch_all_unread() (UNSEEN, INBOX)
    I-->>V: unread messages
    V-->>P: all unread messages
    P->>P: fetch (sort, cap) > classify > download > generate > collect
    P-->>M: processed_emails
    M->>RQ: record_decisions(account, processed_emails)
```

## Flow 2: fixing a wrong category

1. The user opens `/recent` (any processed email) or `/review` (uncertain ones) in Telegram.
2. Picking a category calls `ReviewQueue.resolve_with_result`, which creates a rule when the category changed.
   MARKETING always uses READ, regardless of sender, subject or confidence, including older
   MARKETING/KEEP rules. This explicit policy also reads important mail if misclassified as MARKETING.
   Other protected senders, categories or sensitive subjects still learn the chosen category,
   but the rule uses KEEP instead of READ. Telegram explains that the correction was learned and the email
   stays unread; safety protection must not discard a human category correction.
3. The user marks the email NEW in the mailbox. The next run sees it as unread, classifies it with the new rule,
   and applies the new action.

The classifier passes decoded headers and the extracted, normalized body to the preprocessor. Those inputs
take precedence over the original MIME message so saved rules and later scans use the same subject/body text.

An email the agent left unread (KEEP) stays unread, so it is reprocessed on every run until the user reads it.

## End-to-end sequence

```mermaid
sequenceDiagram
    actor U as User
    participant TG as Telegram bot
    participant M as GmailAccountManager
    participant I as IMAP (INBOX)
    participant L as LLM
    participant RQ as ReviewQueue
    participant RS as Rule store

    M->>I: UNSEEN search
    I-->>M: email 42
    M->>L: classify 42
    L-->>M: wrong category, action READ
    M->>I: mark 42 read
    M->>RQ: record_decisions(42)

    U->>TG: /recent, pick the right category
    TG->>RQ: resolve_with_result(42, category)
    RQ->>RS: create rule from correction

    U->>I: mark 42 NEW (unread)
    M->>I: UNSEEN search
    I-->>M: email 42
    M->>RS: rule matches, no LLM call
    M->>I: apply the corrected action
    M->>RQ: record_decisions(42)
```

## Multiple accounts

Each account is processed separately. No local state is keyed by IMAP UID, so UID collisions between accounts
cannot cause a skip.
