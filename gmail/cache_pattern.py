from __future__ import annotations
# ai_agent/gmail/cache_pattern.py
"""
Pattern cache for email classification.
Stored in ~/.gmail_agent/cache/
"""

import os
import json
import re
import logging
from pathlib import Path
from typing import Dict, Optional, List, Any, NamedTuple, Tuple
from datetime import datetime
from utils.env_loader import load_project_env  # noqa: F401

logger = logging.getLogger(__name__)


def get_cache_dir() -> Path:
    """Get the cache directory (~/.gmail_agent/cache/)."""
    home = Path.home()
    cache_dir = home / ".gmail_agent" / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir


class ExtractionResult(NamedTuple):
    success: bool
    amount: float
    vendor: str
    date: str
    card_last4: str


class PatternInfo(NamedTuple):
    pattern_id: str
    sender: str
    subject: str
    amount_pattern: str
    vendor_pattern: str
    date_pattern: str
    card_pattern: str


class PatternCache:
    """
    Self-learning pattern cache for email classification.
    Stores patterns learned from LLM extractions.
    """
    
    def __init__(self):
        # ✅ Store in ~/.gmail_agent/cache/
        cache_dir = get_cache_dir()
        self.cache_file = cache_dir / "patterns.json"
        self.patterns: List[Dict] = []
        self._stats = {"hits": 0, "misses": 0, "learned": 0}
        self._load()
    
    def _load(self):
        """Load patterns from cache."""
        if not self.cache_file.exists():
            logger.info("No pattern cache found, starting fresh")
            return
        
        try:
            with open(self.cache_file, 'r') as f:
                data = json.load(f)
            self.patterns = data.get("patterns", [])
            self._stats = data.get("stats", {"hits": 0, "misses": 0, "learned": 0})
            logger.info(f"📚 Loaded {len(self.patterns)} patterns from {self.cache_file}")
        except Exception as e:
            logger.warning(f"Failed to load pattern cache: {e}")
            self.patterns = []
    
    def _save(self):
        """Save patterns to cache."""
        try:
            data = {
                "version": "2.0",
                "updated": datetime.now().isoformat(),
                "patterns": self.patterns,
                "stats": self._stats
            }
            with open(self.cache_file, 'w') as f:
                json.dump(data, f, indent=2)
            logger.debug(f"Pattern cache saved to {self.cache_file}")
        except Exception as e:
            logger.warning(f"Failed to save pattern cache: {e}")
    
    def get(self, sender: str, subject: str, body: str) -> Tuple[Optional[PatternInfo], ExtractionResult]:
        """Check if this email matches a cached pattern."""
        for pattern in self.patterns:
            if pattern.get("sender", "").lower() == sender.lower():
                amount_pattern = pattern.get("amount_pattern", "")
                vendor_pattern = pattern.get("vendor_pattern", "")
                date_pattern = pattern.get("date_pattern", "")
                card_pattern = pattern.get("card_pattern", "")
                
                amount = 0.0
                vendor = ""
                date = ""
                card_last4 = "0000"
                success = False
                
                if amount_pattern:
                    match = re.search(amount_pattern, body, re.IGNORECASE | re.DOTALL)
                    if match:
                        try:
                            amount = float(match.group(1).replace(',', ''))
                            success = True
                        except (ValueError, IndexError):
                            pass
                
                if vendor_pattern:
                    match = re.search(vendor_pattern, body, re.IGNORECASE | re.DOTALL)
                    if match:
                        vendor = match.group(1).strip()
                        if vendor.startswith('WWW '):
                            vendor = vendor[4:]
                        success = True
                
                if date_pattern:
                    match = re.search(date_pattern, body, re.IGNORECASE | re.DOTALL)
                    if match:
                        date = match.group(1).strip()
                        success = True
                
                if card_pattern:
                    match = re.search(card_pattern, body, re.IGNORECASE | re.DOTALL)
                    if match:
                        card_last4 = match.group(1).strip()
                        success = True
                
                pattern_info = PatternInfo(
                    pattern_id=pattern.get("pattern_id", "unknown"),
                    sender=pattern.get("sender", ""),
                    subject=pattern.get("subject", ""),
                    amount_pattern=amount_pattern,
                    vendor_pattern=vendor_pattern,
                    date_pattern=date_pattern,
                    card_pattern=card_pattern
                )
                
                extraction = ExtractionResult(
                    success=success and amount > 0,
                    amount=amount,
                    vendor=vendor,
                    date=date,
                    card_last4=card_last4
                )
                
                if success and amount > 0:
                    self._stats["hits"] += 1
                    logger.debug(f"📐 Pattern hit: {vendor} ${amount}")
                else:
                    self._stats["misses"] += 1
                
                return pattern_info, extraction
        
        self._stats["misses"] += 1
        return None, ExtractionResult(False, 0.0, "", "", "0000")
    
    def learn_pattern(self, sender: str, subject: str, body: str, 
                     amount_pattern: str, vendor_pattern: str,
                     date_pattern: str = "", card_pattern: str = ""):
        """Learn a new pattern from successful extraction."""
        for pattern in self.patterns:
            if pattern.get("sender", "").lower() == sender.lower():
                pattern["subject"] = subject
                pattern["amount_pattern"] = amount_pattern or pattern.get("amount_pattern", "")
                pattern["vendor_pattern"] = vendor_pattern or pattern.get("vendor_pattern", "")
                pattern["date_pattern"] = date_pattern or pattern.get("date_pattern", "")
                pattern["card_pattern"] = card_pattern or pattern.get("card_pattern", "")
                pattern["last_updated"] = datetime.now().isoformat()
                pattern["uses"] = pattern.get("uses", 0) + 1
                self._stats["learned"] += 1
                self._save()
                logger.info(f"📚 Updated pattern for: {sender}")
                return
        
        pattern_id = f"pattern_{len(self.patterns) + 1}"
        new_pattern = {
            "pattern_id": pattern_id,
            "sender": sender,
            "subject": subject,
            "amount_pattern": amount_pattern,
            "vendor_pattern": vendor_pattern,
            "date_pattern": date_pattern or "",
            "card_pattern": card_pattern or "",
            "created": datetime.now().isoformat(),
            "last_updated": datetime.now().isoformat(),
            "uses": 1
        }
        
        self.patterns.append(new_pattern)
        self._stats["learned"] += 1
        self._save()
        logger.info(f"📚 Learned new pattern: {sender} (ID: {pattern_id})")
    
    def get_stats(self) -> Dict:
        """Get cache statistics."""
        total = self._stats.get("hits", 0) + self._stats.get("misses", 0)
        hit_rate = round(self._stats.get("hits", 0) / (total + 1) * 100, 1)
        
        return {
            "total_patterns": len(self.patterns),
            "hits": self._stats.get("hits", 0),
            "misses": self._stats.get("misses", 0),
            "learned": self._stats.get("learned", 0),
            "hit_rate": hit_rate,
            "cache_file": str(self.cache_file)
        }
    
    def clear(self):
        """Clear all patterns."""
        self.patterns = []
        self._stats = {"hits": 0, "misses": 0, "learned": 0}
        if self.cache_file.exists():
            self.cache_file.unlink()
        logger.info("Pattern cache cleared")


# Global instance
_pattern_cache = None


def get_pattern_cache() -> PatternCache:
    """Get the global pattern cache instance."""
    global _pattern_cache
    if _pattern_cache is None:
        _pattern_cache = PatternCache()
    return _pattern_cache