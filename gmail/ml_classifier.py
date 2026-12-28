"""Public ML routing helpers.

The agent only evaluates the bundled public classifier; account-local ML models
and training examples are intentionally not supported.
"""
from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass
from typing import List

from learning.user_rule_store import _domain_of, _normalise_sender, _strip_greeting, _strip_noise, subject_tokens

THRESHOLD = 0.90
logger = logging.getLogger(__name__)


# Greeting words are stopwords for rule matching, so capture them separately here.
_GREETING_FEATURES = {
    "opener": re.compile(r"^\W*(?:hi|hello|hey|good (?:morning|afternoon|evening))\b", re.I),
    "how_are_you": re.compile(r"\bhow (?:are|have) you\b|\bhow(?:'s| is) it going\b", re.I),
    "wellbeing": re.compile(r"\bhope (?:you(?:'re| are)?|all is|this finds you)\b[^.!?\n]{0,30}\b(?:well|good|great)\b", re.I),
    "reconnect": re.compile(r"\blong time\b|\bbeen a while\b|\bcatch up\b|\bmiss you\b|\bthinking of you\b|\bkeep(?:ing)? in touch\b|\b(?:stay|get) in touch\b", re.I),
}


def _greeting_features(subject: str, body: str) -> set[str]:
    texts = [(subject or "").replace("\u2019", "'"), (body or "")[:500].replace("\u2019", "'")]
    return {"g:" + name for name, pattern in _GREETING_FEATURES.items()
            if any(pattern.search(text) for text in texts)}


def features(sender: str, subject: str, body: str) -> List[str]:
    found = {"d:" + _domain_of(_normalise_sender(sender))}
    found.update("s:" + w for w in subject_tokens(subject, max_tokens=20))
    found.update("b:" + w for w in subject_tokens(_strip_greeting(_strip_noise(body[:2000])), max_tokens=80))
    found.update(_greeting_features(subject, body))
    return sorted(found)


@dataclass(frozen=True)
class MLDecision:
    """Validated public-ML result and whether its category is allowlisted."""

    category: str
    confidence: float
    mode: str
    source: str = "public"


class MLClassificationEngine:
    """Own public ML eligibility, prediction validation, routing, and diagnostics."""

    def __init__(self, active_categories: set[str], *, public_classifier=None):
        self.active_categories = {category.strip().upper() for category in active_categories if category.strip()}
        self.public_classifier = public_classifier
        self.public_unavailable = False

    def evaluate(
        self, *, message_id: object, raw_sender: str, subject: str, body: str,
        dmarc_failed: bool, protection_reason: str | None, valid_categories: set[str],
        generate_categories: set[str],
    ) -> MLDecision | None:
        """Run the bundled public classifier when safe; otherwise abstain."""
        safe_id = str(message_id or "?")[-10:]
        if dmarc_failed:
            logger.debug("ML trace: id=%s called=no reason=dmarc_failure", safe_id)
            return None
        if protection_reason:
            logger.debug("ML trace: id=%s called=no reason=protected_mail (%s)", safe_id, protection_reason)
            return None
        if self.public_classifier is None or self.public_unavailable:
            logger.debug("ML trace: id=%s called=no reason=public_classifier_unavailable", safe_id)
            return None

        logger.debug("ML trace: id=%s called=yes stage=predict source=public", safe_id)
        try:
            prediction = self.public_classifier.predict(raw_sender, subject, body)
        except Exception:
            self.public_unavailable = True
            logger.exception("Public ML classifier unavailable")
            logger.debug("ML trace: id=%s called=yes outcome=error source=public", safe_id)
            return None

        trace = getattr(self.public_classifier, "last_prediction_trace", {}) or {}
        if prediction is None:
            confidence = trace.get("confidence")
            confidence_text = f"{confidence:.3f}" if isinstance(confidence, (int, float)) else "unavailable"
            logger.debug(
                "ML trace: id=%s called=yes outcome=abstain confidence=%s category=%s reason=%s source=public",
                safe_id, confidence_text, trace.get("category", "unknown"),
                trace.get("reason", "model_abstained"),
            )
            return None

        if not isinstance(prediction, (tuple, list)) or len(prediction) != 2:
            logger.debug("ML trace: id=%s called=yes outcome=rejected reason=invalid_prediction source=public", safe_id)
            return None
        candidate, probability = prediction
        if (not isinstance(candidate, str) or candidate not in valid_categories
                or not isinstance(probability, (int, float)) or isinstance(probability, bool)
                or not math.isfinite(probability) or not THRESHOLD <= probability <= 1):
            logger.debug(
                "ML trace: id=%s called=yes outcome=rejected confidence=%s category=%s reason=invalid_prediction source=public",
                safe_id, probability if isinstance(probability, (int, float)) else "unavailable", candidate,
            )
            return None

        mode = "active" if candidate in self.active_categories and candidate not in generate_categories else "shadow"
        logger.debug(
            "ML trace: id=%s called=yes outcome=prediction category=%s confidence=%.3f threshold=%.2f mode=%s source=public",
            safe_id, candidate, probability, THRESHOLD, mode,
        )
        logger.info(
            "ML shadow guess: id=%s category=%s confidence=%.3f mode=%s source=public",
            safe_id, candidate, probability, mode,
        )
        return MLDecision(category=candidate, confidence=probability, mode=mode)

    def diagnose(self, *, message_id: object, raw_sender: str, subject: str, body: str) -> dict[str, object]:
        """Return debug information about the last public ML prediction."""
        safe_id = str(message_id or "?")[-10:]
        if self.public_classifier is None:
            return dict(ml_classifier="public_classifier_unavailable")
        trace = getattr(self.public_classifier, "last_prediction_trace", {}) or {}
        if not trace:
            return dict(ml_classifier="public_classifier_no_trace")
        if "category" not in trace:
            return dict(ml_classifier="public_classifier_invalid_trace", trace=trace)
        return dict(ml_classifier="public_classifier", trace=trace)


class CategoryClassifier:
    """Deprecated disabled symbol; account-local ML is not implemented."""

    def __init__(self, *, account_id: str = "profile"):
        self.last_prediction_trace = {"status": "abstain", "reason": "account_local_ml_disabled", "confidence": None}

    def predict(self, sender: str, subject: str, body: str):
        return None

    def add_example(self, sender: str, subject: str, body: str, category: str) -> None:
        return None

    def _train(self, *args, **kwargs):
        return ([], {}, set())
