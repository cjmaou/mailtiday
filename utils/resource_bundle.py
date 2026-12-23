from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile
from typing import Iterable
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from utils.license import _public_key_hex, b64d, b64e


BANK_TEMPLATE_IDS = ("100", "200", "300", "400", "500", "600", "700")
RESOURCE_NAMES = (
    *(f"{template_id}.json" for template_id in BANK_TEMPLATE_IDS),
    "categories.yaml", "classification_prompt.txt", "lookup.json", "prompt_template.txt",
)
MANIFEST_NAME = "manifest.json"
FORMAT_VERSION = 3
MAX_RESOURCE_SIZE = 8 * 1024 * 1024
MAX_BUNDLE_SIZE = (len(RESOURCE_NAMES) + 1) * MAX_RESOURCE_SIZE


def _check_names(names: Iterable[str], *, require_complete: bool = False) -> tuple[str, ...]:
    names = tuple(names)
    if not names or len(set(names)) != len(names) or any(name not in RESOURCE_NAMES for name in names):
        raise ValueError("Resource bundle contains an unknown, duplicate or empty resource list")
    if require_complete and set(names) != set(RESOURCE_NAMES):
        raise ValueError("A complete resource bundle is required")
    return names


def _check_content(name: str, content: bytes) -> None:
    if not content or len(content) > MAX_RESOURCE_SIZE:
        raise ValueError(f"Resource is empty or oversized: {name}")
    try:
        content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"Resource must be plaintext UTF-8: {name}") from exc


def _verify_manifest(
    manifest: object, names: Iterable[str], public_key_hex: str | None,
) -> dict:
    if (not isinstance(manifest, dict)
            or type(manifest.get("format_version")) is not int
            or manifest["format_version"] != FORMAT_VERSION
            or not isinstance(manifest.get("version"), str)
            or not manifest["version"].strip()
            or not isinstance(manifest.get("files"), dict)
            or not isinstance(manifest.get("signature"), str)
            or set(manifest) != {"format_version", "version", "files", "signature"}
            or set(manifest["files"]) != set(names)):
        raise ValueError("Bundle manifest is invalid or unsupported")
    for digest in manifest["files"].values():
        if not isinstance(digest, str) or len(digest) != 64 or any(
            character not in "0123456789abcdef" for character in digest
        ):
            raise ValueError("Bundle manifest contains an invalid checksum")
    unsigned = {key: value for key, value in manifest.items() if key != "signature"}
    try:
        public_key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key_hex or _public_key_hex()))
        signed = json.dumps(unsigned, sort_keys=True, separators=(",", ":")).encode("utf-8")
        public_key.verify(b64d(manifest["signature"]), signed)
    except (InvalidSignature, ValueError, TypeError) as exc:
        raise ValueError("Bundle manifest signature is invalid") from exc
    return manifest


def build_resource_bundle(
    source_dir: Path,
    bundle_path: Path,
    version: str,
    signing_key: Ed25519PrivateKey,
    resource_names: Iterable[str] = RESOURCE_NAMES,
) -> Path:
    """Bundle plaintext resources with an Ed25519-signed checksum manifest."""
    names = _check_names(resource_names)
    if not version.strip():
        raise ValueError("Resource bundle version cannot be empty")
    resources = {}
    for name in names:
        content = (source_dir / name).read_bytes()
        _check_content(name, content)
        resources[name] = content
    manifest = {
        "format_version": FORMAT_VERSION,
        "version": version.strip(),
        "files": {name: hashlib.sha256(content).hexdigest() for name, content in resources.items()},
    }
    signed = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
    manifest["signature"] = b64e(signing_key.sign(signed))
    bundle_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=bundle_path.parent, delete=False) as output:
            temporary_path = Path(output.name)
        with ZipFile(temporary_path, "w", compression=ZIP_DEFLATED) as bundle:
            bundle.writestr(MANIFEST_NAME, json.dumps(manifest, sort_keys=True).encode("utf-8"))
            for name, content in resources.items():
                bundle.writestr(name, content)
        os.replace(temporary_path, bundle_path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return bundle_path


def validate_resource_directory(
    directory: Path, *, public_key_hex: str | None = None, require_complete: bool = True,
) -> dict:
    """Authenticate installed plaintext resources, including their on-disk manifest."""
    manifest_path = directory / MANIFEST_NAME
    if manifest_path.stat().st_size > MAX_RESOURCE_SIZE:
        raise ValueError("Bundle manifest is oversized")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), dict):
        raise ValueError("Bundle manifest is invalid")
    names = _check_names(manifest["files"], require_complete=require_complete)
    _verify_manifest(manifest, names, public_key_hex)
    for name in names:
        path = directory / name
        if path.is_symlink() or path.stat().st_size > MAX_RESOURCE_SIZE:
            raise ValueError(f"Resource is a symlink or oversized: {name}")
        content = path.read_bytes()
        _check_content(name, content)
        if hashlib.sha256(content).hexdigest() != manifest["files"][name]:
            raise ValueError(f"Resource checksum mismatch: {name}")
    return manifest


def install_resource_bundle(
    bundle_path: Path,
    target_dir: Path,
    *,
    only_missing: bool = False,
    public_key_hex: str | None = None,
    require_complete: bool = False,
    backup_dir: Path | None = None,
) -> tuple[str, list[str]]:
    """Authenticate before replacing plaintext resources and their signed manifest."""
    try:
        with ZipFile(bundle_path, "r") as bundle:
            infos = bundle.infolist()
            names = [info.filename for info in infos]
            if len(names) != len(set(names)) or MANIFEST_NAME not in names:
                raise ValueError("Bundle has duplicate files or no manifest")
            if any(info.is_dir() or info.file_size > MAX_RESOURCE_SIZE for info in infos):
                raise ValueError("Bundle contains a directory or oversized file")
            resource_names = _check_names(
                (name for name in names if name != MANIFEST_NAME), require_complete=require_complete,
            )
            if sum(info.file_size for info in infos) > MAX_BUNDLE_SIZE:
                raise ValueError("Bundle exceeds the maximum supported size")
            manifest_bytes = bundle.read(MANIFEST_NAME)
            manifest = _verify_manifest(json.loads(manifest_bytes), resource_names, public_key_hex)
            resources = {name: bundle.read(name) for name in resource_names}
    except (BadZipFile, KeyError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(f"Could not read resource bundle: {exc}") from exc

    for name, content in resources.items():
        _check_content(name, content)
        if hashlib.sha256(content).hexdigest() != manifest["files"][name]:
            raise ValueError(f"Resource checksum mismatch: {name}")
    if target_dir.is_symlink():
        raise ValueError("Resource destination must not be a symlink")
    # Never mix an existing deployment with a different signed resource set.
    if only_missing and any((target_dir / name).exists() for name in (*RESOURCE_NAMES, MANIFEST_NAME)):
        return manifest["version"], []

    resources[MANIFEST_NAME] = manifest_bytes
    target_dir.mkdir(parents=True, exist_ok=True)
    if any((target_dir / name).is_symlink() for name in resources):
        raise ValueError("Resource destination files must not be symlinks")
    originals = {
        name: (target_dir / name).read_bytes() if (target_dir / name).exists() else None
        for name in resources
    }
    if backup_dir is not None and any(content is not None for content in originals.values()):
        backup_dir.mkdir(parents=True, exist_ok=False)
        for name, content in originals.items():
            if content is not None:
                (backup_dir / name).write_bytes(content)
    replaced: list[str] = []
    with tempfile.TemporaryDirectory(dir=target_dir) as temporary_dir:
        staged = Path(temporary_dir)
        for name, content in resources.items():
            (staged / name).write_bytes(content)
        try:
            for name in resources:
                os.replace(staged / name, target_dir / name)
                replaced.append(name)
        except OSError:
            for name in reversed(replaced):
                destination = target_dir / name
                original = originals[name]
                if original is None:
                    destination.unlink(missing_ok=True)
                else:
                    restore_path = staged / (name + ".restore")
                    restore_path.write_bytes(original)
                    os.replace(restore_path, destination)
            raise
    return manifest["version"], list(resource_names)
