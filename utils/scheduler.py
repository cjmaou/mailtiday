# ai_agent/utils/scheduler.py

import threading
import time
import logging
from datetime import datetime
from typing import Dict, Any, Callable

logger = logging.getLogger(__name__)


class AgentScheduler:
    """Scheduler to run agents automatically at intervals"""
    
    def __init__(self, master_agent):
        self.master_agent = master_agent
        self.running = False
        self.thread = None
        self.tasks = []
    
    def add_task(self, name: str, interval_minutes: int, func: Callable, enabled: bool = True):
        """Add a scheduled task"""
        self.tasks.append({
            'name': name,
            'interval': interval_minutes * 60,
            'func': func,
            'enabled': enabled,
            'last_run': None,
            'next_run': None
        })
        logger.info(f"Added scheduled task: {name} every {interval_minutes} minutes")
    
    def run_task(self, task: Dict[str, Any]):
        """Run a single task"""
        try:
            logger.info(f"🔄 Running scheduled task: {task['name']}")
            start_time = datetime.now()
            
            result = task['func']()
            
            end_time = datetime.now()
            duration = (end_time - start_time).total_seconds()
            
            logger.info(f"✅ Completed {task['name']} in {duration:.2f}s")
            
        except Exception as e:
            logger.error(f"❌ Scheduled task {task['name']} failed: {e}")
    
    def _run_loop(self):
        """Main scheduler loop"""
        logger.info("Scheduler loop started")
        
        while self.running:
            current_time = time.time()
            
            for task in self.tasks:
                if not task['enabled']:
                    continue
                
                if task['next_run'] is None or current_time >= task['next_run']:
                    self.run_task(task)
                    task['last_run'] = datetime.now()
                    task['next_run'] = current_time + task['interval']
            
            time.sleep(10)
    
    def start(self):
        """Start the scheduler in a background thread"""
        if self.running:
            logger.warning("Scheduler already running")
            return
        
        current_time = time.time()
        for task in self.tasks:
            if task['enabled']:
                offset = hash(task['name']) % 60
                task['next_run'] = current_time + offset
        
        self.running = True
        self.thread = threading.Thread(target=self._run_loop, daemon=True)
        self.thread.start()
        logger.info(f"Scheduler started with {len(self.tasks)} tasks")
    
    def stop(self):
        """Stop the scheduler"""
        self.running = False
        if self.thread:
            self.thread.join(timeout=int(os.getenv("GMAIL_AGENT_5", "5")))
        logger.info("Scheduler stopped")
    
    def get_status(self) -> Dict[str, Any]:
        """Get scheduler status"""
        status = {
            'running': self.running,
            'tasks': []
        }
        
        for task in self.tasks:
            task_status = {
                'name': task['name'],
                'interval_minutes': task['interval'] / 60,
                'enabled': task['enabled'],
                'last_run': task['last_run'].isoformat() if task['last_run'] else None,
                'next_run': datetime.fromtimestamp(task['next_run']).isoformat() if task['next_run'] else None
            }
            status['tasks'].append(task_status)
        
        return status


# Task creator functions
def create_process_notes_task(notes_agent):
    """Create a task to process notes"""
    def task():
        if notes_agent:
            return notes_agent.process_notes()
        return {"status": "error", "message": "Notes agent not available"}
    return task


def create_process_receipts_task(expenses_agent):
    """Create a task to process receipts"""
    def task():
        if expenses_agent:
            return expenses_agent.process_receipts()
        return {"status": "error", "message": "Expenses agent not available"}
    return task


def create_gmail_task(gmail_unified_agent):
    """Create a task to process Gmail (unified agent)"""
    def task():
        if gmail_unified_agent:
            return gmail_unified_agent.run()
        return {"status": "error", "message": "Gmail agent not available"}
    return task


__all__ = [
    'AgentScheduler',
    'create_process_notes_task',
    'create_process_receipts_task',
    'create_gmail_task'
]