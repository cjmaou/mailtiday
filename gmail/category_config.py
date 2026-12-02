from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

logger = logging.getLogger(__name__)


class CategoryConfig:
    """Category policy compiled from YAML into categories.enc.

    Plaintext YAML is used only for development/bootstrap when encrypted policy
    cannot be loaded. There is no separate Python category catalog.
    """

    def __init__(self, config_dir: str = "config"):
        self.config_dir = Path(config_dir)
        self.config: Dict[str, Any] = {}
        self._loaded_from: Optional[str] = None
        self._load_config()

    def _load_config(self):
        encrypted_path = self.config_dir / os.getenv("GMAIL_PROJ_CONFIG_CATEGORIES", "categories.enc")
        content = None
        source = None
        if encrypted_path.exists():
            from cryptography.fernet import Fernet, InvalidToken
            from utils.env_loader import load_project_env
            from utils.content_key import resource_key

            load_project_env()
            try:
                content = Fernet(resource_key()).decrypt(encrypted_path.read_bytes()).decode("utf-8")
                source = encrypted_path
            except (InvalidToken, RuntimeError) as exc:
                if os.getenv("GMAIL_AGENT_COMPILED") == "1":
                    raise RuntimeError(f"Cannot decrypt required category policy: {encrypted_path}") from exc
                logger.warning("Cannot decrypt %s; trying authoring YAML for bootstrap.", encrypted_path)
        if content is None:
            if os.getenv("GMAIL_AGENT_COMPILED") == "1":
                raise RuntimeError(f"Missing encrypted category policy: {encrypted_path}")
            source = self.config_dir / "categories.yaml"
            if not source.exists():
                source = Path(__file__).resolve().parents[1] / "secret" / "categories.yaml"
            logger.warning("Loading authoring policy from %s; rebuild categories.enc for production.", source)
            content = source.read_text(encoding="utf-8")
        parsed = yaml.safe_load(content)
        if not isinstance(parsed, dict):
            raise ValueError(f"Category policy at {source} must be a mapping")
        previous = self.config
        self.config = parsed
        try:
            self.validate()
        except ValueError:
            self.config = previous
            logger.error("Invalid category policy at %s", source, exc_info=True)
            raise
        self._loaded_from = str(source)
        logger.info("Loaded %d categories from %s", len(self.get_categories()), source)

    def validate(self) -> None:
        """Reject contradictory or dangling policy instead of silently picking an action."""
        if not isinstance(self.config, dict):
            raise ValueError("Category policy must be a mapping")
        if not isinstance(self.config.get("classification_guidance", ""), str):
            raise ValueError("classification_guidance must be text")
        categories = self.get_categories()
        if not isinstance(categories, dict) or not categories:
            raise ValueError("Category configuration must contain a non-empty categories mapping")
        overrides = self.get_overrides()
        if not isinstance(overrides, dict):
            raise ValueError("Category overrides must be a mapping")
        for field in ("force_read", "force_keep", "never_read", "generate_categories"):
            values = overrides.get(field, [])
            if not isinstance(values, list) or any(not isinstance(name, str) for name in values):
                raise ValueError(f"overrides.{field} must be a list of category names")
            if len(values) != len(set(values)) or set(values) - set(categories):
                raise ValueError(f"overrides.{field} contains duplicate or unknown categories")
        read = set(self.get_force_read_categories())
        keep = set(self.get_force_keep_categories()) | set(self.get_never_read_categories())
        if read & keep:
            raise ValueError(f"Conflicting READ/KEEP overrides: {sorted(read & keep)}")
        for name, category in categories.items():
            if not isinstance(name, str) or name != name.strip().upper():
                raise ValueError(f"Invalid category name: {name!r}")
            if not isinstance(category, dict):
                raise ValueError(f"Category {name} must be a mapping")
            action = category.get("default_action")
            if action not in ("READ", "KEEP", "GENERATE", "DELETE", "ESCALATE"):
                raise ValueError(f"Invalid default_action for {name}: {action}")
            if not isinstance(category.get("requires_action"), bool) or not isinstance(category.get("is_purchase"), bool):
                raise ValueError(f"Category {name} requires boolean requires_action/is_purchase")
            receipt_type = category.get("receipt_type")
            if action == "GENERATE" and receipt_type not in ("PURCHASE", "BILL"):
                raise ValueError(f"GENERATE category {name} must define a valid receipt_type")
            if action != "GENERATE" and receipt_type is not None:
                raise ValueError(f"Non-GENERATE category {name} cannot define receipt_type")
            if (name in read and action != "READ") or (name in keep and action != "KEEP"):
                raise ValueError(f"Default action contradicts override for {name}")
        for name in self.get_generate_categories():
            if categories[name]["default_action"] != "GENERATE":
                raise ValueError(f"Receipt override contradicts category {name}")
        for field in ("legacy_category_mappings", "category_aliases"):
            mappings = self.config.get(field, {})
            if not isinstance(mappings, dict):
                raise ValueError(f"{field} must be a mapping")
            for source, target in mappings.items():
                if (not isinstance(source, str) or source != source.strip().upper()
                        or not isinstance(target, str) or target not in categories):
                    raise ValueError(f"{field} contains an invalid mapping: {source!r} -> {target!r}")
        rules = self.get_category_keyword_rules()
        if not isinstance(rules, list):
            raise ValueError("category_keyword_rules must be a list")
        for rule in rules:
            if not isinstance(rule, dict) or not isinstance(rule.get("category"), str) \
                    or rule["category"] not in categories:
                raise ValueError("category_keyword_rules must target configured categories")
            keywords = rule.get("keywords")
            if not isinstance(keywords, list) or not keywords or any(
                not isinstance(word, str) or not word or word != word.strip().upper()
                for word in keywords
            ):
                raise ValueError("category_keyword_rules requires nonempty uppercase keywords")

    def get_loaded_from(self) -> str:
        return self._loaded_from or "unknown"

    def get_categories(self) -> Dict[str, dict]:
        return self.config.get("categories", {})

    def get_category(self, category_name: str) -> Optional[dict]:
        return self.get_categories().get(str(category_name or "").strip().upper())

    def get_forced_action(self, category_name: str) -> Optional[str]:
        """Explicit category overrides outrank learned actions and read heuristics."""
        name = str(category_name or "").strip().upper()
        if name in self.get_force_keep_categories() or name in self.get_never_read_categories():
            return "KEEP"
        if name in self.get_force_read_categories():
            return "READ"
        return None

    def get_default_action(self, category_name: str) -> str:
        forced = self.get_forced_action(category_name)
        category = self.get_category(category_name)
        return forced or (category["default_action"] if category else "KEEP")

    def get_requires_action(self, category_name: str) -> bool:
        forced = self.get_forced_action(category_name)
        if forced:
            return forced == "KEEP"
        category = self.get_category(category_name)
        return category["requires_action"] if category else True

    def get_is_purchase(self, category_name: str) -> bool:
        category = self.get_category(category_name)
        return category["is_purchase"] if category else False

    def get_overrides(self) -> Dict[str, Any]:
        return self.config.get("overrides", {})

    def get_force_read_categories(self) -> List[str]:
        return self.get_overrides().get("force_read", [])

    def get_force_keep_categories(self) -> List[str]:
        return self.get_overrides().get("force_keep", [])

    def get_never_read_categories(self) -> List[str]:
        return self.get_overrides().get("never_read", [])

    def get_generate_categories(self) -> List[str]:
        return self.get_overrides().get("generate_categories", [])

    def get_receipt_type(self, category_name: str) -> Optional[str]:
        category = self.get_category(category_name)
        return category.get("receipt_type") if category else None

    def get_categories_for_receipt_type(self, receipt_type: str) -> List[str]:
        normalized_type = str(receipt_type or "").strip().upper()
        return [
            name for name in self.get_generate_categories()
            if self.get_receipt_type(name) == normalized_type
        ]

    def get_legacy_category_mappings(self) -> Dict[str, str]:
        return self.config.get("legacy_category_mappings", {})

    def get_category_aliases(self) -> Dict[str, str]:
        return self.config.get("category_aliases", {})

    def get_category_keyword_rules(self) -> List[dict]:
        return self.config.get("category_keyword_rules", [])

    def get_categories_with_action(self, action: str) -> List[str]:
        return [name for name in self.get_categories() if self.get_default_action(name) == action]

    def reload(self):
        self._load_config()


_category_config: Optional[CategoryConfig] = None


def get_category_config(config_dir: str = "config") -> CategoryConfig:
    global _category_config
    if _category_config is None:
        _category_config = CategoryConfig(config_dir)
    return _category_config


def invalidate_category_config() -> None:
    global _category_config
    _category_config = None
    logger.debug("CategoryConfig invalidated; will reload on next access")
