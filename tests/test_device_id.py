import pytest

from utils import license as licensing


def test_macos_device_id_ignores_changing_registry_properties(monkeypatch):
    monkeypatch.setattr(licensing.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(licensing.platform, "node", lambda: "original-host")
    monkeypatch.setattr(licensing.platform, "machine", lambda: "arm64")
    uuid = "01234567-89AB-CDEF-0123-456789ABCDEF"
    outputs = iter([
        f'"IOPlatformUUID" = "{uuid}"\n"IOBusyInterest" = 1',
        f'"IOPlatformUUID" = "{uuid}"\n"IOBusyInterest" = 2',
    ])
    monkeypatch.setattr(licensing.subprocess, "check_output", lambda *args, **kwargs: next(outputs))
    first = licensing.current_device_id()
    monkeypatch.setattr(licensing.platform, "node", lambda: "renamed-host")
    monkeypatch.setattr(licensing.platform, "machine", lambda: "x86_64")
    assert licensing.current_device_id() == first


@pytest.mark.parametrize("output", [
    '"unrelated" = "value"',
    '"IOPlatformUUID" = "not-a-uuid"',
    '"IOPlatformUUID" = "00000000-0000-0000-0000-000000000000"',
])
def test_macos_missing_or_invalid_uuid_fails_closed(monkeypatch, output):
    monkeypatch.setattr(licensing.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(licensing.subprocess, "check_output", lambda *args, **kwargs: output)
    with pytest.raises(licensing.LicenseError, match="platform UUID"):
        licensing.current_device_id()
