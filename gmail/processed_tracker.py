from __future__ import annotations
# gmail/processed_tracker.py

import json
import logging
import os
from pathlib import Path
from typing import Dict, Set, Optional, List
from threading import Lock

from gmail.settings import get_settings

logger = logging.getLogger(__name__)


class ProcessedEmailTracker:
    """
    Tracks processed email IDs with retention.
    Only marks an email as processed AFTER successful processing.
    """
    
    def __init__(self, retention_days: int = 7):
        settings = get_settings()
        
        # ✅ Use settings for cache file path
        self.cache_file = settings.processed_emails  # ~/.gmail_agent/cache/tracker_email.json
        self.retention_days = retention_days
        self._lock = Lock()
        self._data: Dict[str, str] = {}  # email_id -> timestamp
        self._processed_set: Set[str] = set()
        self._loaded = False
        self._load()
    
    def _load(self):
        """Load processed emails from cache file with automatic corruption recovery."""
        if not self.cache_file.exists():
            self._loaded = True
            return
        
        try:
            with open(self.cache_file, 'r') as f:
                data = json.load(f)
                self._data = data.get('emails', {})
                self._processed_set = set(self._data.keys())
            logger.debug(f"📂 Loaded {len(self._processed_set)} processed emails from {self.cache_file}")
        except Exception as e:
            # ✅ Automatically heal the 0-byte or corrupted tracking store file
            logger.warning(f"⚠️ Failed to load processed emails: {e}. Re-initializing clean tracking store file...")
            self._data = {}
            self._processed_set = set()
            try:
                self._save()
            except Exception as save_err:
                logger.error(f"❌ Failed to heal tracking file: {save_err}")
        finally:
            self._loaded = True
    
    def _save(self):
        """Atomically save processed emails, flushing and syncing before replace."""
        tmp_file = self.cache_file.with_suffix(self.cache_file.suffix + '.tmp')
        try:
            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
            with open(tmp_file, 'w', encoding='utf-8') as f:
                json.dump({'emails': self._data}, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_file, self.cache_file)
            logger.debug(f"💾 Saved {len(self._processed_set)} processed emails to {self.cache_file}")
        except Exception as e:
            try:
                tmp_file.unlink(missing_ok=True)
            except Exception:
                pass
            logger.warning(f"⚠️ Failed to save processed emails: {e}")
    
    def is_processed(self, email_id: str) -> bool:
        """Check if an email has been processed."""
        return str(email_id) in self._processed_set
    
    def mark_processed(self, email_id: str):
        """Mark an email as processed (only after successful processing)."""
        email_id = str(email_id)
        with self._lock:
            if email_id not in self._processed_set:
                import time
                self._data[email_id] = str(int(time.time()))
                self._processed_set.add(email_id)
                self._save()  # ✅ Save immediately for reliability
                logger.debug(f"✅ Marked {email_id[:10]}... as processed")
    
    def mark_processed_batch(self, email_ids: List[str]):
        """Mark multiple emails as processed individually for reliability."""
        if not email_ids:
            return
        
        success_count = 0
        failed_count = 0
        
        for email_id in email_ids:
            try:
                self.mark_processed(email_id)  # ✅ Each email saved individually
                success_count += 1
            except Exception as e:
                failed_count += 1
                logger.warning(f"⚠️ Failed to mark {email_id[:10]}... as processed: {e}")
        
        if failed_count > 0:
            logger.warning(f"⚠️ Batch processed: {success_count} succeeded, {failed_count} failed")
        else:
            logger.debug(f"✅ Batch marked {success_count} emails as processed")
    
    def mark_unprocessed(self, email_id: str):
        """Mark an email as unprocessed (for retry)."""
        email_id = str(email_id)
        with self._lock:
            if email_id in self._processed_set:
                del self._data[email_id]
                self._processed_set.remove(email_id)
                self._save()
                logger.debug(f"↩️ Marked {email_id[:10]}... as unprocessed for retry")
    
    def get_processed_count(self) -> int:
        """Get the number of processed emails."""
        return len(self._processed_set)
    
    def clear(self):
        """Clear all processed IDs."""
        with self._lock:
            self._data.clear()
            self._processed_set.clear()
            self._save()
            logger.debug("🧹 Cleared all processed email IDs")
    
    def cleanup_old(self):
        """Remove entries older than retention_days."""
        import time
        current_time = int(time.time())
        cutoff_time = current_time - (self.retention_days * 24 * 60 * 60)
        
        with self._lock:
            old_emails = [
                email_id for email_id, timestamp in self._data.items()
                if int(timestamp) < cutoff_time
            ]
            
            if old_emails:
                for email_id in old_emails:
                    del self._data[email_id]
                    self._processed_set.remove(email_id)
                self._save()
                logger.debug(f"🧹 Cleaned up {len(old_emails)} old processed email entries")


# ─── Singleton ──────────────────────────────────────────────────────────────

_tracker: Optional[ProcessedEmailTracker] = None


def get_processed_tracker() -> ProcessedEmailTracker:
    """Get or create the global ProcessedEmailTracker instance."""
    global _tracker
    
    if _tracker is None:
        _tracker = ProcessedEmailTracker()
    
    return _tracker