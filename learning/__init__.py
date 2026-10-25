from __future__ import annotations
# ai_agent/learning/__init__.py
"""
User-assisted self-learning for the Gmail agent.

Public API:
    from learning import get_user_rule_store, build_rule, build_rule_from_record
    from learning.graph_integration import check_user_rules
"""

from .user_rule_store import UserRuleStore, RuleMatch, get_user_rule_store, hash_email_for_audit
from .rule_builder import build_rule, build_rule_from_record, templatize_subject, extract_keywords
from .graph_integration import check_user_rules

__all__ = [
    "UserRuleStore",
    "RuleMatch",
    "get_user_rule_store",
    "hash_email_for_audit",
    "build_rule",
    "build_rule_from_record",
    "templatize_subject",
    "extract_keywords",
    "check_user_rules",
]
