import json
import logging
from unittest.mock import Mock

from gmail import classify
from gmail.ml_classifier import CategoryClassifier, MLClassificationEngine
from gmail.public_model import FEATURE_VERSION, MODEL_TYPE, SCHEMA_VERSION


def _write_model(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "schema_version": SCHEMA_VERSION,
        "model_type": MODEL_TYPE,
        "feature_version": FEATURE_VERSION,
        "categories": ["MARKETING", "PERSONAL"],
        "confidence_threshold": 0.9,
        "bias": {"MARKETING": 3.0, "PERSONAL": -3.0},
        "weights": {
            "MARKETING": {"s:sale": 1.0, "b:discount": 1.0},
            "PERSONAL": {"s:sale": -1.0, "b:discount": -1.0},
        },
    }), encoding="utf-8")


def _evaluate(engine, **overrides):
    arguments = dict(message_id="123", raw_sender="sender@example.test", subject="sale",
                     body="discount", dmarc_failed=False, protection_reason=None,
                     valid_categories={"MARKETING", "PERSONAL"}, generate_categories=set())
    arguments.update(overrides)
    return engine.evaluate(**arguments)


def test_loader_uses_public_model_filename(tmp_path, monkeypatch):
    monkeypatch.setattr(classify, "__file__", str(tmp_path / "classify.py"))
    _write_model(tmp_path / "email_classifier_model.json")
    print((tmp_path / "email_classifier_model.json").read_text())
    public_classifier = classify._load_public_classifier()
  
    ## sender@example.test. subject: sale. body: discount
    prediction = public_classifier.predict("sender@example.test", "big sale", "you will have a big discount")
    print("Public prediction:", prediction)
    assert prediction[0] == "MARKETING"


def test_loader_prefers_embedding_model(tmp_path, monkeypatch):
    from gmail.embed_model import EmbeddingClassifier

    monkeypatch.setattr(classify, "__file__", str(tmp_path / "classify.py"))
    embedding_path = tmp_path / "email_embedding_model.json"
    embedding_path.write_text("{}", encoding="utf-8")
    _write_model(tmp_path / "email_classifier_model.json")
    expected = Mock(name="embedding_classifier")
    loaded = []

    def load_embedding(path):
        loaded.append(path)
        return expected

    monkeypatch.setattr(EmbeddingClassifier, "load", load_embedding)
    assert classify._load_public_classifier() is expected
    assert loaded == [embedding_path]


def test_loader_does_not_use_legacy_filename(tmp_path, monkeypatch):
    monkeypatch.setattr(classify, "__file__", str(tmp_path / "classify.py"))
    _write_model(tmp_path / "models" / "email_classifier.json")
    assert classify._load_public_classifier() is None


def test_personal_prediction_takes_precedence_over_public(monkeypatch, tmp_path):
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(CategoryClassifier, "predict", lambda *args: ("PERSONAL", 0.95))
    public = Mock()
    public.predict.return_value = ("MARKETING", 0.99)
    result = _evaluate(MLClassificationEngine({"PERSONAL"}, public_classifier=public))
    assert (result.category, result.mode, result.source) == ("PERSONAL", "active", "personal")
    public.predict.assert_not_called()


def test_public_is_used_when_personal_abstains(monkeypatch, tmp_path, caplog):
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(CategoryClassifier, "predict", lambda *args: None)
    monkeypatch.setattr(classify, "__file__", str(tmp_path / "classify.py"))
    _write_model(tmp_path / "email_classifier_model.json")
    public = classify._load_public_classifier()
    caplog.set_level(logging.DEBUG, logger="gmail.ml_classifier")
    result = _evaluate(MLClassificationEngine({"MARKETING"}, public_classifier=public))
    assert (result.category, result.mode, result.source) == ("MARKETING", "active", "public")
    assert "outcome=abstain" in caplog.text and "source=personal" in caplog.text
    assert "outcome=prediction" in caplog.text and "source=public" in caplog.text


def test_public_works_if_personal_fails_and_still_obeys_safety(monkeypatch, tmp_path):
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(CategoryClassifier, "predict", Mock(side_effect=RuntimeError("personal unavailable")))
    public = Mock()
    public.predict.return_value = ("MARKETING", 0.95)
    engine = MLClassificationEngine({"MARKETING"}, public_classifier=public)
    assert _evaluate(engine, dmarc_failed=True) is None
    assert _evaluate(engine, protection_reason="protected") is None
    public.predict.assert_not_called()
    result = _evaluate(engine, generate_categories={"MARKETING"})
    assert (result.category, result.mode, result.source) == ("MARKETING", "shadow", "public")


def test_invalid_or_low_confidence_public_falls_through(monkeypatch, tmp_path):
    monkeypatch.setenv("GMAIL_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(CategoryClassifier, "predict", lambda *args: None)
    public = Mock()
    for prediction in [("MARKETING", 0.89), ("UNKNOWN", 0.99), None]:
        public.predict.return_value = prediction
        assert _evaluate(MLClassificationEngine({"MARKETING"}, public_classifier=public)) is None


def test_invalid_model_does_not_block_personal_or_llm(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(classify, "__file__", str(tmp_path / "classify.py"))
    (tmp_path / "email_classifier_model.json").write_text("invalid json", encoding="utf-8")
    assert classify._load_public_classifier() is None
    assert "continuing without it" in caplog.text
