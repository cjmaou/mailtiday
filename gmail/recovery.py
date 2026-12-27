from __future__ import annotations
# ai_agent/gmail/recovery.py
"""
Crash recovery system for Gmail agent.
Automatically backs up and restores configuration.
"""

import os
import json
import shutil
import logging
from pathlib import Path
from datetime import datetime, timedelta
from typing import Dict, Optional, List, Any

logger = logging.getLogger(__name__)


def get_state_dir() -> Path:
    """Get the state directory (~/.gmail_agent/state/)."""
    home = Path.home()
    state_dir = home / ".gmail_agent" / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    return state_dir


def get_backup_dir() -> Path:
    """Get the backup directory (~/.gmail_agent/backups/)."""
    home = Path.home()
    backup_dir = home / ".gmail_agent" / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    return backup_dir


class RecoveryManager:
    """
    Crash recovery system.
    Automatically backs up and restores configuration.
    """
    
    def __init__(self):
        self.state_dir = get_state_dir()
        self.backup_dir = get_backup_dir()
        self._state_file = self.state_dir / "agent_state.json"
        self._state: Dict = {}
        self._load_state()
    
    def _load_state(self):
        """Load agent state from disk."""
        if self._state_file.exists():
            try:
                with open(self._state_file, 'r') as f:
                    self._state = json.load(f)
                logger.debug(f"📋 Loaded agent state (version {self._state.get('version', 'unknown')})")
            except Exception as e:
                logger.warning(f"Failed to load state: {e}")
                self._state = self._get_default_state()
        else:
            self._state = self._get_default_state()
            self._save_state()
    
    def _get_default_state(self) -> Dict:
        """Get default state."""
        return {
            "version": "1.0",
            "created": datetime.now().isoformat(),
            "last_updated": datetime.now().isoformat(),
            "processed_count": 0,
            "last_run": None,
            "errors": [],
            "learning_data": {},
        }
    
    def _save_state(self):
        """Save agent state to disk."""
        try:
            self._state["last_updated"] = datetime.now().isoformat()
            with open(self._state_file, 'w') as f:
                json.dump(self._state, f, indent=2)
        except Exception as e:
            logger.warning(f"Failed to save state: {e}")
    
    def update(self, key: str, value: Any):
        """Update a state value."""
        self._state[key] = value
        self._save_state()
    
    def get(self, key: str, default: Any = None) -> Any:
        """Get a state value."""
        return self._state.get(key, default)
    
    def increment_processed(self):
        """Increment processed count."""
        self._state["processed_count"] = self._state.get("processed_count", 0) + 1
        self._save_state()
    
    def set_last_run(self, success: bool):
        """Set last run status."""
        self._state["last_run"] = {
            "timestamp": datetime.now().isoformat(),
            "success": success,
        }
        self._save_state()
    
    def add_error(self, error: str):
        """Add an error to the log."""
        errors = self._state.get("errors", [])
        errors.append({
            "timestamp": datetime.now().isoformat(),
            "error": error,
        })
        # Keep only last 100 errors
        if len(errors) > 100:
            errors = errors[-100:]
        self._state["errors"] = errors
        self._save_state()
    
    def get_last_error(self) -> Optional[str]:
        """Get the last error."""
        errors = self._state.get("errors", [])
        if errors:
            return errors[-1].get("error")
        return None
    
    def create_backup(self, file_path: Path) -> Optional[Path]:
        """Create a backup of a file."""
        if not file_path.exists():
            return None
        
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        backup_path = self.backup_dir / f"{file_path.name}_{timestamp}.backup"
        
        try:
            shutil.copy2(file_path, backup_path)
            logger.debug(f"📦 Backup created: {backup_path}")
            return backup_path
        except Exception as e:
            logger.warning(f"Failed to create backup: {e}")
            return None
    
    def restore_backup(self, file_path: Path) -> bool:
        """Restore a file from the latest backup."""
        backups = sorted(self.backup_dir.glob(f"{file_path.name}_*.backup"), reverse=True)
        if not backups:
            logger.warning(f"No backup found for {file_path.name}")
            return False
        
        try:
            shutil.copy2(backups[0], file_path)
            logger.debug(f"🔄 Restored {file_path.name} from backup: {backups[0]}")
            return True
        except Exception as e:
            logger.warning(f"Failed to restore backup: {e}")
            return False
    
    def ensure_config(self, config_path: Path, default_content: str = "") -> bool:
        """Ensure a config file exists, restoring from backup if needed."""
        if config_path.exists():
            return True
        
        # Try to restore from backup
        if self.restore_backup(config_path):
            return True
        
        # Create default
        try:
            config_path.parent.mkdir(parents=True, exist_ok=True)
            with open(config_path, 'w') as f:
                f.write(default_content)
            logger.debug(f"📝 Created default config: {config_path}")
            return True
        except Exception as e:
            logger.error(f"Failed to create default config: {e}")
            return False
    
    def get_stats(self) -> Dict:
        """Get recovery statistics."""
        return {
            "state_file": str(self._state_file),
            "backup_dir": str(self._backup_dir),
            "processed_count": self._state.get("processed_count", 0),
            "errors_count": len(self._state.get("errors", [])),
            "last_run": self._state.get("last_run"),
            "backup_count": len(list(self.backup_dir.glob("*.backup"))),
        }


# ─── Singleton ──────────────────────────────────────────────────────────────

_recovery_manager = None


def get_recovery_manager() -> RecoveryManager:
    """Get the global recovery manager instance."""
    global _recovery_manager
    if _recovery_manager is None:
        _recovery_manager = RecoveryManager()
    return _recovery_manager