from __future__ import annotations

import base64
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from utils.resource_bundle import (
    MANIFEST_NAME,
    RESOURCE_NAMES,
    build_resource_bundle,
    install_resource_bundle,
)

TEST_SIGNING_KEY = Ed25519PrivateKey.generate()
TEST_PUBLIC_KEY_HEX = TEST_SIGNING_KEY.public_key().public_bytes(
    serialization.Encoding.Raw, serialization.PublicFormat.Raw,
).hex()


def _encrypted(value: bytes) -> bytes:
    return Fernet(Fernet.generate_key()).encrypt(value)


def _build(source, bundle, version, names):
    return build_resource_bundle(source, bundle, version, TEST_SIGNING_KEY, names)


def _install(bundle, target, **kwargs):
    return install_resource_bundle(bundle, target, public_key_hex=TEST_PUBLIC_KEY_HEX, **kwargs)


def test_build_and_install_encrypted_resource_bundle(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    categories = _encrypted(b"categories")
    fallback = _encrypted(b"prompt")
    (source / "categories.enc").write_bytes(categories)
    (source / "fallback.enc").write_bytes(fallback)
    bundle_path = tmp_path / "patch.mrb"
    _build(source, bundle_path, "2026.11.09.1", ["categories.enc", "fallback.enc"])

    target = tmp_path / "user" / "config"
    version, installed = _install(bundle_path, target)

    assert version == "2026.11.09.1"
    assert set(installed) == {"categories.enc", "fallback.enc"}
    assert (target / "categories.enc").read_bytes() == categories
    with ZipFile(bundle_path) as bundle:
        manifest = json.loads(bundle.read(MANIFEST_NAME))
        assert manifest["files"].keys() == {"categories.enc", "fallback.enc"}
        assert bundle.read("fallback.enc") == fallback


def test_complete_release_bundle_contains_only_eleven_resources_and_manifest(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    for name in RESOURCE_NAMES:
        (source / name).write_bytes(_encrypted(b"test resource"))
    bundle_path = tmp_path / "resources.bundle"
    _build(source, bundle_path, "test", RESOURCE_NAMES)
    with ZipFile(bundle_path) as bundle:
        assert len(bundle.namelist()) == 12
        assert set(bundle.namelist()) == set(RESOURCE_NAMES) | {MANIFEST_NAME}
    assert len(_install(bundle_path, tmp_path / "config")[1]) == 11


def test_first_run_staging_does_not_replace_customer_resources(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "categories.enc").write_bytes(_encrypted(b"new categories"))
    bundle_path = tmp_path / "resources.mrb"
    _build(source, bundle_path, "1", ["categories.enc"])

    target = tmp_path / "user" / "config"
    target.mkdir(parents=True)
    (target / "categories.enc").write_bytes(b"customer-ciphertext")
    version, installed = _install(bundle_path, target, only_missing=True)

    assert version == "1"
    assert installed == []
    assert (target / "categories.enc").read_bytes() == b"customer-ciphertext"


def test_install_rejects_resource_checksum_mismatch(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    token = _encrypted(b"categories")
    (source / "categories.enc").write_bytes(token)
    bundle_path = tmp_path / "tampered.mrb"
    _build(source, bundle_path, "1", ["categories.enc"])
    with ZipFile(bundle_path) as bundle:
        manifest = bundle.read(MANIFEST_NAME)
    encrypted = bytearray(base64.urlsafe_b64decode(token))
    encrypted[-1] ^= 1
    corrupted = base64.urlsafe_b64encode(encrypted)
    with ZipFile(bundle_path, "w", compression=ZIP_DEFLATED) as bundle:
        bundle.writestr(MANIFEST_NAME, manifest)
        bundle.writestr("categories.enc", corrupted)

    with pytest.raises(ValueError, match="checksum mismatch"):
        _install(bundle_path, tmp_path / "user" / "config")


def test_install_rejects_modified_manifest_signature(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "categories.enc").write_bytes(_encrypted(b"categories"))
    bundle_path = tmp_path / "tampered.mrb"
    _build(source, bundle_path, "1", ["categories.enc"])
    with ZipFile(bundle_path) as bundle:
        manifest = json.loads(bundle.read(MANIFEST_NAME))
        resource = bundle.read("categories.enc")
    manifest["version"] = "2"
    with ZipFile(bundle_path, "w", compression=ZIP_DEFLATED) as bundle:
        bundle.writestr(MANIFEST_NAME, json.dumps(manifest))
        bundle.writestr("categories.enc", resource)

    with pytest.raises(ValueError, match="signature is invalid"):
        _install(bundle_path, tmp_path / "user" / "config")


def test_reusable_bundle_rejects_tampering_before_replacing_resources(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    key = Fernet.generate_key()
    (source / "categories.enc").write_bytes(Fernet(key).encrypt(b"categories"))
    bundle_path = tmp_path / "reusable.mrb"
    build_resource_bundle(source, bundle_path, "1", TEST_SIGNING_KEY, ["categories.enc"],
                          source_key=key, reusable=True)
    with ZipFile(bundle_path) as bundle:
        manifest = json.loads(bundle.read(MANIFEST_NAME))
        resource = bundle.read("categories.enc")
    manifest["format_version"] = 1
    with ZipFile(bundle_path, "w", compression=ZIP_DEFLATED) as bundle:
        bundle.writestr(MANIFEST_NAME, json.dumps(manifest))
        bundle.writestr("categories.enc", resource)
    target = tmp_path / "user" / "config"
    target.mkdir(parents=True)
    (target / "categories.enc").write_bytes(b"existing")
    with pytest.raises(ValueError, match="signature is invalid"):
        _install(bundle_path, target, content_key=Fernet.generate_key())
    assert (target / "categories.enc").read_bytes() == b"existing"


def test_reusable_bundle_rejects_modified_resource(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    key = Fernet.generate_key()
    (source / "categories.enc").write_bytes(Fernet(key).encrypt(b"categories"))
    bundle_path = tmp_path / "reusable.mrb"
    build_resource_bundle(source, bundle_path, "1", TEST_SIGNING_KEY, ["categories.enc"],
                          source_key=key, reusable=True)
    with ZipFile(bundle_path) as bundle:
        manifest = bundle.read(MANIFEST_NAME)
    with ZipFile(bundle_path, "w", compression=ZIP_DEFLATED) as bundle:
        bundle.writestr(MANIFEST_NAME, manifest)
        bundle.writestr("categories.enc", _encrypted(b"modified"))
    with pytest.raises(ValueError, match="checksum mismatch"):
        _install(bundle_path, tmp_path / "config", content_key=Fernet.generate_key())


def test_install_rejects_unknown_archive_paths(tmp_path):
    bundle_path = tmp_path / "unsafe.mrb"
    with ZipFile(bundle_path, "w", compression=ZIP_DEFLATED) as bundle:
        bundle.writestr(MANIFEST_NAME, json.dumps({
            "format_version": 1,
            "version": "1",
            "files": {"../outside.enc": "0" * 64},
        }))
        bundle.writestr("../outside.enc", _encrypted(b"ciphertext"))

    with pytest.raises(ValueError, match="unknown"):
        _install(bundle_path, tmp_path / "user" / "config")
    assert not (tmp_path / "user" / "outside.enc").exists()


def test_build_rejects_unknown_resource_name(tmp_path):
    with pytest.raises(ValueError, match="unknown"):
        _build(tmp_path, tmp_path / "bad.mrb", "1", ["../config.env"])


def test_build_rejects_plaintext_resource(tmp_path):
    (tmp_path / "categories.enc").write_text("not encrypted", encoding="utf-8")
    with pytest.raises(ValueError, match="Fernet token"):
        _build(tmp_path, tmp_path / "bad.mrb", "1", ["categories.enc"])
