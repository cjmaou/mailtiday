#!/usr/bin/env python3
"""Build plaintext prompt resources from the reviewed YAML and prompt template."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
from typing import Callable, Iterable

import yaml

project_root = Path(__file__).resolve().parents[1]
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from gmail.category_config import CategoryConfig
from gmail.prompt_loader import ensure_prompt_writable
from gmail.regional_catalog import PROFILES, REGIONS, compose_catalog
from utils.resource_bundle import BANK_TEMPLATE_IDS

DEFAULT_CONFIG_REL = "secret/categories.yaml"
PROMPT_TEMPLATE_NAME = "prompt_template.txt"
PROMPT_TEMPLATE_SOURCES = ("secret/prompt_template.txt", "config/prompt_template.txt")


def count_rules(text: str) -> dict:
    categories = re.findall(r"^#\s+\d+\.\s+([A-Z_]+)\s*$", text, re.MULTILINE)
    return {"categories": len(categories), "lines": len(text.splitlines()), "characters": len(text)}


def validate_extraction_guidance(prompt_text: str) -> tuple[bool, list[str]]:
    if all(f'"{key}"' in prompt_text for key in ("category", "confidence", "reason")) \
            and '"amount"' not in prompt_text:
        return True, []
    lower = prompt_text.lower()
    problems = []
    if not (any(cue in lower for cue in ("transaction date", "posted on", "posted date"))
            or ("date:" in lower and "yyyy-mm-dd" in lower)):
        problems.append("No date-extraction cues found.")
    if not any(cue in lower for cue in ("ending in", "card ending", "last 4 digit", "account ending")):
        problems.append("No card_last4-extraction cues found.")
    if re.search(r"amount/vendor/date/card_last4[^.]*do not guess", lower):
        problems.append("Unqualified instruction to leave receipt fields blank.")
    return not problems, problems


def build_categories(config_dir: Path, categories_yaml_path: Path) -> bool:
    try:
        content = categories_yaml_path.read_text(encoding="utf-8")
        policy = CategoryConfig.__new__(CategoryConfig)
        policy.config = yaml.safe_load(content)
        policy.validate()
        regional_dir = categories_yaml_path.parent / "categories"
        if regional_dir.exists():
            if "regional_catalogs" in policy.config:
                raise ValueError("regional_catalogs must be authored in the regional files")
            template = (config_dir / PROMPT_TEMPLATE_NAME).read_text(encoding="utf-8")
            prompt = render_classification_prompt(policy.config, template)
            catalog = {
                "version": 1,
                "legacy_prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            }
            for region in ("core", *REGIONS):
                catalog[region] = yaml.load(
                    (regional_dir / f"{region}.yaml").read_text(encoding="utf-8"),
                    Loader=UniqueKeyLoader,
                )
            policy.config["regional_catalogs"] = catalog
            for profile in PROFILES:
                compose_catalog(policy.config, prompt, profile)
            content += "\n" + yaml.safe_dump(
                {"regional_catalogs": catalog}, sort_keys=False, allow_unicode=True,
            )
        (config_dir / "categories.yaml").write_text(content, encoding="utf-8")
        return True
    except (OSError, TypeError, ValueError, yaml.YAMLError) as exc:
        print(f"ERROR: Cannot build category policy: {exc}")
        return False


class UniqueKeyLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        keys = [self.construct_object(key, deep=deep) for key, _ in node.value]
        if len(keys) != len(set(keys)):
            raise ValueError("Duplicate regional catalog key")
        return super().construct_mapping(node, deep=deep)


def render_classification_prompt(policy: dict, template: str) -> str:
    categories = policy["categories"]
    entries = [
        (name, metadata) for name, metadata in categories.items()
        if name != "ANTI_HALLUCINATION_AMOUNTS" and isinstance(metadata, dict)
    ]
    block = "".join(
        f"# {index}. {name}\n{metadata.get('description', 'No explicit description provided.').strip()}\n\n"
        for index, (name, metadata) in enumerate(entries, 1)
    )
    guidance = policy.get("classification_guidance", "")
    if not isinstance(guidance, str):
        raise ValueError("classification_guidance must be text")
    if guidance.strip():
        block += "\n## CLASSIFICATION GUIDANCE\n\n" + guidance.strip() + "\n"
    if "{{CATEGORIES}}" not in template:
        raise ValueError("prompt_template.txt must contain {{CATEGORIES}}")
    return template.replace("{{CATEGORIES}}", block.strip())


def build_classification_prompt(config_dir: Path, categories_yaml_path: Path) -> bool:
    try:
        policy = yaml.safe_load(categories_yaml_path.read_text(encoding="utf-8"))
        template = (config_dir / PROMPT_TEMPLATE_NAME).read_text(encoding="utf-8")
        (config_dir / "classification_prompt.txt").write_text(
            render_classification_prompt(policy, template), encoding="utf-8",
        )
        return True
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
        print(f"ERROR: Cannot compile classification prompt: {exc}")
        return False


def load_bank_template_policy(categories_yaml_path: Path) -> tuple[dict, dict]:
    policy = yaml.safe_load(categories_yaml_path.read_text(encoding="utf-8"))
    if not isinstance(policy, dict):
        raise ValueError("Bank template policy must be a YAML mapping")
    templates = policy.get("bank_templates")
    lookup = policy.get("bank_template_lookup")
    if not isinstance(templates, dict) or set(templates) != set(BANK_TEMPLATE_IDS):
        raise ValueError("bank_templates must define the seven supported resource IDs 100-700")
    if not isinstance(lookup, dict):
        raise ValueError("bank_template_lookup must be a domain-to-template mapping")
    for template_id, template in templates.items():
        if not isinstance(template, dict) or type(template.get("schema_version")) is not int \
                or template["schema_version"] != 1:
            raise ValueError(f"Invalid bank template schema: {template_id}")
        if not isinstance(template.get("enabled"), bool):
            raise ValueError(f"Bank template {template_id} requires boolean enabled")
        if template.get("targets") != ["amount", "vendor", "date", "card_last4"]:
            raise ValueError(f"Bank template {template_id} must extract receipt fields only")
        for field in ("name", "guardrail"):
            if not isinstance(template.get(field), str) or not template[field].strip():
                raise ValueError(f"Bank template {template_id} requires {field}")
    for domain, template_id in lookup.items():
        if not isinstance(domain, str) or domain != domain.lower() or not re.fullmatch(
            r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}", domain,
        ):
            raise ValueError(f"Invalid bank sender domain: {domain!r}")
        if not isinstance(template_id, str) or template_id not in templates \
                or not templates[template_id]["enabled"]:
            raise ValueError(f"Bank sender {domain} references an unknown/disabled template")
    return templates, lookup


def create_default_templates(config_dir: Path, categories_yaml_path: Path) -> bool:
    try:
        policy = yaml.safe_load(categories_yaml_path.read_text(encoding="utf-8"))
        receipt_categories = policy["overrides"]["generate_categories"]
        if not isinstance(receipt_categories, list) or not receipt_categories:
            raise ValueError("overrides.generate_categories must be a non-empty list")
        templates, _ = load_bank_template_policy(categories_yaml_path)
        for template_id, data in templates.items():
            (config_dir / f"{template_id}.json").write_text(
                json.dumps({**data, "categories": receipt_categories}, indent=2), encoding="utf-8",
            )
        return True
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
        print(f"ERROR: Cannot build bank extraction templates: {exc}")
        return False


@dataclass
class BuildContext:
    config_dir: Path
    categories_yaml_path: Path


@dataclass
class Target:
    key: str
    outputs: list[str]
    description: str
    build: Callable[[BuildContext], bool]


def make_text_target(
    key: str, output: str, sources: Iterable[str], description: str,
    validator: Callable[[str], tuple[bool, list[str]]] | None = None,
) -> Target:
    def build(ctx: BuildContext) -> bool:
        try:
            source = next((project_root / name for name in sources if (project_root / name).is_file()), None)
            if source is None:
                raise FileNotFoundError(f"No source found for {output}")
            text = source.read_text(encoding="utf-8")
            if validator:
                valid, problems = validator(text)
                if not valid:
                    raise ValueError("; ".join(problems))
            (ctx.config_dir / output).write_text(text, encoding="utf-8")
            return True
        except (OSError, ValueError) as exc:
            print(f"ERROR: Cannot build {output}: {exc}")
            return False
    return Target(key, [output], description, build)


def _build_lookup(ctx: BuildContext) -> bool:
    try:
        _, lookup = load_bank_template_policy(ctx.categories_yaml_path)
        (ctx.config_dir / "lookup.json").write_text(json.dumps(lookup, indent=2), encoding="utf-8")
        return True
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
        print(f"ERROR: Cannot build sender routing: {exc}")
        return False


TARGETS = [
    make_text_target("prompt_template", PROMPT_TEMPLATE_NAME, PROMPT_TEMPLATE_SOURCES,
                     "canonical prompt template", validate_extraction_guidance),
    Target("categories", ["categories.yaml"], "validated category policy",
           lambda ctx: build_categories(ctx.config_dir, ctx.categories_yaml_path)),
    Target("classification", ["classification_prompt.txt"], "template and compiled category descriptions",
           lambda ctx: build_classification_prompt(ctx.config_dir, ctx.categories_yaml_path)),
    Target("bank_templates", [f"{tid}.json" for tid in BANK_TEMPLATE_IDS], "bank extraction profiles",
           lambda ctx: create_default_templates(ctx.config_dir, ctx.categories_yaml_path)),
    Target("lookup", ["lookup.json"], "sender domain routing", _build_lookup),
]


def select_targets(only: list[str] | None) -> list[Target]:
    if only:
        unknown = set(only) - {target.key for target in TARGETS}
        if unknown:
            raise ValueError(f"Unknown prompt targets: {sorted(unknown)}")
    return [target for target in TARGETS if not only or target.key in only]


def setup(config_path_str: str, only: list[str] | None = None, *, output_dir: Path | None = None) -> None:
    source = Path(config_path_str)
    if not source.is_absolute():
        source = project_root / source
    destination = output_dir if output_dir is not None else project_root / "config"
    selected = select_targets(only)
    ensure_prompt_writable(destination)
    # Build in isolation: a validation error must not destroy the current deployment.
    with tempfile.TemporaryDirectory(prefix="mailtiday-prompts-") as directory:
        staged = Path(directory)
        existing_template = destination / PROMPT_TEMPLATE_NAME
        if existing_template.is_file():
            shutil.copy2(existing_template, staged / PROMPT_TEMPLATE_NAME)
        ctx = BuildContext(staged, source)
        for target in selected:
            print(f"Building {target.key}: {', '.join(target.outputs)}")
            if not target.build(ctx):
                raise SystemExit(1)
        destination.mkdir(parents=True, exist_ok=True)
        for target in selected:
            for name in target.outputs:
                shutil.copyfile(staged / name, destination / name)
    print("RESULT: Plaintext prompts built; no encryption key or vault access required.")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=DEFAULT_CONFIG_REL, help="Authoritative category YAML")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--only", action="append", choices=[target.key for target in TARGETS])
    args = parser.parse_args(argv)
    setup(args.config, args.only, output_dir=args.output_dir)


if __name__ == "__main__":
    main()
