# MailTiday: Where MCP Belongs

## Verdict on the proposed diagram

Adopt MCP at the **side-effect boundaries**, not at every pipeline step.

| Proposed | Recommendation | Why |
|---|---|---|
| `fetch → mcp://gmail/fetch_messages` | **MCP** | Gmail credentials move into their own process; the agent can no longer leak or misuse them |
| `download → mcp://gmail/get_attachments` | **MCP** | Same server |
| `unimportant / keep → mcp://gmail/mark_as_read, keep_unread` | **MCP** | Same server; narrow, idempotent tools |
| `generate / process → mcp://expense/*` | **MCP (phase 2)** | Receipt PDF + ledger are real side effects and a natural service |
| `classify → mcp://cache/evaluate_pattern` | **Keep in-process** | Pure function over data the agent already holds; an RPC adds a failure mode and no isolation. The cache is encrypted with the same key the agent holds, so moving it only moves the key |
| `collect → mcp://agent/aggregate_metrics` | **Keep in-process** | Calls itself over a process boundary |
| Master orchestrator routing | **Keep in-process** | MCP is a tool protocol, not a router |

Latency is *not* the objection: a stdio round trip measured 1.3 ms median (p95 1.9 ms) against 10-60 s per LLM
classification. The objections are: (1) `email.message.Message` objects are not JSON, so every node would need a
serialisation layer; (2) each hop adds a way to fail that has to be handled, tested and restarted; (3) there is no
isolation benefit when both sides hold the same data and key.

Corrections to the diagram: **"Gmail REST API"** does not match this project (IMAP + app passwords; the REST API needs
OAuth). **"Mutual TLS / Stdio"** are alternatives: mTLS applies to HTTP transports, stdio is a local pipe with no
network surface. Use stdio locally; use Streamable HTTP + auth only if a server moves to another machine.

## Proposed architecture

```
┌──────────────────────────────────────────────────────────────────────────────┐
│  AGENT PROCESS  (no mail credentials, no IMAP library)                       │
│                                                                              │
│  Telegram bot ──► MASTER ORCHESTRATOR (command registry) ── routes gmail/expenses/..│
│                                                                              │
│  GMAIL SUB-GRAPH  (nodes are plain functions; I/O goes through ports)        │
│   fetch ─► classify ─► route ─┬► generate ─► process                         │
│                               ├► unimportant / keep                          │
│                               └► collect                                     │
│   classify (all in-process):  user rules → government domain → pattern cache │
│                               → category normaliser ← LLM                    │
│                                                                              │
│  Ports: GmailClientPort   ExpensePort   (phase 2)   ReviewPort (phase 3)     │
└──────────────┬───────────────────────────────┬───────────────────┬───────────┘
               │ MCP / stdio                   │ MCP / stdio       │ MCP / stdio
       ┌───────▼────────┐             ┌────────▼───────┐   ┌───────▼────────┐
       │  gmail-mcp     │             │  expense-mcp   │   │  rules-mcp     │
       │  (built)       │             │  (phase 2)     │   │  (phase 3)     │
       │  IMAP + vault  │             │  PDF, ledger   │   │  user rules,   │
       │  IDLE          │             │                │   │  review queue  │
       └────────────────┘             └────────────────┘   └────────────────┘
```

### Design rules
1. **Graph nodes call tools deterministically; no LLM ever gets tool access.** Email content is untrusted input; an
   LLM with a `mark_as_read` tool is a prompt-injection target. The LLM only classifies text.
2. **Least privilege by construction.** `gmail-mcp` exposes 7 tools: `list_accounts, ping, fetch_unread,
   mark_as_read, mark_as_unread, get_attachment, wait_for_new_mail`. No delete, send, move, label or free-form search.
3. **Ports first.** The agent depends on `GmailClientPort` (`gmail/ports.py`); `GmailIMAPClient` and
   `McpGmailClient` both implement it. Transport is `GMAIL_AGENT_TRANSPORT=inprocess|mcp`; default stays in-process.
4. **Stdout is the protocol.** Servers log to stderr only; anything printed while importing project code is
   redirected to stderr.
5. **Errors are data.** Tools return `{"ok": false, "error": "<code>"}`; the SDK hides raw exceptions from clients.

### What is built (this slice)
- `mcp_servers/gmail_server.py` - the server (IMAP backend + fake backend for tests)
- `gmail/mcp_gmail_client.py` - sync facade `McpGmailClient`; messages come back as standard `EmailMessage`s with the
  same `id` header, so `get_header` / `get_email_body` / `has_attachment` and `fetch.py` work unchanged
- `gmail/client_factory.py`, `gmail/ports.py`; 4-line change in `gmail/account_manager.py`
- `tests/test_mcp_gmail.py` - 14 tests over a real stdio subprocess (incl. server crash and recovery)

### Migration plan
0. Ship the Gmail slice behind the flag; default off.
1. Run the same contract tests against both adapters; run MCP mode for a week on your real mailbox.
2. `expense-mcp`: `create_receipt`, `log_transaction`, `summary(period)`. Needs the expenses agent and `generate.py`.
3. `rules-mcp`: `list_pending_reviews`, `resolve_review`, `list_rules`, `delete_rule`. Makes one process the single
   writer of `user_rules.json` and lets Telegram (and Claude Desktop) share the same review queue.
4. Only if a server leaves the machine: Streamable HTTP + auth.

### Known limits / open items
- **Vault password.** The server unlocks the vault at startup; the prompt appears on the terminal (getpass uses the
  tty). Headless runs (systemd) need a non-interactive unlock; needs `utils/secrets_vault.py` to design.
- **Server start time.** The project's `gmail/__init__.py` imports the whole agent, so the server loads the whole agent stack
  too. Making that package lazy (or moving `imap_client` out) would slim it.
- **IDLE vs fetch share one IMAP connection** (imaplib is not thread-safe), so a fetch can wait up to one idle window
  (default 10 s). A dedicated IDLE connection would remove that.
- **Attachments travel as base64 JSON** (15 MB cap). Fine for receipts; use a shared temp dir for larger files.
- `fetch_unread` returns the newest 200 by default (`GMAIL_MCP_FETCH_LIMIT`); mailboxes with thousands of unread
  mails no longer ship all of them across the boundary.

## Python versions

MCP mode (`mcp>=2,<3`) needs **Python 3.10+**. The in-process transport does not
import `mcp`, but that does not certify the whole application on Python 3.9.
The current resolved environment has pandas 3.1.1 and pydantic-settings 2.16.2
requiring Python 3.11+, and python-telegram-bot 22.8 requiring 3.10+.
The requirements allow selecting older releases, but a separate pinned,
Python-3.9-tested dependency stack would be needed to claim support. No Python 3.9
interpreter was available for runtime verification.

Keep MCP under the maintenance decision: removing it alone does not make the
current stack 3.9-compatible. Native release builds use Python 3.12 and bundle
the runtime; customers need no separately installed Python. The build script
also uses `hashlib.file_digest`, an API added in Python 3.11.

## Why the LangGraph StateGraph was removed

Both graphs were purely linear or a flat command dispatch:

- `gmail/graph.py`: fetch -> classify -> download -> generate -> process -> unimportant -> keep -> collect, no
  branches, loops or conditional edges. It is now `GmailPipeline`, which runs the steps in order and merges each
  returned dict into the state. Unlike LangGraph it does not drop keys missing from `GmailState`, and exceptions
  propagate to the caller (`UnifiedGmailAPI.run`, which already catches them).
- `master_orchestrator.py`: one conditional edge picking a handler, plus no-op validate/cleanup nodes. It is now
  a command registry (`handlers`: action -> handler) with the same `execute()` result shape.

StateGraph added a heavy dependency (`langgraph`, `langchain*`), a schema that silently dropped undeclared keys, and
no capability the code used. MCP is untouched: it is the boundary for credentials and side effects, which a graph
library does not provide.

### When StateGraph WOULD make sense

A **human-in-the-loop review flow** (`review_queue`, user-rule learning): classify -> low confidence -> *pause* for a
human decision -> resume (possibly days later) -> apply/learn. That needs durable checkpointing and
`interrupt`/resume, plus real branching or retry loops (re-classify after a corrected rule). Reintroduce LangGraph
only for that flow, not for the linear pipeline.