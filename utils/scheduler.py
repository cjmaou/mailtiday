# ai_agent/utils/scheduler.py

import threading
import time
import logging
from datetime import datetime
from typing import Dict, Any, Callable, Optional

from agents.gmail_subgraph import build_gmail_subgraph, GmailState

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
            'interval': interval_minutes * 60,  # Convert to seconds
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
            
            # Handle different result formats
            if isinstance(result, dict):
                message = result.get('message', result.get('status', 'Success'))
                logger.info(f"✅ Completed {task['name']} in {duration:.2f}s: {message}")
            else:
                logger.info(f"✅ Completed {task['name']} in {duration:.2f}s")
            
        except Exception as e:
            logger.error(f"❌ Scheduled task {task['name']} failed: {e}", exc_info=True)
    
    def _run_loop(self):
        """Main scheduler loop"""
        logger.info("Scheduler loop started")
        
        while self.running:
            current_time = time.time()
            
            for task in self.tasks:
                if not task['enabled']:
                    continue
                
                # Check if it's time to run this task
                if task['next_run'] is None or current_time >= task['next_run']:
                    # Run the task
                    self.run_task(task)
                    
                    # Schedule next run
                    task['last_run'] = datetime.now()
                    task['next_run'] = current_time + task['interval']
                    
                    logger.debug(f"Task {task['name']} scheduled next run in {task['interval']}s")
            
            # Sleep for 10 seconds before checking again
            time.sleep(10)
    
    def start(self):
        """Start the scheduler in a background thread"""
        if self.running:
            logger.warning("Scheduler already running")
            return
        
        # Initialize next run times
        current_time = time.time()
        for task in self.tasks:
            if task['enabled']:
                # Add random offset to avoid all tasks running at once
                offset = hash(task['name']) % 60  # Random offset up to 60 seconds
                task['next_run'] = current_time + offset
        
        self.running = True
        self.thread = threading.Thread(target=self._run_loop, daemon=True)
        self.thread.start()
        logger.info(f"Scheduler started with {len(self.tasks)} tasks")
    
    def stop(self):
        """Stop the scheduler"""
        self.running = False
        if self.thread:
            self.thread.join(timeout=5)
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


################
# Task wrapper functions
################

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

def create_process_emails_task(gmail_agent):
    """Create a task to process emails using the Gmail subgraph"""
    def task():
        if not gmail_agent:
            return {"status": "error", "message": "Gmail agent not available"}
        
        try:
            # Check if subgraph is already built and attached to the agent
            if hasattr(gmail_agent, 'subgraph') and gmail_agent.subgraph:
                # Use pre-built subgraph
                return _run_gmail_subgraph(gmail_agent.subgraph)
            else:
                # Fall back to legacy method if subgraph not available
                if hasattr(gmail_agent, 'process_emails'):
                    logger.warning("Using legacy GmailAgent.process_emails() method")
                    return gmail_agent.process_emails()
                else:
                    return {
                        "status": "error", 
                        "message": "Gmail agent has no process_emails method and no subgraph attached"
                    }
        except Exception as e:
            logger.error(f"Error in create_process_emails_task: {e}", exc_info=True)
            return {"status": "error", "message": str(e)}
    
    return task


def create_process_emails_with_subgraph_task(gmail_agent, expenses_agent, llm_client, settings):
    """
    Create a task to process emails using the Gmail subgraph.
    This is the recommended approach for new implementations.
    
    Parameters:
    - gmail_agent: Authenticated GmailAgent instance
    - expenses_agent: ExpensesAgent instance for deduplication
    - llm_client: LLM client for classification
    - settings: Settings object with configuration
    """
    # Build the subgraph once
    try:
        subgraph = build_gmail_subgraph(
            gmail_agent=gmail_agent,
            expenses_agent=expenses_agent,
            llm_client=llm_client,
            settings=settings
        )
        logger.info("Gmail subgraph built successfully for scheduled task")
        
        # Attach subgraph to gmail_agent for potential reuse
        gmail_agent.subgraph = subgraph
        
    except Exception as e:
        logger.error(f"Failed to build Gmail subgraph: {e}")
        subgraph = None
    
    def task():
        if not subgraph:
            return {
                "status": "error",
                "message": "Gmail subgraph not available - check authentication and configuration"
            }
        
        return _run_gmail_subgraph(subgraph)
    
    return task


def _run_gmail_subgraph(subgraph) -> Dict[str, Any]:
    """Helper function to run the Gmail subgraph"""
    try:
        # Create initial state
        initial_state: GmailState = {
            "max_results": 50,  # Can be made configurable
            "raw_messages": [],
            "classified": [],
            "receipt_paths": [],
            "generated_receipts": [],
            "duplicate_pairs": [],
            "marked_read_count": 0,
            "errors": []
        }
        
        # Run the subgraph
        final_state = subgraph.invoke(initial_state)
        
        # Extract result from the final state
        result = final_state.get("result", {})
        
        # Log summary
        processed = result.get("processed", 0)
        marked_read = result.get("marked_read", 0)
        attachments = result.get("attachments_saved", 0)
        receipts = result.get("generated_receipts", 0)
        duplicates = result.get("duplicates_found", 0)
        errors = result.get("errors", [])
        
        logger.info(
            f"Gmail processing completed: "
            f"processed={processed}, "
            f"marked_read={marked_read}, "
            f"attachments={attachments}, "
            f"receipts={receipts}, "
            f"duplicates={duplicates}, "
            f"errors={len(errors)}"
        )
        
        if errors:
            logger.warning(f"Errors in Gmail processing: {errors[:3]}")
        
        return {
            "status": "success",
            "processed": processed,
            "marked_read": marked_read,
            "attachments_saved": attachments,
            "generated_receipts": receipts,
            "duplicates_found": duplicates,
            "errors": errors,
            "message": result.get("message", f"Processed {processed} emails, marked {marked_read} as read"),
            "timestamp": datetime.now().isoformat()
        }
        
    except Exception as e:
        logger.error(f"Error running Gmail subgraph: {e}", exc_info=True)
        return {
            "status": "error",
            "message": str(e),
            "timestamp": datetime.now().isoformat()
        }


# Backward compatibility wrapper
def create_gmail_subgraph_task(gmail_agent, expenses_agent=None, llm_client=None, settings=None):
    """
    Wrapper function that provides backward compatibility while encouraging
    use of the new subgraph approach.
    
    If expenses_agent, llm_client, and settings are provided, uses subgraph.
    Otherwise falls back to legacy method.
    """
    if all([expenses_agent, llm_client, settings]):
        return create_process_emails_with_subgraph_task(
            gmail_agent, expenses_agent, llm_client, settings
        )
    else:
        logger.info("Using legacy GmailAgent.process_emails() - no subgraph dependencies provided")
        return create_process_emails_task(gmail_agent)