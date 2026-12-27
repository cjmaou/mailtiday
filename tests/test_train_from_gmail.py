from types import SimpleNamespace

from gmail import train_from_gmail


def test_list_displays_saved_features_without_fetching_gmail(monkeypatch, tmp_path, capsys):
    database = tmp_path / "learning" / "memory.db"
    database.parent.mkdir()
    database.touch()

    class FakeClassifier:
        def __init__(self, *, account_id):
            assert account_id == "profile"
            self._memory = SimpleNamespace(
                read=lambda kind: {
                    "sample-key": {"y": "RECEIPTS", "f": ["s:invoice", "d:example.com"]}
                }
            )

    monkeypatch.setattr(train_from_gmail, "resolve_memory_path", lambda: database)
    monkeypatch.setattr(train_from_gmail, "CategoryClassifier", FakeClassifier)
    monkeypatch.setattr(
        train_from_gmail,
        "fetch_labelled",
        lambda: (_ for _ in ()).throw(AssertionError("--list must not fetch Gmail")),
    )
    monkeypatch.setattr("sys.argv", ["train_from_gmail", "--list"])

    train_from_gmail.main()

    output = capsys.readouterr().out
    assert "1 example(s)" in output
    assert str(database) in output
    assert "RECEIPTS" in output
    assert "d:example.com, s:invoice" in output
