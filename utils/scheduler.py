from __future__ import annotations
# utils/scheduler.py
"""Scheduler utilities."""

import logging
import threading
import time
from typing import Dict, Any, List, Optional, Callable
from datetime import datetime

logger = logging.getLogger(__name__)


class AgentScheduler:
    """Simple scheduler for agent tasks."""
    
    def __init__(self, agent):
        self.agent = agent
        self.tasks: List[Dict[str, Any]] = []
        self.running = False
        self.thread: Optional[threading.Thread] = None
    
    def add_task(self, name: str, interval_minutes: int, func: Callable, enabled: bool = True) -> None:
        """Add a scheduled task."""
        self.tasks.append({
            'name': name,
            'interval_minutes': interval_minutes,
            'func': func,
            'enabled': enabled,
            'last_run': None,
        })
        logger.debug(f"Added task: {name} ({interval_minutes}min)")
    
    def start(self) -> None:
        """Start the scheduler."""
        if self.running:
            return
        
        self.running = True
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        logger.debug("Scheduler started")
    
    def stop(self) -> None:
        """Stop the scheduler."""
        self.running = False
        if self.thread:
            self.thread.join(timeout=5)
        logger.debug("Scheduler stopped")
    
    def _run(self) -> None:
        """Main scheduler loop."""
        while self.running:
            try:
                for task in self.tasks:
                    if task['enabled']:
                        try:
                            task['func']()
                            task['last_run'] = datetime.now().isoformat()
                            logger.debug(f"Ran task: {task['name']}")
                        except Exception as e:
                            logger.error(f"Task {task['name']} failed: {e}")
                
                # Sleep for 60 seconds before checking again
                for _ in range(60):
                    if not self.running:
                        return
                    time.sleep(1)
            except Exception as e:
                logger.error(f"Scheduler error: {e}")
                time.sleep(5)
    
    def get_status(self) -> Dict[str, Any]:
        """Get scheduler status."""
        return {
            'running': self.running,
            'tasks': [
                {
                    'name': t['name'],
                    'interval_minutes': t['interval_minutes'],
                    'enabled': t['enabled'],
                    'last_run': t['last_run'],
                }
                for t in self.tasks
            ]
        }


def create_process_notes_task(notes_agent):
    """Create a task for processing notes."""
    def task():
        try:
            if hasattr(notes_agent, 'process_notes'):
                notes_agent.process_notes()
        except Exception as e:
            logger.error(f"Notes processing failed: {e}")
    return task


def create_process_receipts_task(expenses_agent):
    """Create a task for processing receipts."""
    def task():
        try:
            if hasattr(expenses_agent, 'process_receipts'):
                expenses_agent.process_receipts()
        except Exception as e:
            logger.error(f"Receipts processing failed: {e}")
    return task


def create_process_gmail_task(gmail_manager):
    """Create a task for processing Gmail."""
    def task():
        try:
            if hasattr(gmail_manager, 'process_all'):
                gmail_manager.process_all(max_results=50)
        except Exception as e:
            logger.error(f"Gmail processing failed: {e}")
    return task
