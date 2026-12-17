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
from collections import Counter


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from utils.resource_bundle import MANIFEST_NAME, RESOURCE_NAMES, install_resource_bundle, validate_resource_directory
from utils.license import FREE_LICENSE_FILENAME, load_free_license
from gmail.account_auth import CLIENT_FILENAME, load_client_config
from scripts.build_prepare import prepare_source


DOCUMENT_NAMES = ("README.md", ".env.example")
SETUP_NAMES = ("setup.cmd",) if sys.platform == "win32" else ("setup.sh",)
PACKAGES = ("gmail", "utils", "learning", "llm", "service", "mcp_servers", "llama_cpp",
            "keyring.backends", "keyrings.alt", "google_auth_oauthlib", "google.auth", "google.oauth2")
FORBIDDEN_NAMES = frozenset({
    ".env", "config.env", "license.lic", "pro.lic", "license.json", "credentials.json",
    "token.json", "secret-dump.txt", "vault.json", "crypted_pass.cfg", "keyring_pass.cfg", FREE_LICENSE_FILENAME,
    "accounts.json", *RESOURCE_NAMES,
})
FORBIDDEN_SUFFIXES = frozenset({".py", ".pyc", ".pyo", ".gguf", ".pem", ".key", ".enc"})
FORBIDDEN_DIRECTORIES = frozenset({"tests", "testcase", "scripts", "secret", "doc", "docs"})

RELEASE_METADATA = {
    "company_name": "cyzm.ca",
    "product_name": "cyzm.ca",
    "app_name": "mailtiday",
    "description": "cyzm.ca Application",
    "version": "1.0.0.0",
    "target_os": "ubuntu-26",
}


def build_command(output_dir: Path, jobs: int, source_dir: Path = ROOT, lto: bool = True) -> list[str]:
    command = [
        sys.executable, "-m", "nuitka", "--mode=standalone", "--assume-yes-for-downloads",
        "--output-filename=mailtiday.exe" if sys.platform == "win32" else "--output-filename=mailtiday",
        f"--output-dir={output_dir}", f"--jobs={jobs}",
        f"--report={output_dir / 'compilation-report.xml'}",
        "--nofollow-import-to=tests,testcase,pytest,scripts,secret,doc,docs",
        f"--lto={'yes' if lto else 'no'}", "--python-flag=no_docstrings",
        "--include-module=main", "--include-module=master_orchestrator", "--include-module=telegram_agent",
    ]
    command.extend(f"--include-package={package}" for package in PACKAGES)
    command.extend(f"--include-data-files={ROOT / name}={name}" for name in DOCUMENT_NAMES)
    command.extend(f"--include-data-files={ROOT / 'release' / name}={name}" for name in SETUP_NAMES)
    command.append(f"--include-data-files={source_dir / 'resources.bundle'}=resources.bundle")
    command.append(f"--include-data-files={source_dir / FREE_LICENSE_FILENAME}={FREE_LICENSE_FILENAME}")
    command.append(f"--include-data-files={source_dir / CLIENT_FILENAME}={CLIENT_FILENAME}")
    command.append(str(source_dir / "release_main.py"))
    return command


def audit_distribution(directory: Path) -> None:
    if not directory.is_dir():
        raise ValueError(f"Distribution directory does not exist: {directory}")
    forbidden = []
    for path in directory.rglob("*"):
        relative = path.relative_to(directory)
        if any(part.lower() in FORBIDDEN_DIRECTORIES for part in relative.parts):
            forbidden.append(str(relative))
            continue
        if path.relative_to(directory).parts[-2:] == ("certifi", "cacert.pem"):
            continue
        intended_resource = relative.parent == Path("config") and path.name in (*RESOURCE_NAMES, MANIFEST_NAME)
        intended_resource = intended_resource or relative == Path(FREE_LICENSE_FILENAME)
        if path.is_file() and not intended_resource and (
            path.name.lower() in FORBIDDEN_NAMES or path.suffix.lower() in FORBIDDEN_SUFFIXES
        ):
            forbidden.append(str(relative))
    if forbidden:
        raise RuntimeError("Refusing to package sensitive/source files: " + ", ".join(sorted(forbidden)))
    if (directory / "config").exists():
        validate_resource_directory(directory / "config")
    if (directory / FREE_LICENSE_FILENAME).exists():
        load_free_license(directory / FREE_LICENSE_FILENAME)
    if (directory / CLIENT_FILENAME).exists():
        load_client_config(directory / CLIENT_FILENAME)
    if (directory / "resources.bundle").is_file():
        with tempfile.TemporaryDirectory(prefix="mailtiday-audit-resources-") as temporary:
            install_resource_bundle(directory / "resources.bundle", Path(temporary), require_complete=True)


def distribution_inventory(directory: Path) -> dict:
    files = [path for path in directory.rglob("*") if path.is_file()]
    counts = Counter(
        path.relative_to(directory).parts[0] if len(path.relative_to(directory).parts) > 1
        else "[root]" for path in files
    )
    return {
        "directory": str(directory.resolve()),
        "file_count": len(files),
        "files_by_top_level": dict(sorted(counts.items())),
        "root_files": sorted(path.name for path in files if path.parent == directory),
    }


def clean(output_dir: Path, artifact_dir: Path, include_artifacts: bool = False,
          dry_run: bool = False) -> list[Path]:
    """Remove the Nuitka build directory and, optionally, previously built release artifacts.

    Only touches ``output_dir`` and ``<artifact_dir>/mailtiday-*.zip[.sha256]``; never ROOT or its parents.
    """
    output_dir, artifact_dir = output_dir.resolve(), artifact_dir.resolve()
    if output_dir == ROOT or output_dir in ROOT.parents or output_dir == Path(output_dir.anchor):
        raise RuntimeError(f"Refusing to clean unsafe directory: {output_dir}")
    targets: list[Path] = [output_dir] if output_dir.exists() else []
    if include_artifacts and artifact_dir.is_dir():
        targets.extend(sorted(artifact_dir.glob("mailtiday-*.zip")))
        targets.extend(sorted(artifact_dir.glob("mailtiday-*.zip.sha256")))
    for target in targets:
        print(("Would remove: " if dry_run else "Removing: ") + str(target))
        if dry_run:
            continue
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        else:
            target.unlink()
    if not targets:
        print("Nothing to clean.")
    return targets


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Build a native MailTiday Nuitka standalone release on Ubuntu 26")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "build" / "nuitka")
    parser.add_argument("--artifact-dir", type=Path, default=ROOT / "dist")
    parser.add_argument("--jobs", type=int, default=min(os.cpu_count() or 2, 4))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-lto", action="store_true",
                        help="Disable link-time optimization (much lower RAM use and faster link)")
    parser.add_argument("--resource-bundle", type=Path,
                        help="Complete signed plaintext resource bundle to include in the release")
    parser.add_argument("--free-license", type=Path,
                        help="Existing issuer-signed static free.lic; issuance is never called during builds")
    parser.add_argument("--oauth-client", type=Path,
                        help="Publisher-owned Google Desktop public-client JSON (never user tokens)")
    parser.add_argument("--clean", action="store_true",
                        help="Remove the build output directory and exit (no build)")
    parser.add_argument("--clean-artifacts", action="store_true",
                        help="With --clean, also remove mailtiday-*.zip/.sha256 from --artifact-dir")
    parser.add_argument("--audit-dir", type=Path,
                        help="Audit an existing standalone directory and print its file inventory without building")
    args = parser.parse_args(argv)
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    if args.clean_artifacts and not args.clean:
        parser.error("--clean-artifacts requires --clean")
    if args.clean:
        clean(args.output_dir, args.artifact_dir, args.clean_artifacts, args.dry_run)
        return
    if args.audit_dir:
        directory = args.audit_dir.resolve()
        audit_distribution(directory)
        executable = directory / ("mailtiday.exe" if sys.platform == "win32" else "mailtiday")
        if not executable.is_file() or executable.stat().st_size == 0:
            parser.error(f"Not a completed standalone distribution: missing/empty {executable}")
        missing = [name for name in (*DOCUMENT_NAMES, *SETUP_NAMES, "resources.bundle", FREE_LICENSE_FILENAME, CLIENT_FILENAME)
                   if not (directory / name).is_file()]
        if missing:
            parser.error("Incomplete standalone distribution: missing " + ", ".join(missing))
        print(json.dumps(distribution_inventory(directory), indent=2))
        return
    output_dir = args.output_dir.resolve()
    missing = [name for name in DOCUMENT_NAMES if not (ROOT / name).is_file()]
    missing.extend(name for name in SETUP_NAMES if not (ROOT / "release" / name).is_file())
    if missing:
        parser.error("Missing release resources: " + ", ".join(missing))
    if args.dry_run:
        print(json.dumps({
            "release_metadata": RELEASE_METADATA,
            "command": build_command(output_dir, args.jobs, output_dir / "staged-source", not args.no_lto),
        }, indent=2))
        return
    if args.resource_bundle is None or not args.resource_bundle.is_file():
        parser.error("--resource-bundle must name a complete signed plaintext resource bundle")
    if args.free_license is None or not args.free_license.is_file():
        parser.error("--free-license must name an issuer-signed static Free license")
    load_free_license(args.free_license)
    if args.oauth_client is None or not args.oauth_client.is_file():
        parser.error("--oauth-client must name the publisher's Google Desktop public-client JSON")
    load_client_config(args.oauth_client)
    if (output_dir / "release_main.dist").exists():
        parser.error("Output already exists; choose a fresh --output-dir to avoid stale release files")
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="mailtiday-build-") as temporary:
        source_dir = Path(temporary) / "source"
        prepare_source(ROOT, source_dir)
        shutil.copyfile(args.resource_bundle, source_dir / "resources.bundle")
        shutil.copyfile(args.free_license, source_dir / FREE_LICENSE_FILENAME)
        shutil.copyfile(args.oauth_client, source_dir / CLIENT_FILENAME)
        load_free_license(source_dir / FREE_LICENSE_FILENAME)
        install_resource_bundle(source_dir / "resources.bundle", Path(temporary) / "verified-resources",
                                require_complete=True)
        command = build_command(output_dir, args.jobs, source_dir, not args.no_lto)
        env = dict(os.environ)
        env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
        env["PYTHONPATH"] = os.pathsep.join(
            [str(source_dir)] + [
                entry for entry in env.get("PYTHONPATH", "").split(os.pathsep)
                if entry and Path(entry).resolve() != ROOT
            ]
        )
        print("Release metadata:", json.dumps(RELEASE_METADATA))
        print("Build command:", " ".join(command))
        subprocess.run(command, cwd=source_dir, env=env, check=True)
    distribution = output_dir / "release_main.dist"
    executable = distribution / ("mailtiday.exe" if sys.platform == "win32" else "mailtiday")
    if not executable.is_file() or executable.stat().st_size == 0:
        raise RuntimeError(f"Nuitka did not produce the expected executable: {executable}")
    audit_distribution(distribution)
    print(json.dumps(distribution_inventory(distribution), indent=2))
    with tempfile.TemporaryDirectory(prefix="mailtiday-release-smoke-") as temporary:
        env = dict(os.environ)
        env["GMAIL_AGENT_DATA_DIR"] = temporary
        env["GMAIL_AGENT_CONFIG_FILE"] = str(Path(temporary) / ".env")
        subprocess.run([str(executable), "--smoke-test"], cwd=temporary, env=env, check=True)
    artifact_dir = args.artifact_dir.resolve()
    artifact_dir.mkdir(parents=True, exist_ok=True)
    name = f"mailtiday-{platform.system().lower()}-{platform.machine().lower()}"
    archive = Path(shutil.make_archive(str(artifact_dir / name), "zip", root_dir=distribution))
    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    archive.with_name(archive.name + ".sha256").write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    print(f"Release artifact: {archive}")


if __name__ == "__main__":
    main()