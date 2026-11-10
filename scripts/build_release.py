from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
RESOURCE_NAMES = (
    "100.enc", "200.enc", "300.enc", "400.enc", "500.enc", "600.enc", "700.enc",
    "categories.enc", "fallback.enc", "lookup.enc", "prompt_template.enc",
)
DOCUMENT_NAMES = (
    "README.md", "docs/LICENSING.md", "docs/RELEASES.md",
    "docs/ARCHITECTURE.md", "docs/ARCHITECTURE_MCP.md",
)
PACKAGES = ("gmail", "utils", "learning", "llm", "service", "mcp_servers", "llama_cpp",
            "keyring.backends", "keyrings.alt")
FORBIDDEN_NAMES = frozenset({"config.env", "license.lic", "license.json", "credentials.json",
                             "token.json", "secret-dump.txt", "categories.yaml", "prompt_template.txt"})
FORBIDDEN_SUFFIXES = frozenset({".py", ".pyc", ".pyo", ".gguf", ".pem", ".key"})


def build_command(output_dir: Path, jobs: int) -> list[str]:
    command = [
        sys.executable, "-m", "nuitka", "--mode=standalone", "--assume-yes-for-downloads",
        "--output-filename=mailtiday.exe" if sys.platform == "win32" else "--output-filename=mailtiday",
        f"--output-dir={output_dir}", f"--jobs={jobs}",
        f"--report={output_dir / 'compilation-report.xml'}",
        f"--user-package-configuration-file={ROOT / 'release' / 'llama.nuitka-package.config.yml'}",
        "--nofollow-import-to=tests,pytest,scripts,secret",
        "--include-module=main", "--include-module=master_orchestrator", "--include-module=telegram_agent",
    ]
    command.extend(f"--include-package={package}" for package in PACKAGES)
    command.extend(
        f"--include-data-files={ROOT / 'config' / name}=resources/config/{name}"
        for name in RESOURCE_NAMES
    )
    command.extend(f"--include-data-files={ROOT / name}={name}" for name in DOCUMENT_NAMES)
    command.append(str(ROOT / "release_main.py"))
    return command


def audit_distribution(directory: Path) -> None:
    forbidden = []
    for path in directory.rglob("*"):
        if path.relative_to(directory).parts[-2:] == ("certifi", "cacert.pem"):
            continue
        if path.is_file() and (path.name.lower() in FORBIDDEN_NAMES or path.suffix.lower() in FORBIDDEN_SUFFIXES):
            forbidden.append(str(path.relative_to(directory)))
    if forbidden:
        raise RuntimeError("Refusing to package sensitive/source files: " + ", ".join(sorted(forbidden)))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Build a native MailTiday Nuitka standalone release on this OS/architecture")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "build" / "nuitka")
    parser.add_argument("--artifact-dir", type=Path, default=ROOT / "dist")
    parser.add_argument("--jobs", type=int, default=min(os.cpu_count() or 2, 4))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    output_dir = args.output_dir.resolve()
    command = build_command(output_dir, args.jobs)
    missing = [name for name in RESOURCE_NAMES if not (ROOT / "config" / name).is_file()]
    missing.extend(name for name in DOCUMENT_NAMES if not (ROOT / name).is_file())
    if missing:
        parser.error("Missing release resources: " + ", ".join(missing))
    if args.dry_run:
        print(json.dumps(command, indent=2))
        return
    if (output_dir / "release_main.dist").exists():
        parser.error("Output already exists; choose a fresh --output-dir to avoid stale release files")
    output_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(command, cwd=ROOT, check=True)
    distribution = output_dir / "release_main.dist"
    executable = distribution / ("mailtiday.exe" if sys.platform == "win32" else "mailtiday")
    if not executable.is_file():
        raise RuntimeError(f"Nuitka did not produce the expected executable: {executable}")
    audit_distribution(distribution)
    with tempfile.TemporaryDirectory(prefix="mailtiday-release-smoke-") as temporary:
        env = dict(os.environ)
        env["GMAIL_AGENT_DATA_DIR"] = temporary
        env["GMAIL_AGENT_CONFIG_FILE"] = str(Path(temporary) / "config.env")
        subprocess.run([str(executable), "--smoke-test"], cwd=temporary, env=env, check=True)
    artifact_dir = args.artifact_dir.resolve()
    artifact_dir.mkdir(parents=True, exist_ok=True)
    name = f"mailtiday-{platform.system().lower()}-{platform.machine().lower()}"
    archive = Path(shutil.make_archive(str(artifact_dir / name), "zip" if sys.platform == "win32" else "gztar", root_dir=distribution))
    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    archive.with_name(archive.name + ".sha256").write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    print(f"Release artifact: {archive}")


if __name__ == "__main__":
    main()