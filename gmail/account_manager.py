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
# 2. Add an entry to GMAIL_ACCOUNTS below (or load from .env / settings).
# 3. On the next run, run_local_server() will open a browser tab for that
#    account only and save the token — existing tokens are untouched.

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
        # expanduser first so ~ resolves, then resolve() makes it absolute.
        # This handles paths like ~/.ai_agent/credentials/account_personal_token.json
        # coming straight from .env without modification.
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
# Account list — built from settings, not hardcoded
# ──────────────────────────────────────────────────────────────────────────────
# Accounts are defined in .env as GMAIL_ACCOUNTS (JSON array).
# See config/settings.py → gmail_account_configs for the format.
# GmailAccountManager.build_from_settings() reads them at runtime.

def build_account_configs(settings) -> List[GmailAccountConfig]:
    """
    Build GmailAccountConfig list from settings.gmail_account_configs.

    Each entry in GMAIL_ACCOUNTS (.env) must have:
      account_name  — short label ("nych", "hyaubry", …)
      credentials   — absolute path to the OAuth client-secret JSON
      token         — absolute path where the token JSON will be cached
      enabled       — true/false (optional, defaults to true)
    """
    configs = []
    raw = settings.gmail_account_configs  # already parsed list[dict]

    if not raw:
        logger.warning(
            "GMAIL_ACCOUNTS is empty in .env — no Gmail accounts will be loaded. "
            "Add at least one account to enable Gmail processing."
        )
        return configs

    for entry in raw:
        name = entry.get("account_name", "").strip()
        creds = entry.get("credentials", "").strip()
        token = entry.get("token", "").strip()
        enabled = entry.get("enabled", True)

        if not name or not creds or not token:
            logger.warning(
                "Skipping malformed GMAIL_ACCOUNTS entry (missing account_name, "
                "credentials, or token): %s", entry
            )
            continue

        configs.append(GmailAccountConfig(
            account_name=name,
            credentials=creds,
            token=token,
            enabled=enabled,
        ))
        logger.debug("Loaded Gmail account config: %s (enabled=%s)", name, enabled)

    return configs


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

    @property
    def gmail_sender_cache(self) -> str:
        """
        Per-account sender importance cache under ~/.ai_agent/credentials/.
        Derived robustly from the token filename so "token" appearing elsewhere
        in the path never causes a double-replace.

        e.g. ~/.ai_agent/credentials/account_personal_token.json
          →  ~/.ai_agent/credentials/account_personal_token_sender_cache.json
        """
        token = Path(self._config.token).expanduser().resolve()
        return str(token.parent / f"{token.stem}_sender_cache{token.suffix}")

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

    def __init__(self, base_settings, llm_client, expenses_agent=None,
                 accounts: Optional[List[GmailAccountConfig]] = None):
        """
        Parameters
        ----------
        base_settings:
            The global Settings singleton (from config.settings.get_settings()).
        llm_client:
            The LLM client instance shared by all agents.
        expenses_agent:
            Shared ExpensesAgent instance, passed through to each account's
            UnifiedGmailAgent. Not used directly by GmailAccountManager — the
            full classify→receipt pipeline only needs gmail_agent.service and
            apply_classification() to write receipt JSON files; expenses_agent
            is wired through purely so the graph's optional downstream nodes
            (attachment download, etc.) have it if they need it. Safe to leave
            as None — the receipt-write step does not depend on it.
        accounts:
            Override account list — useful in tests. When None, accounts are
            loaded from GMAIL_ACCOUNTS in .env via base_settings.
        """
        self._base_settings = base_settings
        self._llm_client = llm_client
        self._expenses_agent = expenses_agent
        self._account_configs: List[GmailAccountConfig] = (
            accounts if accounts is not None
            else build_account_configs(base_settings)
        )
        self._agents: Dict[str, Any] = {}

        logger.info(
            f"GmailAccountManager initialised with {len(self._account_configs)} account(s): "
            f"{[c.account_name for c in self._account_configs]}"
        )

    # ── Internal helpers ─────────────────────────────────────────────────────

    def _build_agent(self, config: GmailAccountConfig):
        """
        Instantiate (and authenticate) a GmailAgent for the given config,
        then wrap it in a UnifiedGmailAgent so process_all() runs the full
        classify pipeline (structured pattern cache → LLM → receipt JSON
        writing → sender cache) instead of the lightweight no-LLM shim.

        Returns a tuple (raw_gmail_agent, unified_agent), or (None, None)
        if authentication/init failed. The raw agent is kept accessible
        via get_agent() for callers that only need get_unread_count() etc.
        without running the full pipeline.
        """
        # Relative imports avoid depending on how the package root is named.
        from .gmail_agent import GmailAgent
        from .agent import UnifiedGmailAgent

        account_settings = AccountSettings(self._base_settings, config)
        logger.info(f"[{config.account_name}] Initialising GmailAgent …")

        try:
            raw_agent = GmailAgent(account_settings, self._llm_client)
            logger.info(f"[{config.account_name}] GmailAgent ready ✓")
        except Exception as exc:
            logger.error(f"[{config.account_name}] GmailAgent init failed: {exc}")
            return None, None

        try:
            unified_agent = UnifiedGmailAgent(
                settings=account_settings,
                gmail_agent=raw_agent,
                expenses_agent=self._expenses_agent,
                llm_client=self._llm_client,
            )
            logger.info(f"[{config.account_name}] UnifiedGmailAgent ready ✓")
        except Exception as exc:
            logger.error(f"[{config.account_name}] UnifiedGmailAgent init failed: {exc}")
            return raw_agent, None

        return raw_agent, unified_agent

    def _get_agent(self, config: GmailAccountConfig):
        """Return (or lazily create) the (raw_agent, unified_agent) pair for this account."""
        name = config.account_name
        if name not in self._agents:
            self._agents[name] = self._build_agent(config)
        return self._agents[name]

    # ── Public API ───────────────────────────────────────────────────────────

    def process_all(self, max_results: int = 50) -> Dict[str, Dict]:
        """
        Run the full classify→receipt pipeline (UnifiedGmailAgent.run())
        on every enabled account.

        This replaces the previous behaviour of calling the lightweight
        agent.process_emails() shim directly — that shim only consulted
        the sender cache with zero LLM calls and never produced receipt
        files. The full pipeline (structured pattern cache → LLM →
        action mapping → receipt JSON write → sender cache learning)
        only runs through UnifiedGmailAgent.
        """
        results: Dict[str, Dict] = {}

        for config in self._account_configs:
            if not config.enabled:
                logger.info(f"[{config.account_name}] Skipped (disabled)")
                continue

            raw_agent, unified_agent = self._get_agent(config)
            if raw_agent is None:
                results[config.account_name] = {
                    "status": "error",
                    "message": "Agent failed to initialise — check credentials",
                    "processed": 0,
                    "marked_read": 0,
                }
                continue

            if unified_agent is None:
                # Raw agent authenticated but the graph/unified wrapper failed
                # to build — fall back to the lightweight shim so the account
                # still gets *something* done rather than nothing.
                logger.warning(
                    f"[{config.account_name}] UnifiedGmailAgent unavailable — "
                    f"falling back to lightweight process_emails() shim "
                    f"(no LLM classification, no receipts will be written)"
                )
                try:
                    result = raw_agent.process_emails(max_results=max_results)
                    results[config.account_name] = result
                except Exception as exc:
                    logger.error(f"[{config.account_name}] process_emails() fallback raised: {exc}")
                    results[config.account_name] = {
                        "status": "error", "message": str(exc),
                        "processed": 0, "marked_read": 0,
                    }
                continue

            logger.info(f"[{config.account_name}] Processing emails (full pipeline) …")
            try:
                result = unified_agent.run(max_results=max_results)
                results[config.account_name] = result
                logger.info(
                    f"[{config.account_name}] Done — "
                    f"scanned={result.get('scanned', '?')} "
                    f"marked_read={result.get('marked_read', '?')} "
                    f"receipts_written={result.get('receipts_written', result.get('receipts_saved', '?'))}"
                )
            except Exception as exc:
                logger.error(f"[{config.account_name}] UnifiedGmailAgent.run() raised: {exc}", exc_info=True)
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
            raw_agent, _ = self._get_agent(config)
            if raw_agent is None:
                counts[config.account_name] = -1  # -1 signals auth failure
            else:
                counts[config.account_name] = raw_agent.get_unread_count()
        return counts

    def get_agent(self, account_name: str):
        """Return a specific account's raw GmailAgent by name, or None."""
        for config in self._account_configs:
            if config.account_name == account_name:
                raw_agent, _ = self._get_agent(config)
                return raw_agent
        logger.warning(f"No account named '{account_name}' found")
        return None

    def get_unified_agent(self, account_name: str):
        """Return a specific account's UnifiedGmailAgent by name, or None."""
        for config in self._account_configs:
            if config.account_name == account_name:
                _, unified_agent = self._get_agent(config)
                return unified_agent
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
        summary = []
        for config in self._account_configs:
            token_path = Path(config.token)
            legacy_pickle_path = Path(config.token.replace('.json', '.pickle'))
            
            # Count the account as authenticated if either the modern json or old pickle token exists
            token_exists = token_path.exists() or legacy_pickle_path.exists()
            creds_exist = Path(config.credentials).exists()
            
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
        """Iterate as (account_name, raw_gmail_agent) pairs (agents created on demand)."""
        for config in self._account_configs:
            if config.enabled:
                raw_agent, _ = self._get_agent(config)
                yield config.account_name, raw_agent

    def __len__(self) -> int:
        return sum(1 for c in self._account_configs if c.enabled)

    def __repr__(self) -> str:
        names = [c.account_name for c in self._account_configs if c.enabled]
        return f"GmailAccountManager(accounts={names})"