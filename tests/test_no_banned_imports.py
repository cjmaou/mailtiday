"""Guards for the refactor: no ui module, no langgraph/langchain anywhere, py3.9-safe modules."""
from __future__ import annotations

import ast
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", "node_modules"}
BANNED = {"langgraph", "langchain", "langchain_community", "ui"}


def project_python_files():
    for path in ROOT.rglob("*.py"):
        if not SKIP_DIRS.intersection(path.relative_to(ROOT).parts) and "site-packages" not in path.parts:
            yield path


def imported_roots(path):
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError):
        return set()
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def test_no_module_imports_ui_or_langgraph():
    offenders = {}
    for path in project_python_files():
        hit = imported_roots(path) & BANNED
        if hit:
            offenders[str(path.relative_to(ROOT))] = sorted(hit)
    assert not offenders, offenders


def test_ui_package_and_launcher_are_gone():
    assert not (ROOT / "ui").exists()
    assert not (ROOT / "run_ui.py").exists()


def test_requirements_do_not_list_removed_dependencies():
    lines = [l.split("#")[0].strip().lower() for l in (ROOT / "requirements.txt").read_text().splitlines()]
    assert not [l for l in lines if l.startswith(("langgraph", "langchain"))]
    assert any(l.startswith("mcp>=2,<3") for l in lines)


def test_requirements_have_no_duplicate_packages():
    names = [re.split(r"[<>=!;\[ ]", l.strip(), maxsplit=1)[0].lower().replace("_", "-")
             for l in (ROOT / "requirements.txt").read_text().splitlines()
             if l.strip() and not l.strip().startswith("#")]
    assert len(names) == len(set(names)), sorted({n for n in names if names.count(n) > 1})


def test_secret_dump_is_gitignored():
    try:
        result = subprocess.run(["git", "check-ignore", "-q", "secret/secret-dump.txt"], cwd=ROOT)
    except OSError:
        pytest.skip("git unavailable")
    if result.returncode == 128:
        pytest.skip("not a git checkout")
    assert result.returncode == 0


@pytest.mark.parametrize("name", ["gmail/graph.py", "master_orchestrator.py", "scripts/add_template_categories.py"])
def test_refactored_modules_use_future_annotations(name):
    tree = ast.parse((ROOT / name).read_text(encoding="utf-8"))
    assert any(isinstance(n, ast.ImportFrom) and n.module == "__future__" for n in tree.body)
