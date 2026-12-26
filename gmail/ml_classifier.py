"""Multinomial logistic regression trained only on user-confirmed corrections.

Runs after user rules. It suggests a category or abstains; it never chooses an action.
Pure Python, so nothing extra to install on the user's PC.
"""
from __future__ import annotations

import hashlib
import math
import random
from typing import Dict, List, Optional, Tuple

from learning.memory_store import MemoryStore
from learning.user_rule_store import _domain_of, _normalise_sender, _strip_greeting, _strip_noise, subject_tokens

MIN_EXAMPLES = 40
MIN_PER_CLASS = 8
THRESHOLD = 0.90
MIN_KNOWN = 0.5


def features(sender: str, subject: str, body: str) -> List[str]:
    found = {"d:" + _domain_of(_normalise_sender(sender))}
    found.update("s:" + w for w in subject_tokens(subject, max_tokens=20))
    found.update("b:" + w for w in subject_tokens(_strip_greeting(_strip_noise(body[:2000])), max_tokens=80))
    return sorted(found)


class CategoryClassifier:
    # Shadow-only integration: this module predicts but callers must never act on it.
    # Account scope should be supplied explicitly by the caller.
    def __init__(self, *, account_id: str = "profile"):
        self._memory = MemoryStore(account_id=account_id)
        self._model = None

    def add_example(self, sender: str, subject: str, body: str, category: str) -> None:
        """Call on every user correction. Relabelling the same email overwrites it."""
        feats = features(sender, subject, body)
        key = hashlib.sha256("|".join(feats).encode()).hexdigest()[:24]
        with self._memory.edit("examples") as groups:
            groups["examples"][key] = {"f": feats, "y": category.strip().upper()}
        self._model = None

    def _train(self, epochs: int = 30, rate: float = 0.2, l2: float = 0.01):
        rows = list(self._memory.read("examples").values())
        counts: Dict[str, int] = {}
        for r in rows:
            counts[r["y"]] = counts.get(r["y"], 0) + 1
        classes = sorted(c for c, n in counts.items() if n >= MIN_PER_CLASS)
        rows = [r for r in rows if r["y"] in classes]
        if len(classes) < 2 or len(rows) < MIN_EXAMPLES:
            return (classes, {}, set())
        vocab = {f for r in rows for f in r["f"]}
        weights: Dict[str, Dict[str, float]] = {c: {} for c in classes}
        rng = random.Random(0)
        for _ in range(epochs):
            rng.shuffle(rows)
            for r in rows:
                probs = self._probs(classes, weights, r["f"])
                value = 1.0 / math.sqrt(len(r["f"]))
                for c in classes:
                    error = probs[c] - (1.0 if c == r["y"] else 0.0)
                    w = weights[c]
                    for f in r["f"] + ["__bias__"]:
                        x = 1.0 if f == "__bias__" else value
                        w[f] = w.get(f, 0.0) * (1 - rate * l2) - rate * error * x
        return (classes, weights, vocab)

    @staticmethod
    def _probs(classes, weights, feats) -> Dict[str, float]:
        value = 1.0 / math.sqrt(len(feats))
        scores = {c: weights[c].get("__bias__", 0.0) + value * sum(weights[c].get(f, 0.0) for f in feats) for c in classes}
        top = max(scores.values())
        exp = {c: math.exp(s - top) for c, s in scores.items()}
        total = sum(exp.values())
        return {c: v / total for c, v in exp.items()}

    def predict(self, sender: str, subject: str, body: str) -> Optional[Tuple[str, float]]:
        """(category, probability), or None to fall through to the LLM."""
        if self._model is None:
            self._model = self._train()
        classes, weights, vocab = self._model
        if not weights:
            return None
        feats = features(sender, subject, body)
        if sum(f in vocab for f in feats) / len(feats) < MIN_KNOWN:
            return None
        probs = self._probs(classes, weights, feats)
        best = max(probs, key=probs.get)
        return (best, probs[best]) if probs[best] >= THRESHOLD else None
