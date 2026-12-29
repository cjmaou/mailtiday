"""Sentence-embedding + logistic regression email classifier.

  python3 -m gmail.embed_model train --csv gmail/public_emails_augmented.csv
  python3 -m gmail.embed_model test  --csv gmail/holdout.csv
"""
from __future__ import annotations

import argparse, csv, json, math
from collections import Counter
from pathlib import Path

import numpy as np

EMBEDDER = "BAAI/bge-small-en-v1.5"
MODEL_TYPE = "embedding_logistic_regression"
_embedder = None


def embed(texts):
    """Runs locally; the model is downloaded once on first use."""
    global _embedder
    if _embedder is None:
        from fastembed import TextEmbedding
        _embedder = TextEmbedding(model_name=EMBEDDER)
    return np.array(list(_embedder.embed(list(texts))), dtype=np.float64)


def as_text(subject, body):
    return f"Subject: {subject or ''}\n{(body or '')[:2000]}"


def read_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    return list({(r["subject"], r["body"]): r for r in rows}.values())


def near_duplicate_groups(x, limit=0.95):
    """Keeps near-copies in the same fold so CV is not flattered by templates."""
    unit = x / np.linalg.norm(x, axis=1, keepdims=True)
    groups = np.full(len(x), -1)
    for i in range(len(x)):
        if groups[i] < 0:
            groups[(groups < 0) & (unit @ unit[i] >= limit)] = i
            groups[i] = i
    return groups


class EmbeddingClassifier:
    def __init__(self, categories, coef, bias, threshold):
        self.categories = categories
        self.coef, self.bias = np.array(coef), np.array(bias)
        self.threshold = threshold
        self.last_prediction_trace = {}

    @classmethod
    def load(cls, path):
        m = json.loads(Path(path).read_text(encoding="utf-8"))
        if m.get("model_type") != MODEL_TYPE or m.get("embedder") != EMBEDDER:
            raise ValueError("unsupported model file")
        obj = cls(m["categories"], m["coef"], m["bias"], m["confidence_threshold"])
        if (obj.coef.ndim != 2 or len(obj.categories) != len(obj.coef) or len(obj.bias) != len(obj.coef)
                or not np.isfinite(obj.coef).all() or not np.isfinite(obj.bias).all()
                or not 0.5 <= obj.threshold <= 1):
            raise ValueError("invalid model file")
        return obj

    def probabilities(self, x):
        scores = x @ self.coef.T + self.bias
        scores -= scores.max(axis=1, keepdims=True)
        e = np.exp(scores)
        return e / e.sum(axis=1, keepdims=True)

    def best_guess(self, subject, body):
        p = self.probabilities(embed([as_text(subject, body)]))[0]
        i = int(p.argmax())
        return self.categories[i], float(p[i])

    def predict(self, sender, subject, body):
        category, confidence = self.best_guess(subject, body)
        ok = confidence >= self.threshold
        self.last_prediction_trace = {"reason": "ok" if ok else "below_threshold",
                                      "category": category, "confidence": confidence}
        return (category, confidence) if ok else None


def fit(x, y, c):
    from sklearn.linear_model import LogisticRegression
    return LogisticRegression(C=c, max_iter=5000).fit(x, y)


def train(args):
    from sklearn.metrics import log_loss
    from sklearn.model_selection import StratifiedGroupKFold
    rows = [r for r in read_rows(args.csv) if r["category"] not in args.drop]
    x = embed([as_text(r["subject"], r["body"]) for r in rows])
    y = np.array([r["category"] for r in rows])
    cats = sorted(set(y))
    groups = near_duplicate_groups(x)
    print(f"{len(rows)} rows, {len(set(groups))} distinct groups, {dict(Counter(y.tolist()))}")
    folds = list(StratifiedGroupKFold(5, shuffle=True, random_state=0).split(x, y, groups))
    results = {}
    for c in (1, 3, 10, 30, 100):
        probs = np.zeros((len(rows), len(cats)))
        for tr, te in folds:
            m = fit(x[tr], y[tr], c)
            probs[np.ix_(te, [cats.index(k) for k in m.classes_])] = m.predict_proba(x[te])
        probs = np.clip(probs, 1e-12, 1)
        probs /= probs.sum(axis=1, keepdims=True)
        results[c] = (log_loss(y, probs, labels=cats), probs)
    c = min(results, key=lambda k: results[k][0])
    probs = results[c][1]
    guess = np.array(cats)[probs.argmax(axis=1)]
    said = probs.max(axis=1) >= args.threshold
    print(f"C={c}  best guess accuracy={np.mean(guess == y):.3f}  coverage={said.mean():.3f}  "
          f"accuracy when answered={np.mean(guess[said] == y[said]) if said.any() else math.nan:.3f}")
    final = fit(x, y, c)
    if len(final.classes_) < 3:
        raise SystemExit("need at least 3 categories")
    Path(args.model).write_text(json.dumps({
        "model_type": MODEL_TYPE, "embedder": EMBEDDER, "confidence_threshold": args.threshold,
        "categories": final.classes_.tolist(), "coef": final.coef_.round(6).tolist(),
        "bias": final.intercept_.round(6).tolist()}), encoding="utf-8")
    EmbeddingClassifier.load(args.model)
    print("Wrote", args.model)


def test(args):
    model = EmbeddingClassifier.load(args.model)
    rows = [r for r in read_rows(args.csv) if r["category"] in model.categories]
    out = [(r, *model.best_guess(r["subject"], r["body"])) for r in rows]
    for r, label, conf in out:
        if label != r["category"]:
            print(f"WRONG {conf:.2f} {r['category']} -> {label}: {r['subject']}")
    print(f"best guess correct: {sum(g == r['category'] for r, g, _ in out)}/{len(out)}")
    actual = Counter(r["category"] for r, _, _ in out)
    predicted = Counter(label for _, label, _ in out)
    correct = Counter(r["category"] for r, label, _ in out if label == r["category"])
    print("per-class best-guess metrics (label: support, predicted, precision, recall, F1)")
    for label in sorted(set(actual) | set(predicted)):
        support, predicted_count, true_positive = actual[label], predicted[label], correct[label]
        precision = true_positive / predicted_count if predicted_count else 0.0
        recall = true_positive / support if support else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        print(f"{label}: {support}, {predicted_count}, {precision:.3f}, {recall:.3f}, {f1:.3f}")
    for t in (0.5, 0.7, 0.8, 0.9):
        said = [(r, g) for r, g, p in out if p >= t]
        print(f"threshold {t}: answered {len(said)}/{len(out)}, correct {sum(g == r['category'] for r, g in said)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["train", "test"])
    ap.add_argument("--csv", required=True)
    ap.add_argument("--model", default="gmail/email_embedding_model.json")
    ap.add_argument("--threshold", type=float, default=0.9)
    ap.add_argument("--drop", nargs="*", default=["NEEDS_REVIEW"], help="labels not to train on")
    args = ap.parse_args()
    (train if args.command == "train" else test)(args)


if __name__ == "__main__":
    main()
