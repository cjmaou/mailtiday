"""Tiny declarative rule engine: ordered rules, first match wins, every hit traceable."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable, Mapping, Optional, Sequence

logger = logging.getLogger(__name__)

Facts = Mapping[str, object]
Condition = Callable[[Facts], bool]


def matches(pattern, *fields: str) -> Condition:
    return lambda f: bool(pattern.search("\n".join(str(f.get(k) or "") for k in fields)))


def one_of(key: str, values) -> Condition:
    allowed = frozenset(values)
    return lambda f: f.get(key) in allowed


def domain_in(*domains: str) -> Condition:
    return lambda f: any(str(f.get("domain", "")) == d or str(f.get("domain", "")).endswith("." + d) for d in domains)


def truthy(key: str) -> Condition:
    return lambda f: bool(f.get(key))


def at_least(key: str, n: int) -> Condition:
    return lambda f: int(f.get(key) or 0) >= n


def not_(cond: Condition) -> Condition:
    return lambda f: not cond(f)


@dataclass(frozen=True)
class Rule:
    id: str
    when: Sequence[Condition]
    outcome: Mapping[str, str] = field(default_factory=dict)
    reason: str = ""


@dataclass(frozen=True)
class Hit:
    rule_id: str
    outcome: Mapping[str, str]
    reason: str


class RuleEngine:
    def __init__(self, name: str, rules: Sequence[Rule]):
        ids = [r.id for r in rules]
        if len(ids) != len(set(ids)):
            raise ValueError(f"Duplicate rule id in ruleset {name}")
        self.name, self.rules = name, tuple(rules)

    def evaluate(self, facts: Facts) -> Optional[Hit]:
        for rule in self.rules:
            if all(cond(facts) for cond in rule.when):
                logger.log(logging.INFO if rule.outcome or rule.reason else logging.DEBUG,
                           "ruleset=%s rule=%s", self.name, rule.id)
                return Hit(rule.id, rule.outcome, rule.reason.format_map(facts))
        return None
