"""Static regional prompt composition and profile selection."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile

from utils.runtime_paths import resolve_data_dir

PROFILES = ("legacy", "core", "canada", "us", "canada-us")
REGIONS = ("canada", "us")
SELECTION_FILE = "catalog-profile.json"


def selected_profile(data_dir: Path | None = None) -> str:
    path = (data_dir or resolve_data_dir()) / SELECTION_FILE
    if not path.exists():
        return "legacy"
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Cannot read catalog profile: {path}") from exc
    if not isinstance(value, dict) or set(value) != {"profile"} or value["profile"] not in PROFILES:
        raise ValueError(f"Invalid catalog profile: {path}")
    return value["profile"]


def compose_catalog(policy: dict, legacy_prompt: str, profile: str) -> tuple[str, set[str]]:
    if profile not in PROFILES:
        raise ValueError("Invalid catalog profile.")
    if profile == "legacy":
        return legacy_prompt, set()
    catalog = policy.get("regional_catalogs")
    if not isinstance(catalog, dict) or set(catalog) != {"version", "legacy_prompt_sha256", "core", *REGIONS} \
            or type(catalog["version"]) is not int or catalog["version"] != 1:
        raise ValueError("Regional catalogs are missing or invalid; install updated resources.")
    digest = hashlib.sha256(legacy_prompt.encode("utf-8")).hexdigest()
    if catalog["legacy_prompt_sha256"] != digest:
        raise ValueError("Regional catalogs and classification prompt belong to different revisions.")
    templates = policy.get("bank_templates")
    if not isinstance(templates, dict):
        raise ValueError("Regional catalog requires a bank template policy.")
    core = catalog["core"]
    if not isinstance(core, dict) or set(core) != {"fragments_to_remove"} \
            or not isinstance(core["fragments_to_remove"], list):
        raise ValueError("Invalid core catalog.")
    fragments: list[str] = []
    def validate_fragments(pieces: list, region: str) -> None:
        for piece in pieces:
            if not isinstance(piece, str) or not piece.strip() or legacy_prompt.count(piece) != 1 \
                    or any(piece in other or other in piece for other in fragments):
                raise ValueError(f"Regional fragment is missing, duplicated or overlapping: {region}.")
            fragments.append(piece)

    validate_fragments(core["fragments_to_remove"], "core")
    for region in REGIONS:
        entry = catalog[region]
        if not isinstance(entry, dict) or set(entry) != {"fragments", "additional_guidance", "bank_templates"}:
            raise ValueError(f"Invalid regional catalog: {region}.")
        pieces, guidance, banks = entry["fragments"], entry["additional_guidance"], entry["bank_templates"]
        if not isinstance(pieces, list) or any(not isinstance(item, str) or not item.strip() for item in pieces):
            raise ValueError(f"Invalid regional fragments: {region}.")
        if not isinstance(guidance, str) or not isinstance(banks, list) or any(
            not isinstance(item, str) or item not in templates
            or not isinstance(templates[item], dict) or templates[item].get("enabled") is not True
            for item in banks
        ) or len(banks) != len(set(banks)):
            raise ValueError(f"Invalid regional guidance or bank membership: {region}.")
        validate_fragments(pieces, region)

    selected = set(profile.split("-")) if profile != "core" else set()
    prompt = legacy_prompt
    for piece in core["fragments_to_remove"]:
        prompt = prompt.replace(piece, "", 1)
    bank_ids: set[str] = set()
    additions = []
    for region in REGIONS:
        entry = catalog[region]
        if region in selected:
            bank_ids.update(entry["bank_templates"])
            if entry["additional_guidance"].strip():
                additions.append(entry["additional_guidance"].strip())
        else:
            for piece in entry["fragments"]:
                prompt = prompt.replace(piece, "", 1)
    if additions:
        marker = "\n## OUTPUT\n"
        if prompt.count(marker) != 1:
            raise ValueError("Classification prompt has no unique output section.")
        prompt = prompt.replace(marker, "\n## REGIONAL GUIDANCE\n\n" + "\n\n".join(additions) + "\n" + marker, 1)
    return prompt, bank_ids


def save_profile(profile: str, data_dir: Path | None = None) -> Path:
    if profile not in PROFILES:
        raise ValueError("Invalid catalog profile.")
    root = data_dir or resolve_data_dir()
    root.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=root, delete=False) as output:
            temporary = Path(output.name)
            json.dump({"profile": profile}, output)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(temporary, 0o600)
        path = root / SELECTION_FILE
        os.replace(temporary, path)
        return path
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
