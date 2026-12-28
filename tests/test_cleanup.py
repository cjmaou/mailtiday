from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.fixture
def cleanup_project(tmp_path):
    root = tmp_path / "projects with spaces" / "mailtiday"
    (root / "scripts").mkdir(parents=True)
    (root / "gmail").mkdir()
    (root / "main.py").touch()
    (root / "__init__.py").touch()
    for relative in (
        "gmail/__init__.py",
        "learning/__init__.py",
        "providers/__init__.py",
        "providers/imap/__init__.py",
        "providers/outlook/__init__.py",
        "service/__init__.py",
        "tests/__init__.py",
        "utils/__init__.py",
    ):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    source = Path(__file__).resolve().parents[1] / "scripts" / "cleanup.sh"
    shutil.copy2(source, root / "scripts" / "cleanup.sh")
    return root


def test_cleanup_removes_generated_files_and_preserves_user_files(cleanup_project, tmp_path):
    root = cleanup_project
    generated = [
        "gmail/__pycache__/module.cpython-312.pyc",
        ".pytest_cache/v/cache/nodeids",
        ".mypy_cache/cache.json",
        ".ruff_cache/cache",
        ".tox/test/state",
        ".cache/cache",
        "mailtiday.egg-info/PKG-INFO",
        "gmail/module.pyo",
        "gmail/work.tmp",
        "gmail/work.temp",
        "gmail/module.py~",
        ".coverage",
        ".coverage.host.123",
        "download:Zone.Identifier",
        "build/output.bin",
        "dist/release.bin",
        "tmp/nested/work",
        "temp/work",
        "htmlcov/index.html",
    ]
    preserved = [
        "main.py", "gmail/source.py", ".env", ".env.example",
        "config/categories.enc", "license.lic", "data/receipts/receipt.pdf",
        "cache/processed_emails.json", "logs/agent.log",
        "config.bak_20261210", "categories.enc.backup",
        ".git/index", ".github/workflows/test.yml", ".vscode/settings.json",
        ".venv/lib/__pycache__/dependency.pyc", "venv/lib/dependency.pyc",
        "env/lib/dependency.pyc", "node_modules/package/cache.tmp",
    ]
    for relative in generated + preserved:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("test data", encoding="utf-8")
    outside = tmp_path / "outside.tmp"
    outside.write_text("outside", encoding="utf-8")
    (root / "external").symlink_to(tmp_path, target_is_directory=True)
    (root / ".cache" / "external").symlink_to(outside)

    for _ in range(2):
        subprocess.run(["bash", str(root / "scripts" / "cleanup.sh")],
                       cwd=tmp_path, check=True, capture_output=True, text=True)

    assert all(not (root / relative).exists() for relative in generated)
    assert all((root / relative).is_file() for relative in preserved)
    assert not (root / "gmail" / "__pycache__").exists()
    assert outside.read_text() == "outside"
    assert (root / "external").is_symlink()


def test_cleanup_refuses_unrecognized_directory(cleanup_project):
    root = cleanup_project
    (root / "main.py").unlink()
    temporary = root / "keep.tmp"
    temporary.touch()

    result = subprocess.run(["bash", str(root / "scripts" / "cleanup.sh")],
                            capture_output=True, text=True)

    assert result.returncode != 0
    assert "Refusing cleanup" in result.stderr
    assert temporary.exists()


def test_cleanup_does_not_touch_sibling_repositories(cleanup_project, tmp_path):
    root = cleanup_project.parent
    preserved = [
        ".pytest_cache/v/cache/nodeids",
        "__pycache__/test_webhook.cpython-312.pyc",
        "mailtiday-free/__pycache__/free_license_agent.cpython-312.pyc",
        "mailtiday-free/tests/__pycache__/test_generator.cpython-312-pytest.pyc",
        "mailtiday-pro/src/mailtiday_pro_issuer/__pycache__/app.cpython-312.pyc",
        "mailtiday-pro/.pytest_cache/v/cache/nodeids",
        "mailtiday-pro/tests/work.tmp",
        "venv/lib/__pycache__/dependency.pyc",
        "mailtiday-pro/.venv/lib/__pycache__/dependency.pyc",
        "mailtiday-pro/.venv/lib/package.dist-info/METADATA",
        "mailtiday-pro/.venv/lib/library.so",
        "mailtiday-pro/.env",
        "mailtiday-pro/src/mailtiday_pro_issuer/app.py",
        "mailtiday-pro/data/pro_licenses.sqlite3",
        "mailtiday-free/license.lic",
        "mailtiday-pro/license_revoke/third_party/nlohmann/json.hpp",
        ".git/index", ".github/workflows/test.yml", ".vscode/settings.json",
    ]
    for relative in preserved:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("test data", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.tmp").touch()
    (root / "external-project").symlink_to(outside, target_is_directory=True)

    subprocess.run(["bash", str(cleanup_project / "scripts" / "cleanup.sh")],
                   cwd=tmp_path, check=True, capture_output=True, text=True)

    assert all((root / relative).is_file() for relative in preserved)
    assert (outside / "keep.tmp").is_file()


def test_cleanup_refuses_missing_package_markers(cleanup_project):
    root = cleanup_project
    marker = root / "providers" / "outlook" / "__init__.py"
    marker.unlink()
    temporary = root / "keep.tmp"
    temporary.touch()

    result = subprocess.run(["bash", str(root / "scripts" / "cleanup.sh")],
                            capture_output=True, text=True)

    assert result.returncode != 0
    assert "required file missing: providers/outlook/__init__.py" in result.stderr
    assert temporary.exists()


def test_userhome_cleanup_dry_run_then_apply(tmp_path):
    root = tmp_path / ".gmail_agent"
    (root / "templates").mkdir(parents=True)
    (root / "cache").mkdir()
    (root / "learning").mkdir()
    (root / "templates" / "learning_data.json").write_text("legacy", encoding="utf-8")
    (root / "cache" / "processed_emails.json").write_text("{}", encoding="utf-8")
    tracker = root / "cache" / "tracker_email.json"
    tracker.write_text('{"emails": {}}', encoding="utf-8")
    memory = root / "learning" / "memory.db"
    memory.write_text("sqlite", encoding="utf-8")

    script = Path(__file__).resolve().parents[1] / "scripts" / "userhome_cleanup.sh"

    dry_run = subprocess.run(["bash", str(script), "--root", str(root)],
                             capture_output=True, text=True)
    assert dry_run.returncode == 0
    assert "Dry run" in dry_run.stdout
    assert (root / "templates" / "learning_data.json").exists()

    applied = subprocess.run(["bash", str(script), "--root", str(root), "--apply", "--yes"],
                             capture_output=True, text=True)
    assert applied.returncode == 0
    assert not (root / "templates").exists()
    assert not (root / "cache" / "processed_emails.json").exists()
    assert tracker.exists()
    assert memory.exists()


def test_userhome_cleanup_refuses_apply_without_confirmation(tmp_path):
    root = tmp_path / ".gmail_agent"
    (root / "templates").mkdir(parents=True)
    script = Path(__file__).resolve().parents[1] / "scripts" / "userhome_cleanup.sh"

    result = subprocess.run(["bash", str(script), "--root", str(root), "--apply"],
                            input="n\n", capture_output=True, text=True)

    assert result.returncode != 0
    assert "without --yes in a non-interactive shell" in result.stderr
    assert (root / "templates").exists()
