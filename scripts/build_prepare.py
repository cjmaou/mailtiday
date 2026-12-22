"""Prepare an isolated release source tree with selected module filenames renamed."""
from __future__ import annotations

import argparse
import ast
import keyword
import re
import shutil
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
MAP_FILE = ROOT / "release" / "obfuscation_map.yaml"
SOURCE_FILES = ("release_main.py", "main.py", "master_orchestrator.py", "telegram_agent.py")
SOURCE_PACKAGES = ("gmail", "utils", "learning", "llm", "service", "mcp_servers", "providers")


def load_map(source: Path, map_file: Path) -> dict[str, str]:
    raw = yaml.safe_load(map_file.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not raw:
        raise ValueError(f"Expected a non-empty module map in {map_file}")
    result: dict[str, str] = {}
    destinations: set[Path] = set()
    for original, renamed in raw.items():
        if not isinstance(original, str) or not isinstance(renamed, str):
            raise ValueError("Module map paths and names must be strings")
        path = Path(original)
        name = Path(renamed)
        if (path.is_absolute() or len(path.parts) != 2 or path.parts[0] not in SOURCE_PACKAGES
                or path.suffix != ".py" or not path.stem.isidentifier() or keyword.iskeyword(path.stem)
                or path.name == "__init__.py" or name.name != renamed
                or name.suffix != ".py" or not name.stem.isidentifier() or keyword.iskeyword(name.stem)):
            raise ValueError(f"Invalid module mapping: {original!r} -> {renamed!r}")
        old_file = source / path
        new_file = old_file.with_name(renamed)
        if not old_file.is_file():
            raise ValueError(f"Mapped source file does not exist: {old_file}")
        if new_file.exists() or new_file in destinations:
            raise ValueError(f"Mapped destination already exists or is duplicated: {new_file}")
        destinations.add(new_file)
        result[".".join(path.with_suffix("").parts)] = name.stem
    return result


def rewrite_imports(path: Path, root: Path, renames: dict[str, str]) -> None:
    text = path.read_text(encoding="utf-8")
    tree = ast.parse(text, filename=str(path))
    lines = text.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    package = ".".join(path.relative_to(root).parts[:-1])
    edits: list[tuple[int, int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if any(alias.name == module or alias.name.startswith(module + ".") for module in renames):
                    raise ValueError(f"{path}:{node.lineno}: unsupported import of {alias.name}; use a from import")
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                parts = package.split(".") if package else []
                if node.level > len(parts):
                    continue
                base = parts[:len(parts) - node.level + 1]
                module = ".".join(base + ([node.module] if node.module else []))
            else:
                module = node.module or ""
            for alias in node.names:
                if (f"{module}.{alias.name}" in renames
                        or alias.name == "*" and any(name.startswith(module + ".") for name in renames)):
                    raise ValueError(f"{path}:{node.lineno}: unsupported package import of {alias.name}; use a from module import")
            if module in renames:
                line = lines[node.lineno - 1]
                start = offsets[node.lineno - 1] + len(line.encode("utf-8")[:node.col_offset].decode("utf-8"))
                match = re.match(r"from\s+([.\w]+)\s+import\b", text[start:])
                if not match:
                    raise ValueError(f"{path}:{node.lineno}: unsupported from import syntax for {module}")
                spelling = match.group(1)
                old_stem = module.rsplit(".", 1)[-1]
                end = start + match.end(1)
                edits.append((end - len(old_stem), end, renames[module]))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in renames:
            raise ValueError(f"{path}:{node.lineno}: dynamic reference to renamed module {node.value}")
    for start, end, replacement in sorted(edits, reverse=True):
        text = text[:start] + replacement + text[end:]
    if edits:
        path.write_text(text, encoding="utf-8")


def prepare_source(source: Path, destination: Path, map_file: Path = MAP_FILE) -> dict[str, str]:
    source = source.resolve()
    destination = destination.resolve()
    if destination.exists():
        raise ValueError(f"Staging destination already exists: {destination}")
    renames = load_map(source, map_file)
    destination.mkdir(parents=True)
    for name in SOURCE_FILES:
        shutil.copy2(source / name, destination / name)
    for name in SOURCE_PACKAGES:
        shutil.copytree(source / name, destination / name,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"))
    for path in destination.rglob("*.py"):
        rewrite_imports(path, destination, renames)
    for module, new_name in renames.items():
        old_file = destination.joinpath(*module.split(".")).with_suffix(".py")
        old_file.rename(old_file.with_name(new_name + ".py"))
    return renames


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True,
                        help="New directory for the staged source tree")
    args = parser.parse_args()
    renames = prepare_source(ROOT, args.output_dir)
    print(f"Prepared {len(renames)} renamed modules in {args.output_dir}")


if __name__ == "__main__":
    main()
