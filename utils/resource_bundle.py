from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
from pathlib import Path
import tempfile
from typing import Iterable
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from cryptography.exceptions import InvalidSignature
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from utils.license import _public_key_hex, b64d, b64e


RESOURCE_NAMES = (
    "100.enc", "200.enc", "300.enc", "400.enc", "500.enc", "600.enc", "700.enc",
    "categories.enc", "fallback.enc", "lookup.enc", "prompt_template.enc",
)
MANIFEST_NAME = "manifest.json"
FORMAT_VERSION = 1
REUSABLE_FORMAT_VERSION = 2
MAX_RESOURCE_SIZE = 8 * 1024 * 1024
MAX_BUNDLE_SIZE = len(RESOURCE_NAMES) * MAX_RESOURCE_SIZE


def _reusable_content_key() -> bytes:
    return base64.urlsafe_b64encode(hashlib.sha256(b"mailtiday-reusable-resource-bundle-v2").digest())


def _is_fernet_token(content: bytes) -> bool:
    try:
        token = base64.b64decode(content, altchars=b"-_", validate=True)
    except (binascii.Error, ValueError):
        return False
    return len(token) >= 73 and token[0] == 0x80 and (len(token) - 57) % 16 == 0


def build_resource_bundle(
    source_dir: Path,
    bundle_path: Path,
    version: str,
    signing_key: Ed25519PrivateKey,
    resource_names: Iterable[str] = RESOURCE_NAMES,
    *,
    source_key: bytes | None = None,
    content_key: bytes | None = None,
    reusable: bool = False,
) -> Path:
    """Bundle Fernet-encrypted resources and sign their manifest."""
    names = tuple(dict.fromkeys(resource_names))
    if not version.strip():
        raise ValueError("Resource bundle version cannot be empty")
    if not names or any(name not in RESOURCE_NAMES for name in names):
        raise ValueError("Resource bundle contains an unknown or empty resource list")
    if reusable:
        if source_key is None or content_key is not None:
            raise ValueError("A reusable bundle requires only the source key")
        content_key = _reusable_content_key()
    if (source_key is None) != (content_key is None):
        raise ValueError("Both source and content keys are required for personalization")
    source_cipher = Fernet(source_key) if source_key is not None else None
    content_cipher = Fernet(content_key) if content_key is not None else None

    resources = {}
    for name in names:
        path = source_dir / name
        content = path.read_bytes()
        if len(content) > MAX_RESOURCE_SIZE or not _is_fernet_token(content):
            raise ValueError(f"Resource is not a valid Fernet token: {name}")
        if source_cipher is not None and content_cipher is not None:
            try:
                content = content_cipher.encrypt(source_cipher.decrypt(content))
            except InvalidToken as exc:
                raise ValueError(f"Source key cannot decrypt resource: {name}") from exc
        resources[name] = content

    manifest = {
        "format_version": REUSABLE_FORMAT_VERSION if reusable else FORMAT_VERSION,
        "version": version.strip(),
        "files": {name: hashlib.sha256(content).hexdigest() for name, content in resources.items()},
    }
    signed_manifest = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
    manifest["signature"] = b64e(signing_key.sign(signed_manifest))
    bundle_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = bundle_path.with_name(bundle_path.name + ".tmp")
    try:
        with ZipFile(temporary_path, "w", compression=ZIP_DEFLATED) as bundle:
            bundle.writestr(MANIFEST_NAME, json.dumps(manifest, sort_keys=True).encode("utf-8"))
            for name, content in resources.items():
                bundle.writestr(name, content)
        os.replace(temporary_path, bundle_path)
    finally:
        temporary_path.unlink(missing_ok=True)
    return bundle_path


def install_resource_bundle(
    bundle_path: Path,
    target_dir: Path,
    *,
    only_missing: bool = False,
    public_key_hex: str | None = None,
    content_key: bytes | None = None,
    require_complete: bool = False,
    backup_dir: Path | None = None,
) -> tuple[str, list[str]]:
    """Validate a bundle, then install its encrypted files into the config directory."""
    target_dir.mkdir(parents=True, exist_ok=True)
    try:
        with ZipFile(bundle_path, "r") as bundle:
            infos = bundle.infolist()
            names = [info.filename for info in infos]
            if len(names) != len(set(names)) or MANIFEST_NAME not in names:
                raise ValueError("Bundle has duplicate files or no manifest")
            if any(info.is_dir() or info.file_size > MAX_RESOURCE_SIZE for info in infos):
                raise ValueError("Bundle contains a directory or oversized file")
            resource_names = [name for name in names if name != MANIFEST_NAME]
            if not resource_names or any(name not in RESOURCE_NAMES for name in resource_names):
                raise ValueError("Bundle contains an unknown or empty resource list")
            if require_complete and set(resource_names) != set(RESOURCE_NAMES):
                raise ValueError("A complete resource bundle is required")
            if sum(info.file_size for info in infos) > MAX_BUNDLE_SIZE:
                raise ValueError("Bundle exceeds the maximum supported size")

            manifest = json.loads(bundle.read(MANIFEST_NAME))
            if (not isinstance(manifest, dict)
                    or manifest.get("format_version") not in (FORMAT_VERSION, REUSABLE_FORMAT_VERSION)
                    or not isinstance(manifest.get("version"), str)
                    or not manifest["version"].strip()
                    or not isinstance(manifest.get("files"), dict)
                    or not isinstance(manifest.get("signature"), str)
                    or set(manifest) != {"format_version", "version", "files", "signature"}
                    or set(manifest["files"]) != set(resource_names)):
                raise ValueError("Bundle manifest is invalid or unsupported")

            resources = {name: bundle.read(name) for name in resource_names}
    except (BadZipFile, KeyError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not read resource bundle: {exc}") from exc

    signature = manifest.pop("signature")
    key_hex = public_key_hex or _public_key_hex()
    try:
        public_key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(key_hex))
        signed_manifest = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
        public_key.verify(b64d(signature), signed_manifest)
    except (InvalidSignature, ValueError, TypeError) as exc:
        raise ValueError("Bundle manifest signature is invalid") from exc

    reusable = manifest["format_version"] == REUSABLE_FORMAT_VERSION
    if reusable and content_key is None:
        raise ValueError("A license content key is required to install a reusable bundle")
    reusable_cipher = Fernet(_reusable_content_key()) if reusable else None
    destination_cipher = Fernet(content_key) if content_key is not None else None
    for name, content in resources.items():
        if not _is_fernet_token(content):
            raise ValueError(f"Resource is not a valid Fernet token: {name}")
        if hashlib.sha256(content).hexdigest() != manifest["files"].get(name):
            raise ValueError(f"Resource checksum mismatch: {name}")
        if reusable_cipher is not None:
            try:
                plaintext = reusable_cipher.decrypt(content)
            except InvalidToken as exc:
                raise ValueError(f"Reusable resource cannot be decrypted: {name}") from exc
            assert destination_cipher is not None
            resources[name] = destination_cipher.encrypt(plaintext)
        elif destination_cipher is not None:
            try:
                destination_cipher.decrypt(content)
            except InvalidToken as exc:
                raise ValueError(f"Resource does not match the installed license: {name}") from exc

    to_install = [
        name for name in resource_names
        if not only_missing or not (target_dir / name).exists()
    ]
    if not to_install:
        return manifest["version"], []

    originals = {
        name: (target_dir / name).read_bytes() if (target_dir / name).exists() else None
        for name in to_install
    }
    if backup_dir is not None and any(content is not None for content in originals.values()):
        backup_dir.mkdir(parents=True, exist_ok=False)
        for name, content in originals.items():
            if content is not None:
                (backup_dir / name).write_bytes(content)
    replaced: list[str] = []
    with tempfile.TemporaryDirectory(dir=target_dir) as temporary_dir:
        staged = Path(temporary_dir)
        for name in to_install:
            (staged / name).write_bytes(resources[name])
        try:
            for name in to_install:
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

    return manifest["version"], to_install