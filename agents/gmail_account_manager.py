# ai_agent/agents/gmail_account_manager.py
#
# Multi-account Gmail orchestrator.
#
# Responsibilities
# ────────────────
# • Hold the canonical list of Gmail account configs (name, credentials, token).
# • Spin up one GmailAgent instance per account, lazily on first use.
# • Authenticate new accounts interactively on first run (run_local_server),
#   without disturbing already-authenticated accounts.
# • Expose a single process_all() method used by the scheduler / CLI.
#
# Credential layout expected on disk
# ────────────────────────────────────
#   .credentials/
#   ├── account_personal_credentials.json
#   ├── account_personal_token.json
#   ├── account_work_credentials.json
#   └── account_work_token.json
#
# Adding a new account
# ────────────────────
# 1. Drop <name>_credentials.json into .credentials/
# 2. Add an entry to GMAIL_ACCOUNTS in .env (JSON array — see load_accounts_from_settings).
# 3. On the next run, run_local_server() will open a browser tab for that
#    account only and save the token — existing tokens are untouched.
#
# Accounts are loaded exclusively via Settings (pydantic-settings reads
# GMAIL_ACCOUNTS from .env).  No hardcoded list; no direct os.getenv() here.

import logging
import os
import pickle
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Any

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────────────
# Account config dataclass
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class GmailAccountConfig:
    """
    Everything needed to authenticate and operate one Gmail account.

    Parameters
    ----------
    account_name:
        Human-readable label used in logs and result dicts ("personal", "work", …).
    credentials:
        Path to the OAuth client-secret JSON downloaded from Google Cloud Console.
    token:
        Path where the standard OAuth token JSON is cached after authentication.
        The file is created automatically; the directory must exist.
    enabled:
        Set to False to skip this account without removing it from the list.
    """
    account_name: str
    credentials: str
    token: str
    enabled: bool = True

    def __post_init__(self):
        # Normalise to absolute Path objects for consistent comparisons
        # Expand the ~ symbol to the user home directory before resolving
        self.credentials = str(Path(self.credentials).expanduser().resolve())
        self.token = str(Path(self.token).expanduser().resolve())

        # Backwards compatibility fallback: if a legacy .pickle token exists
        # but the modern .json token doesn't, we can gracefully swap paths if handled downstream,
        # or alert the manager to migrate. For absolute clarity, we keep the config path objective.
        if not os.path.exists(self.token) and self.token.endswith('.json'):
            legacy_pickle = self.token.replace('.json', '.pickle')
            if os.path.exists(legacy_pickle):
                logger.info(f"[{self.account_name}] Legacy token file found: {legacy_pickle}")

    @property
    def label(self) -> str:
        return self.account_name


# ──────────────────────────────────────────────────────────────────────────────
# Load accounts — single source of truth: Settings.gmail_accounts
# ──────────────────────────────────────────────────────────────────────────────

def load_accounts_from_settings() -> List["GmailAccountConfig"]:
    """
    Build the canonical GmailAccountConfig list from Settings.

    Settings.gmail_accounts parses the GMAIL_ACCOUNTS JSON string from .env:

        GMAIL_ACCOUNTS='[
          {"name":"personal","credentials":".credentials/personal_credentials.json","token":".credentials/personal_token.json"},
          {"name":"work","credentials":".credentials/work_credentials.json","token":".credentials/work_token.json","enabled":false}
        ]'

    Note: Both "name" and "account_name" keys are accepted for backward compatibility.

    No other env-var fallback is needed — pydantic-settings already handles
    reading from .env, environment, and any secrets backend you configure.
    """
    from config.settings import get_settings

    try:
        settings = get_settings()
    except Exception as exc:
        logger.error(f"❌ Failed to load settings: {exc}")
        return []

    raw: list = settings.gmail_accounts  # already parsed from JSON by the property
    if not raw:
        logger.warning(
            "⚠️  No Gmail accounts found in settings.\n"
            "    Add GMAIL_ACCOUNTS JSON to your .env, for example:\n"
            '    GMAIL_ACCOUNTS=\'[{"name":"personal","credentials":".credentials/personal_credentials.json",'
            '"token":".credentials/personal_token.json"}]\''
        )
        return []

    accounts: List[GmailAccountConfig] = []
    for entry in raw:
        try:
            # Support both 'name' and 'account_name' keys for backward compatibility
            name = entry.get("name") or entry.get("account_name")
            if not name:
                logger.error(f"❌ Skipping account entry: missing 'name' or 'account_name' key: {entry}")
                continue
            
            credentials = entry.get("credentials")
            token = entry.get("token")
            
            if not credentials:
                logger.error(f"❌ Skipping account '{name}': missing 'credentials' key")
                continue
                
            if not token:
                logger.error(f"❌ Skipping account '{name}': missing 'token' key")
                continue
                
            accounts.append(
                GmailAccountConfig(
                    account_name=name,
                    credentials=credentials,
                    token=token,
                    enabled=entry.get("enabled", True),
                )
            )
            logger.debug(f"✅ Loaded account: {name} (enabled={entry.get('enabled', True)})")
            
        except Exception as exc:
            logger.error(f"❌ Skipping malformed account entry: {exc} - {entry}")

    logger.info(f"✅ Loaded {len(accounts)} Gmail account(s) from settings: "
                f"{[a.account_name for a in accounts]}")
    return accounts


GMAIL_ACCOUNTS: List[GmailAccountConfig] = load_accounts_from_settings()


# ──────────────────────────────────────────────────────────────────────────────
# Per-account settings shim
# ──────────────────────────────────────────────────────────────────────────────

class AccountSettings:
    """
    Thin wrapper that makes a GmailAccountConfig look like the Settings object
    that GmailAgent.__init__ expects (specifically .gmail_credentials and
    .gmail_token), while forwarding every other attribute to the real settings.

    This lets GmailAgent remain unchanged.
    """

    def __init__(self, base_settings, account_config: GmailAccountConfig):
        self._base = base_settings
        self._config = account_config

    # ── Fields GmailAgent reads directly ────────────────────────────────────
    @property
    def gmail_credentials(self) -> str:
        return self._config.credentials

    @property
    def gmail_token(self) -> str:
        return self._config.token

    # ── Forward everything else to the real settings object ─────────────────
    def __getattr__(self, name: str):
        return getattr(self._base, name)


# ──────────────────────────────────────────────────────────────────────────────
# Orchestrator
# ──────────────────────────────────────────────────────────────────────────────

class GmailAccountManager:
    """
    Manages one GmailAgent instance per configured account.

    Usage
    -----
    >>> manager = GmailAccountManager(settings, llm_client)
    >>> results = manager.process_all(max_results=50)
    """

    def __init__(self, base_settings, llm_client, expenses_agent=None, accounts: Optional[List[GmailAccountConfig]] = None):
        """
        Parameters
        ----------
        base_settings:
            The global Settings singleton (from config.settings.get_settings()).
        llm_client:
            The LLM client instance shared by all agents.
        expenses_agent:
            The ExpensesAgent instance used by UnifiedGmailAgent for receipt processing.
            If None, receipt/expense processing is skipped.
        accounts:
            Override the default GMAIL_ACCOUNTS list — useful in tests.
        """
        self._base_settings = base_settings
        self._llm_client = llm_client
        self._expenses_agent = expenses_agent
        self._account_configs: List[GmailAccountConfig] = accounts or GMAIL_ACCOUNTS
        self._agents: Dict[str, Any] = {}          # name → GmailAgent (lazily populated)
        self._unified_agents: Dict[str, Any] = {}
        self._auth_failed = False

        logger.info(
            f"GmailAccountManager initialised with {len(self._account_configs)} account(s): "
            f"{[c.account_name for c in self._account_configs]}"
        )

    def auth_successful(self) -> bool:
        """Return True if all authentication succeeded"""
        return not self._auth_failed

    def _validate_credentials(self, config: GmailAccountConfig) -> bool:
        """Check if credentials file exists and log error if missing"""
        creds_path = Path(config.credentials)
        if not creds_path.exists():
            logger.error(f"❌ MISSING CREDENTIALS for account '{config.account_name}'")
            logger.error(f"   Expected: {creds_path}")
            logger.error(f"   Please download OAuth client secret JSON from Google Cloud Console")
            raise FileNotFoundError(f"Credentials file not found: {creds_path}")
        return True

    # ── Internal helpers ─────────────────────────────────────────────────────

    def _build_agent(self, config: GmailAccountConfig):
        """Instantiate (and authenticate) a GmailAgent for the given config."""
        # Import here to avoid circular imports at module level
        from agents.gmail_agent import GmailAgent

        account_settings = AccountSettings(self._base_settings, config)
        logger.info(f"[{config.account_name}] Initialising GmailAgent …")

        try:
            logger.debug(f'Creating GmailAgent for {config.account_name} with credentials: {config.credentials}')
            agent = GmailAgent(account_settings, self._llm_client, account_email=config.account_name, credentials_path=config.credentials)
            logger.info(f"[{config.account_name}] GmailAgent ready ✓")
            return agent
        except Exception as exc:
            logger.error(f"❌ CRITICAL: GmailAgent init failed for {config.account_name}: {exc}")
            self._auth_failed = True
            raise RuntimeError(f"Gmail authentication failed for {config.account_name}: {exc}")

    def _build_unified_agent(self, config: GmailAccountConfig, gmail_agent):
        """Instantiate a UnifiedGmailAgent for the given account."""
        from agents.gmail.agent import UnifiedGmailAgent
        account_settings = AccountSettings(self._base_settings, config)
        try:
            unified = UnifiedGmailAgent(
                settings=account_settings,
                gmail_agent=gmail_agent,
                expenses_agent=self._expenses_agent,
                llm_client=self._llm_client,
            )
            logger.info(f"[{config.account_name}] UnifiedGmailAgent ready ✓")
            return unified
        except Exception as exc:
            logger.error(f"[{config.account_name}] UnifiedGmailAgent init failed: {exc}")
            return None

    def _get_unified_agent(self, config: GmailAccountConfig):
        """Return (or lazily create) the UnifiedGmailAgent for this account."""
        name = config.account_name
        if name not in self._unified_agents:
            gmail_agent = self._get_agent(config)
            if gmail_agent is None:
                return None
            self._unified_agents[name] = self._build_unified_agent(config, gmail_agent)
        return self._unified_agents[name]

    def _get_agent(self, config: GmailAccountConfig):
        """Return (or lazily create) the agent for this account config."""
        name = config.account_name
        if name not in self._agents:
            self._agents[name] = self._build_agent(config)
        return self._agents[name]

    # ── Public API ───────────────────────────────────────────────────────────

    def process_all(self, max_results: int = 50) -> Dict[str, Dict]:
        """Run the full UnifiedGmailAgent pipeline on every enabled account.

        Each account goes through: fetch → classify → download → generate →
        process → unimportant → keep → collect.  Falls back to the legacy
        process_emails() if UnifiedGmailAgent cannot be initialised (e.g.
        expenses_agent not wired up yet).
        """
        results: Dict[str, Dict] = {}

        for config in self._account_configs:
            if not config.enabled:
                logger.info(f"[{config.account_name}] Skipped (disabled)")
                continue

            logger.info(f"[{config.account_name}] Processing emails …")
            try:
                unified = self._get_unified_agent(config)
                if unified is not None:
                    result = unified.run(max_results=max_results)
                    results[config.account_name] = result
                    logger.info(
                        f"[{config.account_name}] Done — "
                        f"scanned={result.get('scanned', '?')} "
                        f"receipts={result.get('receipts_saved', '?')} "
                        f"expenses_total=${result.get('expenses_total', 0):.2f}"
                    )
                else:
                    # Fallback: unified agent unavailable, run legacy pipeline
                    logger.warning(
                        f"[{config.account_name}] UnifiedGmailAgent unavailable, "
                        "falling back to legacy process_emails()"
                    )
                    agent = self._get_agent(config)
                    if agent is None:
                        results[config.account_name] = {
                            "status": "error",
                            "message": "Agent failed to initialise — check credentials",
                            "processed": 0,
                            "marked_read": 0,
                        }
                        continue
                    result = agent.process_emails(max_results=max_results)
                    results[config.account_name] = result
                    logger.info(
                        f"[{config.account_name}] Done — "
                        f"processed={result.get('processed', '?')} "
                        f"marked_read={result.get('marked_read', '?')}"
                    )
            except Exception as exc:
                logger.error(f"[{config.account_name}] process_all() raised: {exc}", exc_info=True)
                results[config.account_name] = {
                    "status": "error",
                    "message": str(exc),
                    "processed": 0,
                    "marked_read": 0,
                }

        return results

    def get_unread_counts(self) -> Dict[str, int]:
        """Return unread email counts keyed by account name."""
        counts: Dict[str, int] = {}
        for config in self._account_configs:
            if not config.enabled:
                continue
            agent = self._get_agent(config)
            if agent is None:
                counts[config.account_name] = -1  # -1 signals auth failure
            else:
                counts[config.account_name] = agent.get_unread_count()
        return counts

    def get_agent(self, account_name: str):
        """Return a specific account's GmailAgent by name, or None."""
        for config in self._account_configs:
            if config.account_name == account_name:
                return self._get_agent(config)
        logger.warning(f"No account named '{account_name}' found")
        return None

    def add_account(self, config: GmailAccountConfig) -> None:
        """Dynamically register a new account at runtime."""
        existing_names = {c.account_name for c in self._account_configs}
        if config.account_name in existing_names:
            logger.warning(
                f"Account '{config.account_name}' already registered — skipping add"
            )
            return
        self._account_configs.append(config)
        logger.info(f"Account '{config.account_name}' added dynamically")

    def list_accounts(self) -> List[Dict]:
        """Return a summary list useful for status/health checks."""
        from .encrypted_token_manager import get_gmail_token
        from pathlib import Path
        
        summary = []
        for config in self._account_configs:
            token_path = Path(config.token)
            legacy_pickle_path = Path(config.token.replace('.json', '.pickle'))
            
            # Check encrypted token first
            encrypted_token = get_gmail_token(config.account_name)
            token_exists = encrypted_token is not None
            creds_exist = Path(config.credentials).exists()
            
            # If encrypted token exists, consider it authenticated
            # Otherwise check legacy tokens
            if not token_exists:
                token_exists = token_path.exists() or legacy_pickle_path.exists()
            
            summary.append({
                "name": config.account_name,
                "enabled": config.enabled,
                "credentials_file_exists": creds_exist,
                "token_file_exists": token_exists,
                "needs_first_auth": creds_exist and not token_exists,
                "using_legacy_pickle": legacy_pickle_path.exists() and not token_path.exists()
            })
        return summary

    # ── Iteration support ────────────────────────────────────────────────────

    def __iter__(self):
        """Iterate as (account_name, agent) pairs (agents created on demand)."""
        for config in self._account_configs:
            if config.enabled:
                yield config.account_name, self._get_agent(config)

    def __len__(self) -> int:
        return sum(1 for c in self._account_configs if c.enabled)

    def __repr__(self) -> str:
        names = [c.account_name for c in self._account_configs if c.enabled]
        return f"GmailAccountManager(accounts={names})"