from __future__ import annotations

import json
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import utils.resource_bundle as resources
from utils.resource_bundle import (
    MANIFEST_NAME, RESOURCE_NAMES, build_resource_bundle, install_resource_bundle,
    validate_resource_directory,
)

TEST_SIGNING_KEY = Ed25519PrivateKey.generate()
TEST_PUBLIC_KEY_HEX = TEST_SIGNING_KEY.public_key().public_bytes(
    serialization.Encoding.Raw, serialization.PublicFormat.Raw,
).hex()


def _build(source, bundle, version="1", names=RESOURCE_NAMES):
    return build_resource_bundle(source, bundle, version, TEST_SIGNING_KEY, names)


def _install(bundle, target, **kwargs):
    return install_resource_bundle(bundle, target, public_key_hex=TEST_PUBLIC_KEY_HEX, **kwargs)


def _validate(target):
    return validate_resource_directory(target, public_key_hex=TEST_PUBLIC_KEY_HEX)


@pytest.fixture
def bundle(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    for name in RESOURCE_NAMES:
        (source / name).write_text(f"plaintext contents of {name}", encoding="utf-8")
    return _build(source, tmp_path / "resources.bundle")


def _rewrite(bundle_path, *, manifest_update=None, resource_update=None):
    with ZipFile(bundle_path) as bundle:
        content = {name: bundle.read(name) for name in bundle.namelist()}
    if manifest_update:
        manifest = json.loads(content[MANIFEST_NAME])
        manifest_update(manifest)
        content[MANIFEST_NAME] = json.dumps(manifest).encode()
    if resource_update:
        content.update(resource_update)
    with ZipFile(bundle_path, "w", compression=ZIP_DEFLATED) as bundle:
        for name, value in content.items():
            bundle.writestr(name, value)


def test_build_install_and_startup_verify_plaintext_without_keys(bundle, tmp_path):
    print("TEST: A complete resource bundle is readable and installs without encryption keys.")
    print("EXPECTED: Eleven plaintext resources and a persistent signed manifest verify at startup.")
    with ZipFile(bundle) as archive:
        assert set(archive.namelist()) == {*RESOURCE_NAMES, MANIFEST_NAME}
        assert archive.read("classification_prompt.txt") == b"plaintext contents of classification_prompt.txt"
        assert "fallback.txt" not in archive.namelist()
    target = tmp_path / "user" / "config"
    version, installed = _install(bundle, target, require_complete=True)
    assert version == "1"
    assert set(installed) == set(RESOURCE_NAMES)
    assert _validate(target)["version"] == "1"
    assert (target / "categories.yaml").read_text() == "plaintext contents of categories.yaml"
    print("RESULT: Plaintext delivery and startup signature/checksum verification succeeded.")


def test_signed_bundle_with_obsolete_prompt_name_requires_rebuild(bundle, tmp_path):
    print("TEST: A correctly signed bundle still uses the obsolete prompt filename.")
    print("EXPECTED: Reject the old inventory before touching a deployment; require a rebuilt signed bundle.")
    with ZipFile(bundle) as archive:
        content = {name: archive.read(name) for name in archive.namelist()}
    content["fallback.txt"] = content.pop("classification_prompt.txt")
    manifest = json.loads(content[MANIFEST_NAME])
    manifest["files"]["fallback.txt"] = manifest["files"].pop("classification_prompt.txt")
    unsigned = {key: value for key, value in manifest.items() if key != "signature"}
    manifest["signature"] = resources.b64e(TEST_SIGNING_KEY.sign(
        json.dumps(unsigned, sort_keys=True, separators=(",", ":")).encode(),
    ))
    content[MANIFEST_NAME] = json.dumps(manifest).encode()
    with ZipFile(bundle, "w") as archive:
        for name, value in content.items():
            archive.writestr(name, value)
    target = tmp_path / "deployment"
    with pytest.raises(ValueError, match="unknown"):
        _install(bundle, target, require_complete=True)
    assert not target.exists()
    print("RESULT: A valid signature cannot authorize an obsolete resource inventory.")


def test_first_run_never_mixes_or_replaces_existing_resources(bundle, tmp_path):
    target = tmp_path / "config"
    target.mkdir()
    (target / "categories.yaml").write_text("customer data")
    version, installed = _install(bundle, target, only_missing=True)
    assert version == "1" and installed == []
    assert (target / "categories.yaml").read_text() == "customer data"
    assert not (target / MANIFEST_NAME).exists()
    assert not (target / "classification_prompt.txt").exists()


@pytest.mark.parametrize("tamper,match", [
    ("resource", "checksum mismatch"), ("signature", "signature is invalid"),
    ("format", "unsupported"), ("unknown", "unknown"),
])
def test_tampering_is_rejected_before_backup_or_replacement(bundle, tmp_path, tamper, match):
    print(f"TEST: Reject {tamper} tampering before changing any installed resources.")
    print("EXPECTED: Explicit validation failure, no backup, original data retained.")
    if tamper == "resource":
        _rewrite(bundle, resource_update={"classification_prompt.txt": b"modified plaintext"})
    elif tamper == "signature":
        _rewrite(bundle, manifest_update=lambda manifest: manifest.update(version="forged"))
    elif tamper == "format":
        _rewrite(bundle, manifest_update=lambda manifest: manifest.update(format_version=1))
    else:
        _rewrite(bundle, resource_update={"../outside.txt": b"unsafe"})
    target = tmp_path / "config"
    target.mkdir()
    (target / "classification_prompt.txt").write_text("original")
    backup = tmp_path / "backup"
    with pytest.raises(ValueError, match=match):
        _install(bundle, target, backup_dir=backup)
    assert (target / "classification_prompt.txt").read_text() == "original"
    assert not backup.exists()
    assert not (tmp_path / "outside.txt").exists()
    print("RESULT: Tampered bundle rejected; existing deployment unchanged.")


def test_startup_rejects_modified_installed_resources_and_manifest(bundle, tmp_path):
    print("TEST: Detect edits after a signed plaintext bundle has been installed.")
    print("EXPECTED: Checksums catch resource edits and signatures catch manifest edits.")
    target = tmp_path / "config"
    _install(bundle, target)
    (target / "classification_prompt.txt").write_text("edited after installation")
    with pytest.raises(ValueError, match="checksum mismatch"):
        _validate(target)
    _install(bundle, target)
    manifest_path = target / MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text())
    manifest["version"] = "forged"
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="signature is invalid"):
        _validate(target)
    print("RESULT: Post-install resource and manifest tampering rejected.")


def test_failed_install_restores_resources_and_manifest(bundle, tmp_path, monkeypatch):
    print("TEST: Simulate an I/O failure while replacing a signed deployment.")
    print("EXPECTED: Resources and their old manifest roll back together; backup remains valid.")
    target, backup = tmp_path / "config", tmp_path / "backup"
    _install(bundle, target)
    before = {path.name: path.read_bytes() for path in target.iterdir()}
    source = tmp_path / "source"
    for name in RESOURCE_NAMES:
        (source / name).write_text(f"updated contents of {name}")
    updated_bundle = _build(source, tmp_path / "update.bundle", version="2")
    replace = resources.os.replace

    def fail_manifest(source, destination):
        if source.name == MANIFEST_NAME:
            raise OSError("simulated disk failure")
        replace(source, destination)

    monkeypatch.setattr(resources.os, "replace", fail_manifest)
    with pytest.raises(OSError, match="simulated"):
        _install(updated_bundle, target, backup_dir=backup)
    assert {path.name: path.read_bytes() for path in target.iterdir()} == before
    _validate(target)
    _validate(backup)
    print("RESULT: Original signed deployment restored and backup verified.")


@pytest.mark.parametrize("linked_directory", [False, True])
def test_install_rejects_symlinked_resource_destinations(bundle, tmp_path, linked_directory):
    outside = tmp_path / "outside"
    outside.mkdir()
    original = outside / "categories.yaml"
    original.write_text("outside content")
    target = tmp_path / "config"
    if linked_directory:
        target.symlink_to(outside, target_is_directory=True)
    else:
        target.mkdir()
        (target / "categories.yaml").symlink_to(original)
    with pytest.raises(ValueError, match="symlink"):
        _install(bundle, target, backup_dir=tmp_path / "backup")
    assert original.read_text() == "outside content"
    assert not (tmp_path / "backup").exists()


def test_partial_bundle_is_rejected_without_replacing_files(bundle, tmp_path):
    source = tmp_path / "source"
    partial = _build(source, tmp_path / "partial.bundle", names=["categories.yaml"])
    target = tmp_path / "config"
    target.mkdir()
    (target / "categories.yaml").write_text("existing")
    with pytest.raises(ValueError, match="complete resource bundle"):
        _install(partial, target, require_complete=True)
    assert (target / "categories.yaml").read_text() == "existing"


@pytest.mark.parametrize("content", [b"", b"\xff\x80"])
def test_build_rejects_empty_or_non_utf8_resources(tmp_path, content):
    (tmp_path / "categories.yaml").write_bytes(content)
    with pytest.raises(ValueError, match="empty|plaintext UTF-8"):
        _build(tmp_path, tmp_path / "bad.bundle", names=["categories.yaml"])
    assert not (tmp_path / "bad.bundle").exists()


def test_build_rejects_unknown_resource_name(tmp_path):
    with pytest.raises(ValueError, match="unknown"):
        _build(tmp_path, tmp_path / "bad.bundle", names=["../config.env"])


def test_install_rejects_duplicate_archive_entries(bundle, tmp_path):
    with ZipFile(bundle, "a") as archive, pytest.warns(UserWarning, match="Duplicate"):
        archive.writestr("classification_prompt.txt", b"duplicate")
    with pytest.raises(ValueError, match="duplicate"):
        _install(bundle, tmp_path / "config")
