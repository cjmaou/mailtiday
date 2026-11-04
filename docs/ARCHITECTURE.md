# Architecture

Overview of the Gmail agent and the main flows through it. For the MCP transport details see
[ARCHITECTURE_MCP.md](ARCHITECTURE_MCP.md).

## Components

```mermaid
flowchart TD
    subgraph Entry["Entry points"]
        TG[telegram_agent.py<br/>/review, category picker]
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
        TRK[(UnifiedTracker<br/>tracker_email.json<br/>account|uid -> state, seen)]
        GAM --> VIEW
    end

    subgraph Pipe["UnifiedGmailAPI / GmailPipeline"]
        F[fetch<br/>sort newest, cap] --> C[classify<br/>rules, LLM, never-read policy]
        C --> D[download] --> G[generate<br/>guardrails, expenses] --> COL[collect results]
    end

    RQ[(ReviewQueue<br/>review_queue.json)]
    RS[(Rule store / bank templates<br/>categories scope)]
    LLM[LLM client]

    MO --> GAM
    TG -->|run / IDLE callback| GAM
    GAM --> Pipe
    VIEW -->|fetch unread| IMAP
    VIEW <-->|reconcile| TRK
    C --> LLM
    C --> RS
    G -->|uncertain: enqueue| RQ
    COL -->|processed_emails| GAM
    GAM -->|record_results KEEP / READ| TRK
    TG -->|confirm / correct| RQ
    RQ -->|correction creates rule| RS
    TG -->|mark_reviewed| TRK
```

| Component | File | Role |
|---|---|---|
| Account manager | `gmail/account_manager.py` | Runs the pipeline per account; owns `UnifiedTracker` |
| Fetch / classify / download / generate / collect | `gmail/*.py` | Pipeline steps (`GmailPipeline`) |
| IMAP client | `gmail/imap_client.py` | Searches `UNSEEN` in `INBOX` only |
| Review queue | `gmail/review_queue.py` | Items the agent was unsure about; idempotent per (account, message id) |
| Telegram bot | `telegram_agent.py` | Review UI and category picker |
| Tracker | `~/.gmail_agent/cache/tracker_email.json` | Per-account state of handled emails |

## Tracker model

Keys are `<account_email>|<uid>` (IMAP UIDs collide across accounts). Each entry is
`{state, ts, seen}`. The legacy `{"emails": {id: timestamp}}` format still loads (state `done`, `seen` false).

| State | Set by | `seen` |
|---|---|---|
| `kept_unread` | agent action `KEEP` (uncertain, left unread) | false |
| `marked_read` | any other agent action | true |
| `reviewed` | user confirmed or corrected in Telegram | false |
| `done` | legacy entry | false |

`GMAIL_AGENT_SKIP_TRACKED` is no longer read.

## Flow 1: normal processing run

```mermaid
sequenceDiagram
    participant M as GmailAccountManager
    participant V as _SingleAccountView
    participant I as IMAP client
    participant T as UnifiedTracker
    participant P as Pipeline
    M->>V: orchestrator.run(max_results)
    V->>I: fetch_all_unread() (UNSEEN, INBOX)
    I-->>V: unread messages
    V->>T: reconcile(account, ids, complete)
    T-->>V: ids to process (new or seen=True)
    V-->>P: only those messages
    P->>P: fetch (sort, cap) > classify > download > generate > collect
    P-->>M: processed_emails
    M->>T: record_results(account, processed_emails)
```

`complete` is false when the list reached `GMAIL_MCP_FETCH_LIMIT` (default 200). A capped list cannot prove an
email is no longer unread, so no entries are flagged `seen`.

## Flow 2: unread email the agent was unsure about

1. First run: the email is classified, left unread (`KEEP`), recorded as `kept_unread`, and queued in `ReviewQueue`.
2. Later runs: it is still in `UNSEEN` and unchanged, so `reconcile` skips it. It is not re-sent to the LLM.
3. The user reviews it in Telegram (flow 4). It becomes `reviewed` and stays skipped.

## Flow 3: "mark unread to redo"

```mermaid
stateDiagram-v2
    [*] --> kept_unread: first run, KEEP
    [*] --> marked_read: first run, READ
    kept_unread --> marked_read: user or agent reads it<br/>(absent from UNSEEN, seen=True)
    marked_read --> marked_read: still read, nothing to do
    marked_read --> kept_unread: user marks unread<br/>REDO: reprocessed, KEEP
    marked_read --> marked_read: user marks unread<br/>REDO: reprocessed, READ
    kept_unread --> reviewed: Telegram confirm / correct
    reviewed --> marked_read: user reads it (seen=True)
```

To fix a wrong category the user reads the email, then marks it unread again. The next run finds `seen=True`
for an id that is back in `UNSEEN`, reprocesses it, and `record_results` resets `seen`.

## Flow 4: Telegram review

1. `/review` lists pending `ReviewQueue` items with a confirm button and a category picker.
2. Confirm calls `ReviewQueue.resolve`. Picking a category calls `resolve_with_result`, which may create a rule in
   the rule store when the category changed.
3. On success the bot calls `UnifiedTracker.mark_reviewed(message_id, scope=<queue entry's account_email>)`.
4. The entry stays out of future runs until the user does a read then unread redo.

## End-to-end sequence: wrong category fixed by the user

```mermaid
sequenceDiagram
    actor U as User
    participant TG as Telegram bot
    participant M as GmailAccountManager
    participant T as UnifiedTracker
    participant I as IMAP (INBOX)
    participant L as LLM
    participant RQ as ReviewQueue
    participant RS as Rule store

    Note over M,I: Run 1: new email, uncertain
    M->>I: UNSEEN search
    I-->>M: email 42
    M->>T: reconcile(acct, [42]) -> process 42
    M->>L: classify 42
    L-->>M: low confidence
    M->>RQ: enqueue(42, account_email)
    M->>T: record_results(KEEP) -> kept_unread, seen=False

    Note over M,T: Run 2: unchanged, skipped
    M->>I: UNSEEN search
    M->>T: reconcile(acct, [42]) -> nothing to process

    U->>TG: /review, pick the right category
    TG->>RQ: resolve_with_result(42, category)
    RQ->>RS: create rule from correction
    TG->>T: mark_reviewed(42, scope=acct) -> reviewed

    Note over U,M: Later: user spots a wrong result and redoes it
    U->>I: read email 42
    M->>I: UNSEEN search (42 absent)
    M->>T: reconcile(acct, []) -> 42 seen=True
    U->>I: mark 42 unread
    M->>I: UNSEEN search
    I-->>M: email 42
    M->>T: reconcile(acct, [42]) -> redo 42
    M->>RS: rule matches, no LLM call
    M->>T: record_results(READ) -> marked_read, seen=True
```

## Flow 5: two accounts with the same UID

Account A uid `7` and account B uid `7` are stored as `a@x.com|7` and `b@x.com|7`. `reconcile` only flags entries
of the account being processed, so one account's run never marks the other's emails as `seen`.
