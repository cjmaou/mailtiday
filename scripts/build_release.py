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

from utils.resource_bundle import RESOURCE_NAMES, install_resource_bundle
from utils.license import APP_MAJOR_VERSION, FREE_LICENSE_FILENAME
from utils.update_check import APP_VERSION, _version
from gmail.account_auth import CLIENT_FILENAME, load_client_config
from scripts.build_prepare import prepare_source


DOCUMENT_NAMES = ("USER_INSTALL.md", ".env.example")
SETUP_NAMES = ("setup.cmd",) if sys.platform == "win32" else ("setup.sh",)
PACKAGES = ("gmail", "utils", "learning", "llm", "service", "providers", "llama_cpp",
            "keyring.backends", "keyrings.alt", "google_auth_oauthlib", "google.auth", "google.oauth2", "msal")
FORBIDDEN_NAMES = frozenset({
    ".env", "config.env", "license.lic", "pro.lic", "license.json", "credentials.json",
    "token.json", "secret-dump.txt", "vault.json", "crypted_pass.cfg", "keyring_pass.cfg", FREE_LICENSE_FILENAME,
    "accounts.json", CLIENT_FILENAME, "resources.bundle", "install.md", "readme.md", *RESOURCE_NAMES,
})
FORBIDDEN_SUFFIXES = frozenset({".py", ".pyc", ".pyo", ".gguf", ".pem", ".key", ".enc"})
FORBIDDEN_DIRECTORIES = frozenset({"tests", "testcase", "scripts", "secret", "doc", "docs", "training"})

RELEASE_METADATA = {
    "company_name": "cyzm.ca",
    "product_name": "cyzm.ca",
    "app_name": "mailtiday",
    "description": "cyzm.ca Application",
    "version": APP_VERSION,
    "target_os": platform.system().lower(),
}


def build_command(output_dir: Path, jobs: int, source_dir: Path = ROOT, lto: bool = True) -> list[str]:
    command = [
        sys.executable, "-m", "nuitka", "--mode=onefile", "--assume-yes-for-downloads",
        "--output-filename=mailtiday.exe" if sys.platform == "win32" else "--output-filename=mailtiday",
        f"--output-dir={output_dir}", f"--jobs={jobs}",
        f"--report={output_dir / 'compilation-report.xml'}",
        "--nofollow-import-to=tests,testcase,pytest,scripts,secret,doc,docs,training",
        f"--lto={'yes' if lto else 'no'}", "--python-flag=no_docstrings",
        "--include-module=main", "--include-module=master_orchestrator", "--include-module=telegram_agent",
    ]
    command.extend(f"--include-package={package}" for package in PACKAGES)
    command.append(f"--include-data-files={ROOT / '.env.example'}=.env.example")
    command.append(f"--include-data-files={source_dir / 'resources.bundle'}=resources.bundle")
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
        if path.is_file() and (
            path.name.lower() in FORBIDDEN_NAMES or path.suffix.lower() in FORBIDDEN_SUFFIXES
        ):
            forbidden.append(str(relative))
    if forbidden:
        raise RuntimeError("Refusing to package sensitive/source files: " + ", ".join(sorted(forbidden)))


def validate_distribution(directory: Path) -> None:
    if not directory.is_dir():
        raise ValueError(f"Distribution directory does not exist: {directory}")
    executable = directory / ("mailtiday.exe" if sys.platform == "win32" else "mailtiday")
    if not executable.is_file() or executable.stat().st_size == 0:
        raise ValueError(f"Not a completed onefile distribution: missing/empty {executable}")
    required = (*DOCUMENT_NAMES, *SETUP_NAMES)
    missing = [name for name in required
               if not (directory / name).is_file() or (directory / name).stat().st_size == 0]
    if missing:
        raise ValueError("Incomplete standalone distribution: missing/empty " + ", ".join(missing))
    audit_distribution(directory)


def verify_embedded_google_oauth(directory: Path, *, require_google_oauth: bool) -> None:
    executable = directory / ("mailtiday.exe" if sys.platform == "win32" else "mailtiday")
    expected = "enabled" if require_google_oauth else "disabled"
    subprocess.run([str(executable), "--verify-google-oauth", expected], check=True)


def verify_embedded_resources(directory: Path) -> None:
    executable = directory / ("mailtiday.exe" if sys.platform == "win32" else "mailtiday")
    subprocess.run([str(executable), "--verify-embedded-resources"], check=True)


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
    parser = argparse.ArgumentParser(description="Build a native MailTiday Nuitka onefile release")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "build" / "nuitka")
    parser.add_argument("--artifact-dir", type=Path, default=ROOT / "dist")
    parser.add_argument("--jobs", type=int, default=min(os.cpu_count() or 2, 4))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-lto", action="store_true",
                        help="Disable link-time optimization (much lower RAM use and faster link)")
    parser.add_argument("--resource-bundle", type=Path,
                        help="Complete signed plaintext resource bundle to include in the release")
    google_options = parser.add_mutually_exclusive_group()
    google_options.add_argument("--oauth-client", type=Path,
                                help="Publisher-owned Google Desktop public-client JSON (never user tokens)")
    google_options.add_argument("--without-google-oauth", action="store_true",
                                help="Build/audit without Google browser sign-in configuration")
    parser.add_argument("--clean", action="store_true",
                        help="Remove the build output directory and exit (no build)")
    parser.add_argument("--clean-artifacts", action="store_true",
                        help="With --clean, also remove mailtiday-*.zip/.sha256 from --artifact-dir")
    parser.add_argument("--audit-dir", type=Path,
                        help="Audit an existing release directory and print its file inventory without building")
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
        try:
            validate_distribution(directory)
            verify_embedded_google_oauth(directory, require_google_oauth=not args.without_google_oauth)
            verify_embedded_resources(directory)
        except (ValueError, OSError, subprocess.CalledProcessError) as exc:
            parser.error(str(exc))
        print(json.dumps(distribution_inventory(directory), indent=2))
        return
    try:
        version_major = _version(APP_VERSION)[0]
    except ValueError as exc:
        parser.error(f"Invalid application update version: {exc}")
    if version_major != APP_MAJOR_VERSION:
        parser.error("Application update and license major versions must match")
    output_dir = args.output_dir.resolve()
    missing = [name for name in DOCUMENT_NAMES if not (ROOT / name).is_file()]
    missing.extend(name for name in SETUP_NAMES if not (ROOT / "release" / name).is_file())
    if missing:
        parser.error("Missing release resources: " + ", ".join(missing))
    if args.dry_run:
        print(json.dumps({
            "release_metadata": RELEASE_METADATA,
            "command": build_command(output_dir / "nuitka-work", args.jobs, output_dir / "staged-source",
                                     not args.no_lto),
        }, indent=2))
        return
    if args.resource_bundle is None or not args.resource_bundle.is_file():
        parser.error("--resource-bundle must name a complete signed plaintext resource bundle")
    oauth_client = None
    if not args.without_google_oauth:
        if args.oauth_client is None or not args.oauth_client.is_file():
            parser.error("--oauth-client must name the publisher's Google Desktop public-client JSON")
        oauth_client = load_client_config(args.oauth_client)
        if not oauth_client["installed"].get("client_secret"):
            parser.error("--oauth-client must include the Google Desktop client_secret")
    executable_name = "mailtiday.exe" if sys.platform == "win32" else "mailtiday"
    compiler_output = output_dir / "nuitka-work"
    if (output_dir / "release_main.dist").exists() or compiler_output.exists():
        parser.error("Output already exists; choose a fresh --output-dir to avoid stale release files")
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="mailtiday-build-") as temporary:
        source_dir = Path(temporary) / "source"
        prepare_source(ROOT, source_dir)
        shutil.copyfile(args.resource_bundle, source_dir / "resources.bundle")
        embedded_config = json.dumps(oauth_client) if oauth_client is not None else None
        (source_dir / "gmail" / "_embedded_oauth.py").write_text(
            f"CLIENT_CONFIG: str | None = {embedded_config!r}\n", encoding="utf-8",
        )
        install_resource_bundle(source_dir / "resources.bundle", Path(temporary) / "verified-resources",
                                require_complete=True)
        command = build_command(compiler_output, args.jobs, source_dir, not args.no_lto)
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
    distribution.mkdir()
    executable = distribution / executable_name
    shutil.move(str(compiler_output / executable_name), executable)
    for name in DOCUMENT_NAMES:
        shutil.copy2(ROOT / name, distribution / name)
    for name in SETUP_NAMES:
        shutil.copy2(ROOT / "release" / name, distribution / name)
    validate_distribution(distribution)
    verify_embedded_google_oauth(distribution, require_google_oauth=not args.without_google_oauth)
    verify_embedded_resources(distribution)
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