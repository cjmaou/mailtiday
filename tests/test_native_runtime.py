"""Opt-in real compiler evidence, separate from full production acceptance."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import pytest


@pytest.mark.skipif(
    os.getenv("MAILTIDAY_NATIVE_ACCEPTANCE") != "1" or sys.platform != "linux",
    reason="Opt-in Linux Nuitka verification: set MAILTIDAY_NATIVE_ACCEPTANCE=1; not a full release build.",
)
def test_real_compiled_parent_and_child_allow_operational_info(tmp_path):
    print("TEST: Compile actual release-policy modules with Nuitka, then run native parent and child.")
    print("EXPECTED: Compiled logging permits only operational INFO, warnings and errors; DEBUG and traces stay off.")
    with tempfile.TemporaryDirectory(dir=tmp_path, prefix="native-policy-") as directory:
        root = Path(directory)
        package = root / "utils"
        package.mkdir()
        (package / "__init__.py").write_text("")
        source = Path(__file__).resolve().parents[1]
        for name in ("runtime_mode.py", "ai_trace.py", "logging_setup.py"):
            shutil.copyfile(source / "utils" / name, package / name)
        probe = root / "runtime_probe.py"
        probe.write_text(
            "import json, logging, os, subprocess, sys, tempfile\n"
            "from pathlib import Path\n"
            "os.environ.update(GMAIL_AI_DEBUG_TRACE='1', GMAIL_AGENT_COMPILED='0', LOG_LEVEL='DEBUG')\n"
            "from utils.runtime_mode import application_executable, is_compiled_release, source_trace_enabled, enforce_release_logging\n"
            "from utils.ai_trace import trace_event\n"
            "from utils.logging_setup import configure_operational_handler\n"
            "handler = logging.StreamHandler(); configure_operational_handler(handler)\n"
            "logging.basicConfig(level=logging.INFO, handlers=[handler])\n"
            "enforce_release_logging()\n"
            "logging.debug('DEBUG_MUST_NOT_APPEAR')\n"
            "logging.info('INFO_MUST_NOT_APPEAR')\n"
            "logging.getLogger('mailtiday.email').info('EMAIL_SUMMARY')\n"
            "logging.warning('OPERATIONAL_WARNING')\n"
            "logging.error('OPERATIONAL_ERROR')\n"
            "trace_event('TRACE_MUST_NOT_APPEAR', value='synthetic')\n"
            "result = dict(compiled=is_compiled_release(), trace=source_trace_enabled())\n"
            "if '--child' not in sys.argv:\n"
            " os.chdir(tempfile.gettempdir())\n"
            " child = subprocess.run([application_executable(), '--child'], capture_output=True, text=True, check=True)\n"
            " assert 'DEBUG_MUST_NOT_APPEAR' not in child.stderr and 'INFO_MUST_NOT_APPEAR' not in child.stderr and 'MAILTIDAY TRACE' not in child.stderr\n"
            " assert 'EMAIL_SUMMARY' in child.stderr\n"
            " assert 'OPERATIONAL_WARNING' in child.stderr and 'OPERATIONAL_ERROR' in child.stderr\n"
            " result['child'] = json.loads(child.stdout)\n"
            "print(json.dumps(result))\n"
        )
        environment = dict(os.environ)
        environment["PATH"] = str(Path(sys.executable).parent) + os.pathsep + environment.get("PATH", "")
        build = subprocess.run([
            sys.executable, "-m", "nuitka", "--mode=onefile", "--jobs=1", "--lto=no",
            "--assume-yes-for-downloads", "--output-filename=runtime-probe",
            f"--output-dir={root / 'build'}", str(probe),
        ], cwd=root, env=environment, capture_output=True, text=True, timeout=600)
        assert build.returncode == 0, build.stderr[-12000:]
        executable = root / "build" / "runtime-probe"
        result = subprocess.run([str(executable)], capture_output=True, text=True, timeout=30, check=True)
        assert json.loads(result.stdout) == {
            "compiled": True, "trace": False, "child": {"compiled": True, "trace": False},
        }
        assert "OPERATIONAL_WARNING" in result.stderr
        assert "OPERATIONAL_ERROR" in result.stderr
        assert "DEBUG_MUST_NOT_APPEAR" not in result.stderr
        assert "INFO_MUST_NOT_APPEAR" not in result.stderr
        assert "EMAIL_SUMMARY" in result.stderr
        assert "MAILTIDAY TRACE" not in result.stderr
    print("RESULT: Actual compiled parent/child rejected debug overrides; this is not a model/Gmail/full-distribution acceptance test.")
