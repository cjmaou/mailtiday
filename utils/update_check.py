"""Background update checks and user-session notifications."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import getpass
import hashlib
from http.client import HTTPException
import json
import logging
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import threading
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import urlopen

from utils.file_lock import profile_file_lock
from utils.license import APP_MAJOR_VERSION, load_license
from utils.runtime_paths import resolve_data_dir

logger = logging.getLogger(__name__)
UPDATE_URL = "https://www.cyzm.ca/mailagent/updates.json"
WEBSITE = "https://www.cyzm.ca/mailagent/"
APP_VERSION = "1.0.0"
_VERSION = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
_worker_lock = threading.Lock()
_worker: threading.Thread | None = None


def _version(value: object) -> tuple[int, int, int]:
    if not isinstance(value, str) or not _VERSION.fullmatch(value):
        raise ValueError("invalid version")
    major, minor, patch = value.split(".")
    return int(major), int(minor), int(patch)


def _metadata() -> dict:
    with urlopen(UPDATE_URL, timeout=5) as response:
        final = urlsplit(response.geturl())
        if final.scheme != "https" or final.hostname != "www.cyzm.ca":
            raise ValueError("update metadata redirected outside the publisher website")
        raw = response.read(65537)
    if len(raw) > 65536:
        raise ValueError("update metadata is too large")
    document = json.loads(raw)
    if not isinstance(document, dict):
        raise ValueError("update metadata must be an object")
    _version(document.get("version"))
    date.fromisoformat(document["release_date"])
    eol = document.get("eol_major_versions", [])
    if not isinstance(eol, list) or any(type(value) is not int or value < 1 for value in eol):
        raise ValueError("invalid end-of-life major versions")
    return document


def _load(path: Path) -> dict:
    if not path.exists():
        return {}
    if path.stat().st_size > 65536:
        raise ValueError("update state is too large")
    state = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(state, dict):
        raise ValueError("invalid update state")
    return state


def _save(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as out:
            temporary = Path(out.name)
            json.dump(state, out, sort_keys=True)
            out.flush()
            os.fsync(out.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _notify(text: str) -> bool:
    if sys.platform == "win32":
        import ctypes
        session = ctypes.c_ulong()
        if not ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(session)) or session.value == 0:
            logger.debug("Update notification awaits an interactive Windows session")
            return False
        script = (
            "$ErrorActionPreference='Stop';"
            '[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime] > $null;'
            '$x=New-Object Windows.Data.Xml.Dom.XmlDocument;'
            "$x.LoadXml('<toast><visual><binding template=\"ToastText02\"><text id=\"1\">MailTiday</text>"
            "<text id=\"2\"></text></binding></visual></toast>');"
            '$x.GetElementsByTagName("text").Item(1).AppendChild($x.CreateTextNode($args[0])) > $null;'
            '$t=[Windows.UI.Notifications.ToastNotification]::new($x);'
            '[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("MailTiday").Show($t)'
        )
        command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script, text]
    elif sys.platform == "darwin":
        command = ["osascript", "-e", "on run argv", "-e",
                   'display notification (item 1 of argv) with title "MailTiday"', "-e", "end run", text]
    else:
        command = ["notify-send", "MailTiday", text]
    try:
        subprocess.run(command, check=True, timeout=10, capture_output=True)
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("Update notification could not be delivered: %s", exc)
        return False
    return True


def _log_windows_eol(text: str) -> bool:
    if sys.platform != "win32":
        return False
    try:
        import pywintypes
        import win32evtlog
        import win32evtlogutil
    except ImportError as exc:
        logger.warning("Windows Event Log is unavailable: %s", exc)
        return False
    try:
        win32evtlogutil.ReportEvent(
            "MailTiday", 1001, eventType=win32evtlog.EVENTLOG_WARNING_TYPE, strings=[text]
        )
    except (OSError, pywintypes.error) as exc:
        logger.warning("Could not write the EOL event: %s", exc)
        return False
    return True


def check_updates() -> None:
    """Check at most every 30 days and retry undelivered notices on each run."""
    root = resolve_data_dir()
    path = root / "update-state.json"
    now = datetime.now(timezone.utc)
    try:
        with profile_file_lock(root / "update-state.lock"):
            state = _load(path)
            last = state.get("last_success")
            last_attempt = state.get("last_attempt")
            due = not last or now >= datetime.fromisoformat(
                state.get("next_check") or (datetime.fromisoformat(last) + timedelta(days=30)).isoformat()
            )
            retry = not last_attempt or now - datetime.fromisoformat(last_attempt) >= timedelta(days=1)
            if due and retry:
                state["last_attempt"] = now.isoformat()
                try:
                    state["metadata"] = _metadata()
                except (OSError, URLError, HTTPException, ValueError, KeyError, TypeError) as exc:
                    logger.debug("Update check skipped: %s", exc)
                else:
                    state["last_success"] = now.isoformat()
                    state["next_check"] = (now + timedelta(days=29 + secrets.randbelow(3))).isoformat()
            document = state.get("metadata")
            if document:
                latest = document["version"]
                if _version(latest) > _version(APP_VERSION) and state.get("notified_version") != latest:
                    license_ = load_license()
                    eligible = (
                        not license_.licensed
                        or (int(latest.split(".")[0]) in license_.major_versions
                            and date.fromisoformat(document["release_date"]) <= license_.updates_until)
                    )
                    coverage = "" if eligible else " An update license may be required."
                    if _notify(f"Update available: v{latest}.{coverage} Eligible versions keep working. {WEBSITE}"):
                        state["notified_version"] = latest
                if (APP_MAJOR_VERSION in document.get("eol_major_versions", [])
                        and state.get("eol_notified_major") != APP_MAJOR_VERSION):
                    text = f"No further updates for this major version. Eligible versions keep working. {WEBSITE}"
                    if _notify(text):
                        state["eol_notified_major"] = APP_MAJOR_VERSION
                    elif (state.get("eol_event_logged_major") != APP_MAJOR_VERSION
                          and _log_windows_eol(text)):
                        state["eol_event_logged_major"] = APP_MAJOR_VERSION
            _save(path, state)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        logger.warning("Update check state is unavailable: %s", exc)


def start_update_checks() -> None:
    global _worker

    def run() -> None:
        while True:
            check_updates()
            threading.Event().wait(24 * 60 * 60)

    with _worker_lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=run, name="update-checks", daemon=True)
            _worker.start()


def register_windows_user_task(executable: str, arguments: str) -> None:
    """Run update checks in the signed-in user's session, not service Session 0."""
    import pythoncom
    import win32com.client
    from win32com.shell import pscon, propsys, shell

    appdata = os.environ.get("APPDATA")
    if not appdata:
        raise RuntimeError("The user's APPDATA directory is unavailable.")
    shortcut = Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "MailTiday.lnk"
    shortcut.parent.mkdir(parents=True, exist_ok=True)
    link = pythoncom.CoCreateInstance(
        shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink
    )
    persistence = link.QueryInterface(pythoncom.IID_IPersistFile)
    if shortcut.exists():
        persistence.Load(str(shortcut))
        existing, _ = link.GetPath(0)
        if os.path.normcase(os.path.abspath(existing)) != os.path.normcase(os.path.abspath(executable)):
            raise RuntimeError(f"Existing shortcut belongs to another application: {shortcut}")
    link.SetPath(executable)
    link.SetDescription("MailTiday")
    properties = link.QueryInterface(propsys.IID_IPropertyStore)
    properties.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType("MailTiday", pythoncom.VT_LPWSTR))
    properties.Commit()
    persistence.Save(str(shortcut), 0)
    scheduler = win32com.client.Dispatch("Schedule.Service")
    scheduler.Connect()
    root = scheduler.GetFolder("\\")
    task = scheduler.NewTask(0)
    task.RegistrationInfo.Description = "MailTiday update checks and notifications"
    task.Settings.StartWhenAvailable = True
    task.Settings.MultipleInstances = 2
    task.Principal.UserId = getpass.getuser()
    task.Principal.LogonType = 3
    trigger = task.Triggers.Create(1)
    trigger.StartBoundary = (datetime.now() + timedelta(minutes=1)).replace(microsecond=0).isoformat()
    trigger.Repetition.Interval = "PT1H"
    action = task.Actions.Create(0)
    action.Path = executable
    action.Arguments = arguments
    identity = f"{os.environ.get('USERDOMAIN', '')}\\{getpass.getuser()}"
    suffix = hashlib.sha256(identity.casefold().encode()).hexdigest()[:12]
    root.RegisterTaskDefinition(f"MailTiday-Updates-{suffix}", task, 6, None, None, 3)
