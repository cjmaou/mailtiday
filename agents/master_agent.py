# ai_agent/agents/master_agent.py - Fix initialization

import logging
from typing import Dict, Any, Optional, TypedDict
from datetime import datetime
from pathlib import Path
from langgraph.graph import StateGraph, END

# Import agents
from agents.gmail_agent import GmailAgent
from agents.notes_agent import NotesAgent
from agents.expenses_agent import ExpensesAgent

# Import utilities
from utils.llm_utils import LLMClient
from utils.file_utils import FileManager
from utils.email_utils import EmailProcessor

from utils.scheduler import AgentScheduler, create_process_notes_task, create_process_receipts_task, create_process_emails_task


logger = logging.getLogger(__name__)

class AgentState(TypedDict):
    command: str
    data: Dict[str, Any]
    result: Optional[Dict[str, Any]]
    error: Optional[str]
    timestamp: str

class MasterAgent:
    def __init__(self, settings):
        self.settings = settings
        self.llm_client = LLMClient(settings)
        
        # Initialize utilities
        self.file_manager = FileManager()
        self.email_processor = EmailProcessor(settings)
        
        # Initialize agents
        self.gmail_agent = None
        self.notes_agent = None
        self.expenses_agent = None
        
        # Initialize all agents
        self._initialize_gmail_agent()
        self._initialize_notes_agent()
        self._initialize_expenses_agent()  # Make sure this is called
        
        # Build workflow
        self.workflow = self._build_workflow()
        self.processing_history = []
        
        # Log final status
        logger.info(f"Master Agent initialized. Expenses agent: {self.expenses_agent is not None}")
        if self.expenses_agent:
            logger.info(f"Expenses agent receipts dir: {self.expenses_agent.receipts_dir}")
        
        # Initialize scheduler
        self.scheduler = AgentScheduler(self)
        self._setup_scheduled_tasks()        
    
    def _initialize_gmail_agent(self):
        """Initialize Gmail agent"""
        try:
            self.gmail_agent = GmailAgent(self.settings, self.llm_client)
            logger.info("✅ Gmail agent initialized")
        except Exception as e:
            logger.error(f"Gmail init failed: {e}")
            self.gmail_agent = None
    
    def _initialize_notes_agent(self):
        """Initialize Notes agent"""
        try:
            self.notes_agent = NotesAgent(self.settings, self.llm_client)
            logger.info("✅ Notes agent initialized")
        except Exception as e:
            logger.error(f"Notes init failed: {e}")
            self.notes_agent = None
    
    def _initialize_expenses_agent(self):
        """Initialize Expenses agent - CRITICAL"""
        try:
            logger.info("Initializing Expenses Agent...")
            logger.info(f"Settings receipts dir: {self.settings.receipts_dir}")
            logger.info(f"Settings expenses CSV: {self.settings.expenses_csv}")
            
            self.expenses_agent = ExpensesAgent(self.settings, self.llm_client)
            
            # Verify it was created
            if self.expenses_agent:
                logger.info("✅ Expenses agent initialized successfully")
                logger.info(f"   Receipts dir: {self.expenses_agent.receipts_dir}")
                logger.info(f"   CSV path: {self.expenses_agent.expenses_csv}")
            else:
                logger.error("Expenses agent is None after initialization!")
                
        except ImportError as e:
            logger.error(f"ExpensesAgent import failed: {e}")
            self.expenses_agent = None
        except Exception as e:
            logger.error(f"Expenses init failed: {e}", exc_info=True)
            self.expenses_agent = None
    
    def _build_workflow(self):
        """Build the LangGraph workflow"""
        workflow = StateGraph(AgentState)
        
        workflow.add_node("process_command", self._process_command)
        workflow.add_node("validate_inputs", self._validate_inputs)
        workflow.add_node("gmail_task", self._handle_gmail)
        workflow.add_node("notes_task", self._handle_notes)
        workflow.add_node("expenses_task", self._handle_expenses)
        workflow.add_node("generate_report", self._generate_report)
        workflow.add_node("cleanup", self._cleanup)
        
        workflow.set_entry_point("process_command")
        workflow.add_edge("process_command", "validate_inputs")
        
        workflow.add_conditional_edges(
            "validate_inputs",
            self._route_command,
            {
                "gmail": "gmail_task",
                "notes": "notes_task",
                "expenses": "expenses_task",
                "end": "generate_report"
            }
        )
        
        workflow.add_edge("gmail_task", "generate_report")
        workflow.add_edge("notes_task", "generate_report")
        workflow.add_edge("expenses_task", "generate_report")
        workflow.add_edge("generate_report", "cleanup")
        workflow.add_edge("cleanup", END)
        
        return workflow.compile()
    
    def _process_command(self, state: AgentState) -> Dict[str, Any]:
        logger.info(f"Processing command: {state['command']}")
        parsed = self._parse_command(state['command'])
        self.processing_history.append({
            "timestamp": state['timestamp'],
            "command": state['command'],
            "status": "processing"
        })
        return {"data": {**state.get('data', {}), "parsed_command": parsed}}
    
    def _parse_command(self, command: str) -> Dict[str, Any]:
        command_lower = command.lower().strip()
        parsed = {"original": command, "action": None, "options": {}, "flags": []}
        
        if command_lower in ["process_receipts", "receipts", "expenses"]:
            parsed["action"] = "expenses"
            logger.info(f"Command '{command}' mapped to action: expenses")
        elif command_lower in ["process_notes", "notes"]:
            parsed["action"] = "notes"
        elif command_lower in ["process_emails", "emails", "gmail"]:
            parsed["action"] = "gmail"
        elif command_lower in ["expense_summary", "summary"]:
            parsed["action"] = "expense_summary"
        
        return parsed
    
    def _validate_inputs(self, state: AgentState) -> Dict[str, Any]:
        action = state.get('data', {}).get('parsed_command', {}).get('action', '')
        logger.info(f"Validating inputs for action: {action}")
        return {}
    
    def _route_command(self, state: AgentState) -> str:
        action = state.get('data', {}).get('parsed_command', {}).get('action', '')
        logger.info(f"Routing command with action: {action}")
        
        if action == "gmail":
            return "gmail"
        elif action == "notes":
            return "notes"
        elif action == "expenses":
            return "expenses"
        else:
            return "end"
    
    def _handle_gmail(self, state: AgentState) -> Dict[str, Any]:
        logger.info("Handling Gmail operation")
        if not self.gmail_agent:
            return {"error": "Gmail agent not available", "result": None}
        try:
            result = self.gmail_agent.process_emails()
            return {"result": result}
        except Exception as e:
            logger.error(f"Gmail error: {e}")
            return {"error": str(e)}
    
    def _handle_notes(self, state: AgentState) -> Dict[str, Any]:
        logger.info("Handling Notes operation")
        if not self.notes_agent:
            return {"error": "Notes agent not available", "result": None}
        try:
            result = self.notes_agent.process_notes()
            return {"result": result}
        except Exception as e:
            logger.error(f"Notes error: {e}")
            return {"error": str(e)}
    
    def _handle_expenses(self, state: AgentState) -> Dict[str, Any]:
        """Handle expenses operations - PROCESS RECEIPTS"""
        logger.info("=" * 40)
        logger.info("HANDLING EXPENSES OPERATION - PROCESSING RECEIPTS")
        logger.info("=" * 40)
        
        # Check if expenses agent exists
        if not self.expenses_agent:
            logger.error("Expenses agent is None! Check initialization.")
            return {
                "error": "Expenses agent not initialized. Check logs for errors.",
                "result": {"status": "error", "message": "Expenses agent unavailable"}
            }
        
        try:
            logger.info("Calling expenses_agent.process_receipts()...")
            result = self.expenses_agent.process_receipts()
            logger.info(f"Process receipts result: {result}")
            
            if self.processing_history:
                self.processing_history[-1]['expenses_result'] = result
            
            return {"result": result}
            
        except Exception as e:
            logger.error(f"Expenses error: {e}", exc_info=True)
            return {"error": str(e)}
    
    def _generate_report(self, state: AgentState) -> Dict[str, Any]:
        logger.info("Generating report")
        if state.get('error'):
            report = {"status": "error", "error": state['error']}
        else:
            report = {"status": "success", "result": state.get('result')}
        return {"data": {**state.get('data', {}), "report": report}}
    
    def _cleanup(self, state: AgentState) -> Dict[str, Any]:
        if self.processing_history:
            self.processing_history[-1]['status'] = 'completed'
            self.processing_history[-1]['success'] = state.get('error') is None
        logger.info("Cleanup completed")
        return {}
    
    def execute(self, command: str) -> Dict[str, Any]:
        logger.info(f"execute() called with command: '{command}'")
        
        try:
            initial_state: AgentState = {
                "command": command,
                "data": {},
                "result": None,
                "error": None,
                "timestamp": datetime.now().isoformat()
            }
            
            final_state = self.workflow.invoke(initial_state)
            
            return {
                "success": final_state.get('error') is None,
                "result": final_state.get('result'),
                "error": final_state.get('error'),
                "timestamp": final_state.get('timestamp')
            }
            
        except Exception as e:
            logger.error(f"Workflow error: {e}", exc_info=True)
            return {"success": False, "result": None, "error": str(e)}
    
    def get_status(self) -> Dict[str, Any]:
        return {
            "initialized": True,
            "agents": {
                "gmail": self.gmail_agent is not None,
                "notes": self.notes_agent is not None,
                "expenses": self.expenses_agent is not None
            },
            "history_count": len(self.processing_history)
        }


    def _setup_scheduled_tasks(self):
        """Setup scheduled tasks based on configuration"""
        from pathlib import Path
        import os
        
        # Read intervals from environment variables (default to 0 = disabled)
        notes_interval = int(os.getenv('SCHEDULE_NOTES_INTERVAL', '0'))  # 0 = disabled
        receipts_interval = int(os.getenv('SCHEDULE_RECEIPTS_INTERVAL', '0'))
        emails_interval = int(os.getenv('SCHEDULE_EMAILS_INTERVAL', '0'))
        
        # Add notes processing task
        if notes_interval > 0 and self.notes_agent:
            self.scheduler.add_task(
                name="process_notes",
                interval_minutes=notes_interval,
                func=create_process_notes_task(self.notes_agent),
                enabled=True
            )
            logger.info(f"Scheduled notes processing every {notes_interval} minutes")
        
        # Add receipts processing task
        if receipts_interval > 0 and self.expenses_agent:
            self.scheduler.add_task(
                name="process_receipts",
                interval_minutes=receipts_interval,
                func=create_process_receipts_task(self.expenses_agent),
                enabled=True
            )
            logger.info(f"Scheduled receipts processing every {receipts_interval} minutes")
        
        # Add emails processing task
        if emails_interval > 0 and self.gmail_agent:
            self.scheduler.add_task(
                name="process_emails",
                interval_minutes=emails_interval,
                func=create_process_emails_task(self.gmail_agent),
                enabled=True
            )
            logger.info(f"Scheduled emails processing every {emails_interval} minutes")
    
    def start_scheduler(self):
        """Start the background scheduler"""
        if self.scheduler.tasks:
            self.scheduler.start()
            logger.info("Scheduler started")
        else:
            logger.info("No scheduled tasks configured")
    
    def stop_scheduler(self):
        """Stop the background scheduler"""
        self.scheduler.stop()
    
    def get_scheduler_status(self) -> Dict[str, Any]:
        """Get scheduler status"""
        return self.scheduler.get_status()
    
    # Add to MasterAgent class in master_agent.py
    def list_commands(self):
        """Display available commands in CLI mode"""
        print("\n" + "=" * 60)
        print("AVAILABLE COMMANDS")
        print("=" * 60)
        
        print("\n📧 EMAIL COMMANDS:")
        print("  process_emails              - Check Gmail and mark non-important emails as READ")
        
        print("\n📝 NOTES COMMANDS:")
        print("  process_notes               - Summarize and organize notes from input/notes folder")
        
        print("\n💰 EXPENSE COMMANDS:")
        print("  process_receipts            - Process receipts from input/receipts folder")
        print("  expense_summary             - Get expense summary from output/expenses/expenses.csv")
        
        print("\n⏰ SCHEDULER COMMANDS:")
        print("  scheduler_status            - Show scheduled tasks status")
        print("  scheduler_enable <task>     - Enable a scheduled task")
        print("  scheduler_disable <task>    - Disable a scheduled task")
        
        print("\n📊 SYSTEM COMMANDS:")
        print("  status                      - Check agent status")
        print("  help                        - Show this help message")
        print("  quit / exit                 - Exit the application")
        
        print("\n" + "=" * 60)
        print("\n💡 Scheduled Tasks run automatically:")
        print("  • process_notes    - Every 30 minutes")
        print("  • process_receipts - Every 15 minutes")
        print("  • process_emails   - Every 60 minutes")
        print("=" * 60)
__all__ = ['MasterAgent', 'AgentState']