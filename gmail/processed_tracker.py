# ai_agent/gmail/processed_tracker.py
"""
Track processed emails to prevent duplicate processing.
Uses a persistent JSON file with email IDs and timestamps.
"""

import json
import logging
from pathlib import Path
from datetime import datetime, timedelta
from typing import Set, Optional, Dict, List
from threading import Lock

logger = logging.getLogger(__name__)


class ProcessedEmailTracker:
    """
    Tracks processed email IDs to prevent duplicate processing.
    
    Features:
    - Persistent storage in JSON file
    - Thread-safe operations
    - Automatic cleanup of old entries
    - Configurable retention period
    """
    
    def __init__(self, cache_dir: Optional[Path] = None, retention_days: int = 7):
        """
        Initialize the tracker.
        
        Args:
            cache_dir: Directory to store the tracking file
            retention_days: Number of days to keep processed email IDs
        """
        if cache_dir is None:
            cache_dir = Path.home() / ".ai_agent" / "cache"
        
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        
        self.tracker_file = self.cache_dir / "processed_emails.json"
        self.retention_days = retention_days
        self._lock = Lock()
        self._data: Dict[str, str] = {}  # email_id -> timestamp
        self._loaded = False
        
        # Also maintain a set for quick lookups
        self._processed_set: Set[str] = set()
        
        self._load()
    
    def _load(self) -> None:
        """Load processed emails from disk."""
        with self._lock:
            if not self.tracker_file.exists():
                self._data = {}
                self._processed_set = set()
                self._loaded = True
                return
            
            try:
                with open(self.tracker_file, 'r', encoding='utf-8') as f:
                    self._data = json.load(f)
                
                # Clean up old entries
                self._cleanup_old_entries()
                
                # Build the set for quick lookups
                self._processed_set = set(self._data.keys())
                
                logger.info(f"📋 Loaded {len(self._data)} processed email IDs")
                self._loaded = True
                
            except Exception as e:
                logger.warning(f"Failed to load processed emails: {e}")
                self._data = {}
                self._processed_set = set()
                self._loaded = True
    
    def _cleanup_old_entries(self) -> None:
        """Remove entries older than retention_days."""
        cutoff = datetime.now() - timedelta(days=self.retention_days)
        cutoff_str = cutoff.isoformat()
        
        old_keys = [k for k, v in self._data.items() if v < cutoff_str]
        
        if old_keys:
            for key in old_keys:
                del self._data[key]
            logger.debug(f"Cleaned up {len(old_keys)} old entries")
    
    def _save(self) -> None:
        """Save processed emails to disk."""
        with self._lock:
            try:
                # Clean up before saving
                self._cleanup_old_entries()
                
                with open(self.tracker_file, 'w', encoding='utf-8') as f:
                    json.dump(self._data, f, indent=2, ensure_ascii=False)
                
                # Update the set
                self._processed_set = set(self._data.keys())
                
            except Exception as e:
                logger.warning(f"Failed to save processed emails: {e}")
    
    def is_processed(self, email_id: str) -> bool:
        """
        Check if an email has already been processed.
        
        Args:
            email_id: The Gmail message ID
            
        Returns:
            True if already processed, False otherwise
        """
        if not self._loaded:
            self._load()
        
        return email_id in self._processed_set
    
    def mark_processed(self, email_id: str) -> None:
        """
        Mark an email as processed.
        
        Args:
            email_id: The Gmail message ID
        """
        if not self._loaded:
            self._load()
        
        with self._lock:
            self._data[email_id] = datetime.now().isoformat()
            self._processed_set.add(email_id)
        
        # Save periodically (not on every call to avoid I/O overhead)
        self._save()
    
    def mark_processed_batch(self, email_ids: List[str]) -> None:
        """
        Mark multiple emails as processed in batch.
        
        Args:
            email_ids: List of Gmail message IDs
        """
        if not email_ids:
            return
        
        if not self._loaded:
            self._load()
        
        now = datetime.now().isoformat()
        
        with self._lock:
            for email_id in email_ids:
                self._data[email_id] = now
                self._processed_set.add(email_id)
        
        self._save()
    
    def get_processed_count(self) -> int:
        """Get the number of processed emails tracked."""
        if not self._loaded:
            self._load()
        return len(self._data)
    
    def get_stats(self) -> Dict:
        """Get statistics about the tracker."""
        if not self._loaded:
            self._load()
        
        return {
            "total_processed": len(self._data),
            "retention_days": self.retention_days,
            "oldest": min(self._data.values()) if self._data else None,
            "newest": max(self._data.values()) if self._data else None,
        }
    
    def clear(self) -> None:
        """Clear all tracked emails (use with caution)."""
        with self._lock:
            self._data = {}
            self._processed_set = set()
        
        self._save()
        logger.info("🗑️ Cleared all processed email tracking")
    
    def cleanup(self) -> int:
        """Manually trigger cleanup of old entries."""
        with self._lock:
            before = len(self._data)
            self._cleanup_old_entries()
            after = len(self._data)
        
        self._save()
        removed = before - after
        if removed > 0:
            logger.info(f"🧹 Cleaned up {removed} old entries")
        return removed


# Singleton instance
_tracker: Optional[ProcessedEmailTracker] = None


def get_processed_tracker() -> ProcessedEmailTracker:
    """Get the global processed email tracker instance."""
    global _tracker
    if _tracker is None:
        _tracker = ProcessedEmailTracker()
    return _tracker