# ai_agent/agents/gmail_unified_agent.py
#
# REMOVED — functionality merged into GmailAccountManager.
#
# All callers previously using:
#   master_agent.gmail_unified.run()
# should now use:
#   master_agent.gmail_manager.process_all()
#
# This file is kept as a tombstone to produce a clear error if any
# stale import still references it, rather than a silent no-op.

raise ImportError(
    "gmail_unified_agent is no longer used. "
    "Use agents.gmail_account_manager.GmailAccountManager instead."
)
