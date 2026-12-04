# Workspace Project Structure

The repository is organized as a small monorepo. The application and its
supporting files are isolated in `core/`; licensing services remain independent
at the workspace root.

```text
mailtiday/
├── README.md
├── core/
│   ├── main.py
│   ├── master_orchestrator.py
│   ├── telegram_agent.py
│   ├── gmail/
│   ├── learning/
│   ├── llm/
│   ├── utils/
│   ├── service/
│   ├── mcp_servers/
│   ├── config/                 # Encrypted runtime resources
│   ├── secret/                 # Source policy and prompt files
│   ├── tests/
│   ├── testcase/
│   ├── scripts/
│   ├── release/
│   ├── docs/
│   ├── requirements.txt
│   └── requirements-release.txt
├── license_revoke/             # C++ license validation/revocation service
├── mailtiday-free-issuer/      # Free license issuance service
└── mailtiday-pro-issuer/       # Pro issuer project and documentation
```

## Working directories

- Run the core application, tests, and build scripts from `core/`. Its
  `config.env` and runtime resources remain alongside the application.
- The free issuer imports shared Gmail and utility modules from `core/`.
- Build and deploy the revocation service from `license_revoke/`.
- The Pro issuer has its own lifecycle and documentation under
  `mailtiday-pro-issuer/`.

The move into `core/` is a repository organization change; internal application
package names and user data locations remain unchanged.
