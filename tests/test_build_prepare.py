import ast
import os
import subprocess
import sys

import pytest

from scripts.build_prepare import MAP_FILE, ROOT, load_map, prepare_source, rewrite_imports


def test_staged_project_imports_renamed_modules_without_changing_sources(tmp_path):
    source = tmp_path / "source"
    original = ROOT / "gmail" / "prompt_manager.py"
    original_contents = original.read_bytes()
    renames = prepare_source(ROOT, source)
    assert not (source / "training").exists()
    for module, replacement in renames.items():
        old = source.joinpath(*module.split(".")).with_suffix(".py")
        assert not old.exists()
        assert old.with_name(replacement + ".py").is_file()
    assert original.read_bytes() == original_contents
    for path in source.rglob("*.py"):
        ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    env = dict(os.environ, PYTHONPATH=str(source))
    mappings = [f"{module}={module.rpartition('.')[0]}.{replacement}"
                for module, replacement in renames.items()]
    subprocess.run(
        [sys.executable, "-c",
         "import importlib, sys\n"
         "import release_main, utils.trial_usage\n"
         "for mapping in sys.argv[1:]:\n"
         "    old, new = mapping.split('=')\n"
         "    importlib.import_module(new)\n"
         "    assert old not in sys.modules, old\n",
         *mappings],
        cwd=source, env=env, check=True,
    )


def test_rewrite_imports_is_package_aware_and_preserves_comments(tmp_path):
    path = tmp_path / "gmail" / "example.py"
    path.parent.mkdir()
    path.write_text(
        "from .prompt_manager import (Thing,)\n"
        "from other.prompt_manager import Other\n"
        "# from gmail.prompt_manager import Thing\n",
        encoding="utf-8",
    )
    rewrite_imports(path, tmp_path, {"gmail.prompt_manager": "_m3"})
    assert path.read_text(encoding="utf-8") == (
        "from ._m3 import (Thing,)\n"
        "from other.prompt_manager import Other\n"
        "# from gmail.prompt_manager import Thing\n"
    )


@pytest.mark.parametrize("statement", [
    "import gmail.prompt_manager",
    "from gmail import prompt_manager",
    "from gmail import *",
    'import importlib\nimportlib.import_module("gmail.prompt_manager")',
])
def test_unsupported_imports_fail_instead_of_producing_broken_build(tmp_path, statement):
    path = tmp_path / "example.py"
    path.write_text(statement, encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported|dynamic reference"):
        rewrite_imports(path, tmp_path, {"gmail.prompt_manager": "_m3"})


def test_invalid_manifest_and_existing_destination_fail(tmp_path):
    source = tmp_path / "src"
    (source / "gmail").mkdir(parents=True)
    (source / "gmail" / "generate.py").touch()
    manifest = tmp_path / "map.yaml"
    manifest.write_text("gmail/generate.py: _m1.py\n", encoding="utf-8")
    (source / "gmail" / "_m1.py").touch()
    with pytest.raises(ValueError, match="destination"):
        load_map(source, manifest)
    manifest.write_text("../generate.py: _m1.py\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid module mapping"):
        load_map(source, manifest)
    with pytest.raises(ValueError, match="already exists"):
        prepare_source(ROOT, tmp_path, MAP_FILE)
