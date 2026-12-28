"""Export and load a public email classifier stored as plain JSON.

Place in gmail/. Export from the examples already saved locally:
    python -m gmail.public_model --out email_classifier.json --domains public_domains.txt
public_domains.txt: one sender domain per line that you are willing to publish.
Without it, no d: features are exported.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import sys
from collections import defaultdict
from pathlib import Path

SCHEMA_VERSION = 1
MODEL_TYPE = "multinomial_logistic_regression"
# Bump whenever gmail.ml_classifier.features() changes.
FEATURE_VERSION = "mailtiday-features-2"


def select_vocabulary(rows, allowed_domains, min_count, min_domains):
    """Keep only features that are common enough to be unlikely to identify anyone."""
    count, domains = defaultdict(int), defaultdict(set)
    for feats, _ in rows:
        senders = {f for f in feats if f.startswith("d:")}
        for f in feats:
            count[f] += 1
            domains[f] |= senders
    return {
        f for f, n in count.items()
        if n >= min_count and (
            f[2:] in allowed_domains if f.startswith("d:")
            else len(domains[f]) >= min_domains
        )
    }


def rows_from_csv(path):
    """Read sender,subject,body,category rows, skipping exact duplicates."""
    from .ml_classifier import features
    with open(path, newline="", encoding="utf-8") as fh:
        unique = {(r["subject"], r["body"]): r for r in csv.DictReader(fh)}
    return [(set(features(r["sender"], r["subject"], r["body"])), r["category"])
            for r in unique.values()]


def train(rows, vocab, epochs=150, rate=2.0, l2=0.0005):
    """Batch gradient descent on binary features; deterministic."""
    cats = sorted({y for _, y in rows})
    weights = {c: defaultdict(float) for c in cats}
    bias = dict.fromkeys(cats, 0.0)
    data = [(sorted(set(f) & vocab), y) for f, y in rows]
    for _ in range(epochs):
        gw = {c: defaultdict(float) for c in cats}
        gb = dict.fromkeys(cats, 0.0)
        for feats, y in data:
            probs = softmax(feats, weights, bias)
            for c in cats:
                err = probs[c] - (c == y)
                gb[c] += err
                for f in feats:
                    gw[c][f] += err
        for c in cats:
            bias[c] -= rate * gb[c] / len(data)
            for f in vocab:
                weights[c][f] -= rate * (gw[c][f] / len(data) + l2 * weights[c][f])
    return weights, bias


def softmax(feats, weights, bias):
    scale = 1 / math.sqrt(len(feats) or 1)
    scores = {c: bias[c] + scale * sum(weights[c].get(f, 0.0) for f in feats) for c in bias}
    top = max(scores.values())
    exp = {c: math.exp(s - top) for c, s in scores.items()}
    total = sum(exp.values())
    return {c: v / total for c, v in exp.items()}


def cross_validate(rows, threshold, options, folds=5):
    """Vocabulary is chosen inside each fold, so test mail never shapes it."""
    by_cat = defaultdict(list)
    for row in rows:
        by_cat[row[1]].append(row)
    parts = [[] for _ in range(folds)]
    rng = random.Random(0)
    for items in by_cat.values():
        rng.shuffle(items)
        for i, row in enumerate(items):
            parts[i % folds].append(row)
    said = right = 0
    for i in range(folds):
        training = [r for j, p in enumerate(parts) if j != i for r in p]
        vocab = select_vocabulary(training, *options)
        model = PublicClassifier(*train(training, vocab), threshold)
        for feats, y in parts[i]:
            guess = model.predict_features(feats)
            if guess:
                said += 1
                right += guess[0] == y
    return {"examples": len(rows), "coverage": round(said / len(rows), 3),
            "accuracy": round(right / said, 3) if said else None}


class PublicClassifier:
    def __init__(self, weights, bias, threshold):
        self.weights, self.bias, self.threshold = weights, bias, threshold
        self.vocab = {f for w in weights.values() for f in w}

    @classmethod
    def load(cls, path):
        path = Path(path)
        if path.stat().st_size > 5_000_000:
            raise ValueError("model file is too large")
        m = json.loads(path.read_text(encoding="utf-8"))
        expected = {"schema_version": SCHEMA_VERSION, "model_type": MODEL_TYPE,
                    "feature_version": FEATURE_VERSION}
        for key, value in expected.items():
            if m.get(key) != value:
                raise ValueError(f"unsupported {key}: {m.get(key)!r}")
        cats = m["categories"]
        if set(cats) != set(m["weights"]) or set(cats) != set(m["bias"]):
            raise ValueError("categories, weights and bias do not match")
        numbers = [*m["bias"].values(), m["confidence_threshold"],
                   *(v for w in m["weights"].values() for v in w.values())]
        if not all(type(v) in (int, float) and math.isfinite(v) for v in numbers):
            raise ValueError("model contains a non-finite or non-numeric value")
        if not 0.5 <= m["confidence_threshold"] <= 1:
            raise ValueError("confidence_threshold must be between 0.5 and 1")
        return cls(m["weights"], m["bias"], m["confidence_threshold"])

    def predict_features(self, feats):
        known = sorted(set(feats) & self.vocab)
        if len(known) < 2:
            self.last_prediction_trace = {
                "reason": f"only_{len(known)}_known_features", "category": "none"}
            return None
        probs = softmax(known, self.weights, self.bias)
        best = max(probs, key=probs.get)
        confident = probs[best] >= self.threshold
        self.last_prediction_trace = {
            "reason": "ok" if confident else "below_threshold",
            "category": best, "confidence": probs[best]}
        return (best, probs[best]) if confident else None

    def predict(self, sender, subject, body):
        from .ml_classifier import features
        return self.predict_features(features(sender, subject, body))


def main():
    parser = argparse.ArgumentParser(description="Export a public classifier as JSON.")
    parser.add_argument("--out", default="email_classifier.json")
    parser.add_argument("--csv", help="train from this CSV instead of saved mail")
    parser.add_argument("--domains", help="file of publishable sender domains")
    parser.add_argument("--threshold", type=float, default=0.9)
    parser.add_argument("--min-count", type=int, default=3)
    parser.add_argument("--min-domains", type=int, default=2)
    args = parser.parse_args()

    if args.csv:
        rows = rows_from_csv(args.csv)
    else:
        from utils.env_loader import load_project_env
        from utils.runtime_paths import resolve_data_dir
        from utils.profile_lifecycle import ensure_profile_access
        load_project_env()
        ensure_profile_access(resolve_data_dir())
        from .ml_classifier import CategoryClassifier

        stored = CategoryClassifier(account_id="profile")._memory.read("examples")
        rows = [(set(r["f"]), r["y"]) for r in stored.values()]
    allowed = set()
    if args.domains:
        allowed = {x.strip().lower() for x in Path(args.domains).read_text().splitlines() if x.strip()}
    options = (allowed, args.min_count, args.min_domains)
    vocab = select_vocabulary(rows, *options)
    if len({y for _, y in rows}) < 2 or not vocab:
        sys.exit("Nothing safe to export: need 2+ categories and features shared across sender "
                 "domains. Check that saved examples contain d: features (--list).")

    weights, bias = train(rows, vocab)
    model = {
        "schema_version": SCHEMA_VERSION,
        "model_type": MODEL_TYPE,
        "feature_version": FEATURE_VERSION,
        "categories": sorted(bias),
        "confidence_threshold": args.threshold,
        "bias": {c: round(v, 5) for c, v in bias.items()},
        "weights": {c: {f: round(w[f], 5) for f in sorted(vocab)} for c, w in weights.items()},
        "cross_validation": cross_validate(rows, args.threshold, options),
    }
    Path(args.out).write_text(json.dumps(model, indent=2, allow_nan=False), encoding="utf-8")
    PublicClassifier.load(args.out)
    print(f"Wrote {args.out}: {len(vocab)} features, {model['cross_validation']}")
    print("REVIEW BEFORE PUBLISHING:", ", ".join(sorted(vocab)))


if __name__ == "__main__":
    main()
