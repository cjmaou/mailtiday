from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from types import SimpleNamespace

import pytest

from gmail.collect import collect_results
from utils.logging_setup import setup_logging


@pytest.fixture
def configured_logging(monkeypatch, tmp_path):
    import main
    from utils import runtime_mode

    root = logging.getLogger()
    old_handlers, old_level = root.handlers[:], root.level
    old_disable = root.manager.disable
    names = ("httpx", "telegram", "telegram.ext", "httpcore", "urllib3", "imapclient", "imaplib", "gtts")
    old_levels = {name: logging.getLogger(name).level for name in names}
    monkeypatch.setattr(main, "is_compiled_release", lambda: False)
    monkeypatch.setattr(runtime_mode, "is_compiled_release", lambda: False)
    logging.disable(logging.NOTSET)

    def configure(level=None):
        if level is None:
            monkeypatch.delenv("LOG_LEVEL", raising=False)
        else:
            monkeypatch.setenv("LOG_LEVEL", level)
        path = tmp_path / "app.log"
        main._configure_logging(SimpleNamespace(log_file=path))
        setup_logging(path)
        return path

    yield configure
    for handler in root.handlers:
        if handler not in old_handlers:
            handler.close()
    root.handlers[:] = old_handlers
    root.setLevel(old_level)
    logging.disable(old_disable)
    for name, level in old_levels.items():
        logging.getLogger(name).setLevel(level)


def _item(mid, *, category="MARKETING", action="read", **kwargs):
    return {"id": mid, "sender": "Private <private@example.com>", "subject": "private subject",
            "category": category.lower(), "primary_category": category, "action": action, **kwargs}


def test_default_info_is_one_safe_line_per_email_in_console_and_file(configured_logging, capsys):
    path = configured_logging()
    assert logging.getLogger().level == logging.INFO
    logging.getLogger("gmail.internal").info("private implementation info")
    logging.getLogger("gmail.internal").debug("private implementation debug")
    logging.getLogger("third.party").info("third party implementation info")
    logging.getLogger("gmail.internal").warning("operational warning")
    collect_results({"classified": [_item("123.456", marked_read=True),
                                   _item("789", action="keep", receipt_saved=False)]})
    for handler in logging.getLogger().handlers:
        handler.flush()
    output = capsys.readouterr().out
    file_output = path.read_text(encoding="utf-8")
    for text in (output, file_output):
        assert len([line for line in text.splitlines() if "Email id=" in line]) == 2
        assert "id=123.456 category=MARKETING action=READ read=yes receipt=n/a" in text
        assert "id=789 category=MARKETING action=KEEP read=not_confirmed receipt=not_saved" in text
        assert "operational warning" in text
        assert "private implementation" not in text and "third party implementation" not in text
        assert "gmail.collect" not in text and "gmail.internal" not in text
        assert "private subject" not in text and "private@example.com" not in text


def test_debug_shows_diagnostics_and_module_names(configured_logging, capsys):
    path = configured_logging("DEBUG")
    logging.getLogger("gmail.internal").debug("implementation debug")
    collect_results({"classified": [_item("1")]})
    for handler in logging.getLogger().handlers:
        handler.flush()
    for text in (capsys.readouterr().out, path.read_text(encoding="utf-8")):
        assert "gmail.internal | implementation debug" in text
        assert "gmail.collect | gmail.collect" in text
        assert "Email id=1" in text


def test_imap_protocol_debug_is_suppressed_even_in_debug_mode(configured_logging, capsys):
    path = configured_logging("DEBUG")
    logging.getLogger("imapclient.imaplib").debug(
        "https://accounts.google.com/AccountChooser?Email=3Dhyaubry@gmail"
    )
    for handler in logging.getLogger().handlers:
        handler.flush()
    output = capsys.readouterr().out + path.read_text(encoding="utf-8")
    assert "AccountChooser" not in output
    assert logging.getLogger("imapclient.imaplib").getEffectiveLevel() >= logging.WARNING


def test_gtts_debug_output_is_suppressed_even_in_debug_mode(configured_logging, capsys):
    path = configured_logging("DEBUG")
    logging.getLogger("gtts.tts").debug("private spoken message text from TTS diagnostics")
    logging.getLogger("gtts.lang").debug("verbose language lookup details")
    for handler in logging.getLogger().handlers:
        handler.flush()
    output = capsys.readouterr().out + path.read_text(encoding="utf-8")
    assert "private spoken message text" not in output
    assert "language lookup details" not in output
    assert logging.getLogger("gtts.tts").getEffectiveLevel() >= logging.WARNING


def test_untrusted_fields_cannot_inject_or_leak_into_info(configured_logging, capsys):
    configured_logging()
    collect_results({"classified": [_item("12\ninjected secret", category="bad\ncategory", action="evil\nread")]})
    output = capsys.readouterr().out
    lines = [line for line in output.splitlines() if "Email id=" in line]
    assert len(lines) == 1
    assert "id=unknown category=UNKNOWN action=UNKNOWN" in lines[0]
    assert "injected secret" not in output and "bad\ncategory" not in output


def test_service_mode_uses_the_same_quiet_info_policy(monkeypatch, configured_logging, tmp_path):
    from service import core

    configured_logging()
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    monkeypatch.delenv("SERVICE_DEBUG", raising=False)
    path = tmp_path / "service.log"
    replaced_handlers = logging.getLogger().handlers[:]
    core.configure_logging(SimpleNamespace(log_file=path, base_dir=tmp_path))
    for handler in replaced_handlers:
        handler.close()
    logging.getLogger("service.internal").info("hidden service internals")
    collect_results({"classified": [_item("42")]})
    for handler in logging.getLogger().handlers:
        handler.flush()
    text = path.read_text(encoding="utf-8")
    assert "Email id=42" in text
    assert "hidden service internals" not in text
    assert "gmail.collect" not in text


def test_service_log_rotates_and_retains_only_three_backups(monkeypatch, configured_logging, tmp_path):
    from service import core

    configured_logging()
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    monkeypatch.delenv("SERVICE_DEBUG", raising=False)
    path = tmp_path / "service.log"
    replaced_handlers = logging.getLogger().handlers[:]
    core.configure_logging(SimpleNamespace(log_file=path, base_dir=tmp_path))
    for handler in replaced_handlers:
        handler.close()

    handlers = [h for h in logging.getLogger().handlers if isinstance(h, RotatingFileHandler)]
    assert len(handlers) == 1
    handler = handlers[0]
    assert handler.maxBytes == 5_000_000
    assert handler.backupCount == 3
    # Lower the limit in the test to exercise several rollovers without large files.
    handler.maxBytes = 160
    for i in range(10):
        logging.getLogger("mailtiday.email").info("Email id=%02d %s", i, "x" * 45)
    handler.flush()

    files = sorted(tmp_path.glob("service.log*"))
    assert {p.name for p in files} == {"service.log", "service.log.1", "service.log.2", "service.log.3"}
    assert "id=09" in path.read_text(encoding="utf-8")
    assert all("id=00" not in p.read_text(encoding="utf-8") for p in files)


@pytest.mark.parametrize("mode", ["application", "service"])
@pytest.mark.parametrize("override", ["DEBUG", "CRITICAL"])
def test_release_logs_only_operational_info_and_ignores_level_override(
    monkeypatch, configured_logging, tmp_path, capsys, mode, override
):
    import main
    from service import core
    from utils import runtime_mode

    configured_logging()
    monkeypatch.setattr(main, "is_compiled_release", lambda: True)
    monkeypatch.setattr(core, "is_compiled_release", lambda: True)
    monkeypatch.setattr(runtime_mode, "is_compiled_release", lambda: True)
    monkeypatch.setenv("LOG_LEVEL", override)
    monkeypatch.delenv("SERVICE_DEBUG", raising=False)
    replaced_handlers = logging.getLogger().handlers[:]
    path = tmp_path / "release.log"
    settings = SimpleNamespace(log_file=path, base_dir=tmp_path)
    if mode == "application":
        main._configure_logging(settings)
        setup_logging(path)
    else:
        core.configure_logging(settings)
    for handler in replaced_handlers:
        handler.close()

    assert logging.getLogger().level == logging.INFO
    logging.getLogger("gmail.internal").info("hidden internal info")
    logging.getLogger("gmail.internal").debug("hidden debug")
    logging.getLogger("gmail.internal").warning("visible warning")
    collect_results({"classified": [_item("42")]})
    for handler in logging.getLogger().handlers:
        handler.flush()
    text = path.read_text(encoding="utf-8")
    assert "Email id=42" in text and "visible warning" in text
    assert "hidden internal info" not in text and "hidden debug" not in text
    if mode == "application":
        output = capsys.readouterr().out
        assert "Email id=42" in output and "visible warning" in output
        assert "hidden internal info" not in output and "hidden debug" not in output
