from __future__ import annotations
"""
CacheManager - Unified facade for all caches.

Manages:
- PatternCache (structured patterns from LLM learning)
- SenderCache (sender importance cache)  
- UserRuleStore (user-defined rules)
- ProcessedTracker (processed email tracker)

Uses settings from settings.py and config.env
"""

import logging
from pathlib import Path
from typing import Dict, Any, Optional, List, Callable
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class CacheInfo:
    """Information about a cache."""
    name: str
    description: str
    path: Path
    size: int
    stats: Dict[str, Any]


class CacheManager:
    """Unified facade for all caches."""
    
    def __init__(self, settings):
        self.settings = settings
        self._caches: Dict[str, Dict] = {}
        self._register_default_caches()
    
    def _register_default_caches(self):
        """Register all default caches using settings paths."""
        # Pattern cache - has get_stats()
        try:
            from gmail.cache_pattern import get_pattern_cache
            pattern_cache = get_pattern_cache()
            self.register(
                name="patterns",
                description="Structured patterns learned from LLM extractions",
                cache_obj=pattern_cache,
                stats_fn=lambda: pattern_cache.get_stats() if hasattr(pattern_cache, 'get_stats') else {"total": 0},
                clear_fn=lambda: pattern_cache.clear() if hasattr(pattern_cache, 'clear') else None,
                export_fn=lambda: pattern_cache.patterns if hasattr(pattern_cache, 'patterns') else {},
                import_fn=lambda data: pattern_cache.learn_pattern(
                    data.get('sender', ''),
                    data.get('subject', ''),
                    data.get('body', ''),
                    data.get('amount_pattern', ''),
                    data.get('vendor_pattern', '')
                ) if hasattr(pattern_cache, 'learn_pattern') else None
            )
        except ImportError as e:
            logger.warning(f"Could not register pattern cache: {e}")
        except Exception as e:
            logger.warning(f"Error registering pattern cache: {e}")
        
        # Sender cache - has stats() not get_stats()
        try:
            from gmail.cache_sender import get_sender_cache
            sender_cache = get_sender_cache()
            self.register(
                name="senders",
                description="Sender importance cache",
                cache_obj=sender_cache,
                stats_fn=lambda: sender_cache.stats() if hasattr(sender_cache, 'stats') else {"total": 0},
                clear_fn=lambda: sender_cache.clear() if hasattr(sender_cache, 'clear') else None,
                export_fn=lambda: sender_cache.get_all() if hasattr(sender_cache, 'get_all') else {},
                import_fn=lambda data: None  # SenderCache doesn't have import_data
            )
        except ImportError as e:
            logger.warning(f"Could not register sender cache: {e}")
        except Exception as e:
            logger.warning(f"Error registering sender cache: {e}")
        
        # User rules store - has get_stats()
        try:
            from learning.user_rule_store import get_user_rule_store
            rule_store = get_user_rule_store()
            self.register(
                name="user_rules",
                description="User-defined classification rules",
                cache_obj=rule_store,
                stats_fn=lambda: rule_store.get_stats() if hasattr(rule_store, 'get_stats') else {"total": 0},
                clear_fn=lambda: rule_store.clear() if hasattr(rule_store, 'clear') else None,
                export_fn=lambda: rule_store.rules if hasattr(rule_store, 'rules') else {},
                import_fn=lambda data: None
            )
        except ImportError as e:
            logger.warning(f"Could not register user rules cache: {e}")
        except Exception as e:
            logger.warning(f"Error registering user rules cache: {e}")
        
        # Processed tracker
        try:
            from gmail.processed_tracker import get_processed_tracker
            tracker = get_processed_tracker()
            self.register(
                name="processed",
                description="Processed email tracker",
                cache_obj=tracker,
                stats_fn=lambda: {"total": tracker.get_processed_count() if hasattr(tracker, 'get_processed_count') else 0},
                clear_fn=lambda: tracker.clear() if hasattr(tracker, 'clear') else None,
                export_fn=lambda: {},  # No export method
                import_fn=lambda data: None
            )
        except ImportError as e:
            logger.warning(f"Could not register processed tracker: {e}")
        except Exception as e:
            logger.warning(f"Error registering processed tracker: {e}")
    
    def register(
        self,
        name: str,
        description: str,
        cache_obj: Any,
        stats_fn: Callable,
        clear_fn: Callable,
        export_fn: Callable,
        import_fn: Callable
    ):
        """Register a cache with the manager."""
        self._caches[name] = {
            "description": description,
            "object": cache_obj,
            "stats_fn": stats_fn,
            "clear_fn": clear_fn,
            "export_fn": export_fn,
            "import_fn": import_fn,
        }
        logger.debug(f"Registered cache: {name}")
    
    def list_caches(self) -> List[str]:
        """List all registered cache names."""
        return list(self._caches.keys())
    
    def get_info(self, name: str) -> Optional[CacheInfo]:
        """Get information about a cache."""
        if name not in self._caches:
            return None
        
        cache = self._caches[name]
        try:
            stats = cache["stats_fn"]()
        except Exception as e:
            logger.warning(f"Failed to get stats for {name}: {e}")
            stats = {"error": str(e), "total": 0}
        
        # Try to get path from cache object
        path = None
        if hasattr(cache["object"], "cache_file"):
            path = cache["object"].cache_file
        elif hasattr(cache["object"], "_path"):
            path = cache["object"]._path
        elif hasattr(cache["object"], "path"):
            path = cache["object"].path
        
        # Get size (number of entries)
        size = stats.get("total", 0) or stats.get("total_senders", 0) or stats.get("processed_count", 0)
        
        return CacheInfo(
            name=name,
            description=cache["description"],
            path=path or Path("unknown"),
            size=size,
            stats=stats
        )
    
    def get_stats(self, name: str) -> Optional[Dict[str, Any]]:
        """Get statistics for a cache."""
        if name not in self._caches:
            return None
        try:
            return self._caches[name]["stats_fn"]()
        except Exception as e:
            logger.warning(f"Failed to get stats for {name}: {e}")
            return {"error": str(e)}
    
    def get_all_stats(self) -> Dict[str, Dict[str, Any]]:
        """Get statistics for all caches."""
        result = {}
        for name in self._caches:
            result[name] = self.get_stats(name)
        return result
    
    def clear_cache(self, name: str) -> bool:
        """Clear a specific cache."""
        if name not in self._caches:
            return False
        try:
            clear_fn = self._caches[name]["clear_fn"]
            if clear_fn:
                clear_fn()
                logger.info(f"✅ Cleared cache: {name}")
                return True
            else:
                logger.warning(f"No clear function for cache: {name}")
                return False
        except Exception as e:
            logger.error(f"❌ Failed to clear cache {name}: {e}")
            return False
    
    def clear_all(self) -> Dict[str, bool]:
        """Clear all caches."""
        results = {}
        for name in self._caches:
            results[name] = self.clear_cache(name)
        return results
    
    def export_cache(self, name: str) -> Optional[Dict[str, Any]]:
        """Export a cache to a dictionary."""
        if name not in self._caches:
            return None
        try:
            export_fn = self._caches[name]["export_fn"]
            if export_fn:
                return export_fn()
            else:
                logger.warning(f"No export function for cache: {name}")
                return {}
        except Exception as e:
            logger.error(f"❌ Failed to export cache {name}: {e}")
            return None
    
    def import_cache(self, name: str, data: Dict[str, Any]) -> bool:
        """Import data into a cache."""
        if name not in self._caches:
            return False
        try:
            import_fn = self._caches[name]["import_fn"]
            if import_fn:
                import_fn(data)
                logger.info(f"✅ Imported data into cache: {name}")
                return True
            else:
                logger.warning(f"No import function for cache: {name}")
                return False
        except Exception as e:
            logger.error(f"❌ Failed to import cache {name}: {e}")
            return False
    
    def get_summary(self) -> Dict[str, Any]:
        """Get a summary of all caches."""
        summary = {
            "total_caches": len(self._caches),
            "caches": {}
        }
        for name in self._caches:
            info = self.get_info(name)
            if info:
                summary["caches"][name] = {
                    "description": info.description,
                    "size": info.size,
                    "path": str(info.path),
                    "stats": info.stats
                }
            else:
                summary["caches"][name] = {
                    "description": self._caches[name]["description"],
                    "size": 0,
                    "path": "unknown",
                    "stats": {"error": "Failed to get stats"}
                }
        return summary


# ─── Singleton ──────────────────────────────────────────────────────────────
_cache_manager: Optional[CacheManager] = None


def get_cache_manager(settings=None) -> CacheManager:
    """Get the singleton CacheManager instance."""
    global _cache_manager
    if _cache_manager is None:
        if settings is None:
            from gmail.settings import get_settings
            settings = get_settings()
        _cache_manager = CacheManager(settings)
    return _cache_manager