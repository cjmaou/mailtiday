"""Multinomial logistic regression trained only on user-confirmed corrections.

Runs after user rules. It suggests a category or abstains; it never chooses an action.
Pure Python, so nothing extra to install on the user's PC.
"""
from __future__ import annotations

import hashlib
import logging
import math
import random
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from learning.memory_store import MemoryStore
from learning.user_rule_store import _domain_of, _normalise_sender, _strip_greeting, _strip_noise, subject_tokens

MIN_EXAMPLES = 40
MIN_PER_CLASS = 8
THRESHOLD = 0.90
MIN_KNOWN = 0.5
logger = logging.getLogger(__name__)


def features(sender: str, subject: str, body: str) -> List[str]:
    found = {"d:" + _domain_of(_normalise_sender(sender))}
    found.update("s:" + w for w in subject_tokens(subject, max_tokens=20))
    found.update("b:" + w for w in subject_tokens(_strip_greeting(_strip_noise(body[:2000])), max_tokens=80))
    return sorted(found)


class CategoryClassifier:
    # Predictions are suggestions; callers apply category and safety policies.
    def __init__(self, *, account_id: str = "profile"):
        self._memory = MemoryStore(account_id=account_id)
        self._model = None
        self.last_prediction_trace = {}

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
            self.last_prediction_trace = {
                "status": "abstain", "reason": "insufficient_training_data", "confidence": None,
            }
            return None
        feats = features(sender, subject, body)
        known_ratio = sum(f in vocab for f in feats) / len(feats)
        probs = self._probs(classes, weights, feats)
        best = max(probs, key=probs.get)
        confidence = probs[best]
        if known_ratio < MIN_KNOWN:
            self.last_prediction_trace = {
                "status": "abstain", "reason": "insufficient_feature_overlap",
                "confidence": confidence, "category": best, "known_ratio": known_ratio,
            }
            return None
        if confidence < THRESHOLD:
            self.last_prediction_trace = {
                "status": "abstain", "reason": "below_confidence_threshold",
                "confidence": confidence, "category": best, "known_ratio": known_ratio,
            }
            return None
        self.last_prediction_trace = {
            "status": "prediction", "reason": "accepted", "confidence": confidence,
            "category": best, "known_ratio": known_ratio,
        }
        return best, confidence


@dataclass(frozen=True)
class MLDecision:
    """Validated ML result and whether its category is allowlisted for active use."""

    category: str
    confidence: float
    mode: str
    source: str = "personal"


class MLClassificationEngine:
    """Own ML eligibility, prediction validation, active routing, and diagnostics."""

    def __init__(self, active_categories: set[str], *, public_classifier=None):
        self.active_categories = {category.strip().upper() for category in active_categories if category.strip()}
        self.classifier: CategoryClassifier | None = None
        self.unavailable = False
        self.public_classifier = public_classifier
        self.public_unavailable = False

    def evaluate(
        self, *, message_id: object, raw_sender: str, subject: str, body: str,
        dmarc_failed: bool, protection_reason: str | None, valid_categories: set[str],
        generate_categories: set[str],
    ) -> MLDecision | None:
        """Run ML when safe, recording whether it ran and its confidence/abstention reason."""
        safe_id = str(message_id or "?")[-10:]
        if dmarc_failed:
            logger.debug("ML trace: id=%s called=no reason=dmarc_failure", safe_id)
            return None
        if protection_reason:
            logger.debug("ML trace: id=%s called=no reason=protected_mail (%s)", safe_id, protection_reason)
            return None
        # A confident personal prediction takes precedence; otherwise consult the
        # independent public model. Never combine uncalibrated confidence scores.
        for source in ("personal", "public"):
            if source == "personal" and self.unavailable:
                continue
            if source == "public" and (self.public_classifier is None or self.public_unavailable):
                continue
            logger.debug("ML trace: id=%s called=yes stage=predict source=%s", safe_id, source)
            try:
                if source == "personal":
                    if self.classifier is None:
                        self.classifier = CategoryClassifier(account_id="profile")
                    classifier = self.classifier
                else:
                    classifier = self.public_classifier
                prediction = classifier.predict(raw_sender, subject, body)
            except Exception:
                if source == "personal":
                    self.unavailable = True
                else:
                    self.public_unavailable = True
                logger.exception("%s ML classifier unavailable; trying remaining classifiers", source.capitalize())
                logger.debug("ML trace: id=%s called=yes outcome=error source=%s", safe_id, source)
                continue

            trace = getattr(classifier, "last_prediction_trace", {}) or {}
            if prediction is None:
                confidence = trace.get("confidence")
                confidence_text = f"{confidence:.3f}" if isinstance(confidence, (int, float)) else "unavailable"
                logger.debug(
                    "ML trace: id=%s called=yes outcome=abstain confidence=%s category=%s reason=%s source=%s",
                    safe_id, confidence_text, trace.get("category", "unknown"),
                    trace.get("reason", "model_abstained"), source,
                )
                continue

            if not isinstance(prediction, (tuple, list)) or len(prediction) != 2:
                logger.debug("ML trace: id=%s called=yes outcome=rejected reason=invalid_prediction source=%s", safe_id, source)
                continue
            candidate, probability = prediction
            if (not isinstance(candidate, str) or candidate not in valid_categories
                    or not isinstance(probability, (int, float)) or isinstance(probability, bool)
                    or not math.isfinite(probability) or not THRESHOLD <= probability <= 1):
                logger.debug(
                    "ML trace: id=%s called=yes outcome=rejected confidence=%s category=%s reason=invalid_prediction source=%s",
                    safe_id, probability if isinstance(probability, (int, float)) else "unavailable", candidate, source,
                )
                continue

            mode = "active" if candidate in self.active_categories and candidate not in generate_categories else "shadow"
            logger.debug(
                "ML trace: id=%s called=yes outcome=prediction category=%s confidence=%.3f threshold=%.2f mode=%s source=%s",
                safe_id, candidate, probability, THRESHOLD, mode, source,
            )
            logger.info(
                "ML shadow guess: id=%s category=%s confidence=%.3f mode=%s source=%s",
                safe_id, candidate, probability, mode, source,
            )
            return MLDecision(candidate, float(probability), mode, source)
        return None
