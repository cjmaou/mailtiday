# ai_agent/agents/gmail_unified_agent.py
# Backward compatibility re-export

from .gmail import UnifiedGmailAgent, GmailState, build_unified_gmail_graph

__all__ = ["UnifiedGmailAgent", "GmailState", "build_unified_gmail_graph"]