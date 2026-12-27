import joblib
from sklearn.utils.validation import check_is_fitted

path = "/tmp/mail_model_public_test.joblib"
pipe = joblib.load(path)

print("Pipeline steps:", list(pipe.named_steps.keys()))
print("Params:", pipe.get_params(deep=False))

vec = pipe.named_steps["tfidfvectorizer"]
clf = pipe.named_steps["logisticregression"]

# 1. Check fitted state
for name, est in pipe.named_steps.items():
    try:
        check_is_fitted(est)
        print(f"{name}: FITTED")
    except Exception as exc:
        print(f"{name}: NOT FITTED ({type(exc).__name__}: {exc})")

# 2. List vocabulary (sorted by index)
vocab = getattr(vec, "vocabulary_", None) or {}
print(f"\nVocabulary size: {len(vocab)}")
vocab_sorted = [tok for tok, _ in sorted(vocab.items(), key=lambda kv: kv[1])]
print("All vocab tokens:", vocab_sorted)

# 3. List IDF weights (if fitted)
idf = getattr(vec, "idf_", None)
print("IDF shape:", None if idf is None else idf.shape)

# 4. List classes & coefficients
classes = getattr(clf, "classes_", None)
coef = getattr(clf, "coef_", None)
intercept = getattr(clf, "intercept_", None)

print("\nClasses:", list(classes) if classes is not None else None)
print("Intercept:", intercept)
print("Coef shape:", None if coef is None else coef.shape)

if coef is not None and classes is not None and vocab:
    inv_vocab = {idx: tok for tok, idx in vocab.items()}
    for i, cls in enumerate(classes):
        row = coef[0] if coef.shape[0] == 1 and len(classes) == 2 else coef[i]
        pairs = sorted(
            ((inv_vocab.get(j, f"idx_{j}"), float(w)) for j, w in enumerate(row)),
            key=lambda x: abs(x[1]),
            reverse=True,
        )
        print(f"\nTop features for class {cls!r}:")
        for tok, w in pairs[:30]:
            print(f"  {tok}: {w:+.4f}")