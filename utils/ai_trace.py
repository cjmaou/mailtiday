"""Opt-in local stderr diagnostics; never normal log files or MCP stdout."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import json
import re
import sys
import threading
from typing import Iterator
import uuid

from utils.runtime_mode import source_trace_enabled

_lock = threading.Lock()
_SECRET_NAMES = (
    "authorization", "password", "app_password", "api_key", "access_token",
    "refresh_token", "client_secret", "encryption_key", "hmac", "token",
    "hmac_secret", "hmac_key", "private_key", "secret",
)
_SENSITIVE_VALUE = re.compile(
    r"""(?ix)(["']?(?:""" + "|".join(_SECRET_NAMES)
    + r""")["']?\s*[:=]\s*)(?:"[^"]*"|'[^']*'|[^\s,;}]+)"""
)
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*")
_URL_SECRET = re.compile(r"(?i)([?&](?:code|token|access_token|refresh_token|key)=)[^&\s]+")
_BOT_TOKEN = re.compile(r"\b\d{6,}:[A-Za-z0-9_-]{20,}\b")


def _redact(value: str) -> str:
    value = _SENSITIVE_VALUE.sub(r"\1[REDACTED]", value)
    value = _BEARER.sub("Bearer [REDACTED]", value)
    value = _URL_SECRET.sub(r"\1[REDACTED]", value)
    return _BOT_TOKEN.sub("[REDACTED]", value)


def _redacted(value):
    if isinstance(value, str):
        return _redact(value)
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if isinstance(key, str) and (
                key.casefold() in _SECRET_NAMES
                or any(key.casefold().endswith("_" + name) for name in _SECRET_NAMES)
            ) else _redacted(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_redacted(item) for item in value]
    return value


@dataclass
class RequestTrace:
    request_id: str
    backend: str
    model: str
    status: str = "success"


_request: ContextVar[RequestTrace | None] = ContextVar("mailtiday_ai_request", default=None)


def trace_event(event: str, **fields) -> None:
    if not source_trace_enabled():
        return
    request = _request.get()
    record = {
        "event": event,
        **({"request_id": request.request_id, "backend": request.backend, "model": request.model}
           if request is not None else {}),
        **fields,
    }
    with _lock:
        print("MAILTIDAY TRACE " + json.dumps(_redacted(record), ensure_ascii=True), file=sys.stderr, flush=True)


def trace_failure(status: str, **fields) -> None:
    request = _request.get()
    if request is not None:
        request.status = status
    trace_event("REQUEST FAILURE", status=status, **fields)


@contextmanager
def traced_request(backend: str, model: str) -> Iterator[RequestTrace]:
    request = RequestTrace(uuid.uuid4().hex, backend, model)
    token = _request.set(request)
    trace_event(
        "REQUEST START",
        warning="Source-only local trace: prompts and email inputs may contain private information.",
    )
    try:
        yield request
    except Exception as exc:
        trace_failure("error", error_type=type(exc).__name__)
        raise
    finally:
        trace_event("REQUEST END", status=request.status)
        _request.reset(token)
