# MailTiday Application Repository

This repository contains the customer application only. Its former `core/`
contents are now at the Git repository root.

```text
mailtiday/
├── .env.example                 # Public configuration example
├── .env                         # Private local overrides; ignored
├── .venv/                       # Local Python environment; ignored
├── main.py
├── master_orchestrator.py
├── telegram_agent.py
├── release_main.py              # Packaged application entry point
├── gmail/
├── learning/
├── llm/
├── utils/
├── service/
├── mcp_servers/
├── config/                      # Encrypted resource inputs
├── secret/                      # Source policy/prompt inputs, not customer output
├── tests/
├── testcase/                    # Manual/local-model scenarios
├── scripts/                     # Build, development and maintenance commands
├── release/                     # Tracked packaging settings and setup templates
├── docs/
├── requirements.txt
├── requirements-release.txt
├── build/                       # Disposable compiler intermediates; ignored
└── dist/                        # Generated customer archives/checksums; ignored
```

Run setup, tests and build commands from this root. Create a fresh `.venv` for
this application; do not share or relocate an issuer environment.

## Independent server repositories

- `mailtiday-free`: email-based trial issuance; server-only.
- `mailtiday-pro`: paid issuance and `license_revoke/`; server-only.

Those repositories have their own `.git`, `.venv`, configuration, tests and
deployment scripts. Their checkout paths are not application dependencies.
Never place issuer signing keys or service credentials in a customer archive.
Coordinate protocol changes through the [license contract](LICENSE_CONTRACT.md).

## Runtime and cleanup

Installed customer state remains under `~/.gmail_agent` unless configured
otherwise; the repository split does not move vault entries, licenses or user data.
`scripts/cleanup.sh` only cleans generated files in this repository, preserves
environments and runtime data, and does not follow symlinks into sibling projects.
Keep `release/`: its files are inputs, not disposable build output.

See [migration details](REPOSITORY_MIGRATION.md) for retained Git history and
configuration compatibility.
