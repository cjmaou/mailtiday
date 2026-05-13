# ai_agent/agents/master_agent.py - Complete fixed version

import logging
from typing import Dict, Any, Optional, TypedDict
from datetime import datetime
from pathlib import Path
from langgraph.graph import StateGraph, END

# Import agents with error handling
try:
    from agents.gmail_agent import GmailAgent
except ImportError as e:
    logging.warning(f"Could not import GmailAgent: {e}")
    GmailAgent = None

try:
    from agents.notes_agent import NotesAgent
except ImportError as e:
    logging.warning(f"Could not import NotesAgent: {e}")
    NotesAgent = None

try:
    from agents.expenses_agent import ExpensesAgent
except ImportError as e:
    logging.warning(f"Could not import ExpensesAgent: {e}")
    ExpensesAgent = None

# Import utilities
from utils.llm_utils import LLMClient
from utils.file_utils import FileManager
from utils.email_utils import EmailProcessor

logger = logging.getLogger(__name__)

# Define state as TypedDict (required for LangGraph)
class AgentState(TypedDict):
    """State for LangGraph workflow"""
    command: str
    data: Dict[str, Any]
    result: Optional[Dict[str, Any]]
    error: Optional[str]
    timestamp: str

class MasterAgent:
    """Master agent coordinating all sub-agents with utility integrations"""
    
    def __init__(self, settings):
        self.settings = settings
        self.llm_client = LLMClient(settings)
        
        # Initialize utilities
        self.file_manager = FileManager()
        self.email_processor = EmailProcessor(settings)
        
        # Initialize agents with error handling
        self.gmail_agent = None
        self.notes_agent = None
        self.expenses_agent = None
        
        self._initialize_agents()
        
        # Build LangGraph workflow
        self.workflow = self._build_workflow()
        
        # Track processing history
        self.processing_history = []
        
        logger.info("Master Agent initialized successfully")
    
    def _initialize_agents(self):
        """Initialize all agents with proper error handling"""
        try:
            if GmailAgent is not None:
                self.gmail_agent = GmailAgent(self.settings, self.llm_client)
                logger.info("Gmail agent initialized")
            else:
                logger.warning("GmailAgent class not available")
        except Exception as e:
            logger.error(f"Failed to initialize Gmail agent: {e}")
            self.gmail_agent = None
        
        try:
            if NotesAgent is not None:
                self.notes_agent = NotesAgent(self.settings, self.llm_client)
                logger.info("Notes agent initialized")
            else:
                logger.warning("NotesAgent class not available")
        except Exception as e:
            logger.error(f"Failed to initialize Notes agent: {e}")
            self.notes_agent = None
        
        try:
            if ExpensesAgent is not None:
                self.expenses_agent = ExpensesAgent(self.settings, self.llm_client)
                logger.info("Expenses agent initialized")
            else:
                logger.warning("ExpensesAgent class not available")
        except Exception as e:
            logger.error(f"Failed to initialize Expenses agent: {e}")
            self.expenses_agent = None
    
    def _build_workflow(self):
        """Build the LangGraph workflow with expense summary support"""
        workflow = StateGraph(AgentState)
        
        # Add nodes
        workflow.add_node("process_command", self._process_command)
        workflow.add_node("validate_inputs", self._validate_inputs)
        workflow.add_node("gmail_task", self._handle_gmail)
        workflow.add_node("notes_task", self._handle_notes)
        workflow.add_node("expenses_task", self._handle_expenses)
        workflow.add_node("expense_summary_task", self._handle_expense_summary)  # NEW node
        workflow.add_node("generate_report", self._generate_report)
        workflow.add_node("cleanup", self._cleanup)
        
        # Set entry point
        workflow.set_entry_point("process_command")
        
        # Add edge from process_command to validate_inputs
        workflow.add_edge("process_command", "validate_inputs")
        
        # Add conditional edges from validate_inputs
        workflow.add_conditional_edges(
            "validate_inputs",
            self._route_command,
            {
                "gmail": "gmail_task",
                "notes": "notes_task", 
                "expenses": "expenses_task",
                "expense_summary": "expense_summary_task",  # NEW routing
                "end": "generate_report"
            }
        )
        
        # Add edges from each task to generate_report
        workflow.add_edge("gmail_task", "generate_report")
        workflow.add_edge("notes_task", "generate_report")
        workflow.add_edge("expenses_task", "generate_report")
        workflow.add_edge("expense_summary_task", "generate_report")  # NEW edge
        
        # Add final edges
        workflow.add_edge("generate_report", "cleanup")
        workflow.add_edge("cleanup", END)
        
        return workflow.compile()

    
    def _process_command(self, state: AgentState) -> Dict[str, Any]:
        """Process the incoming command"""
        logger.info(f"Processing command: {state['command']}")
        
        # Parse command - FIXED to recognize process_notes and process_receipts
        parsed = self._parse_command(state['command'])
        logger.info(f"Parsed command result: {parsed}")
        
        # Log to history
        self.processing_history.append({
            "timestamp": state['timestamp'],
            "command": state['command'],
            "status": "processing"
        })
        
        # Return updates as dictionary
        return {
            "data": {**state.get('data', {}), "parsed_command": parsed}
        }
    
    def _parse_command(self, command: str) -> Dict[str, Any]:
        """Parse command for parameters and options - FIXED to recognize all commands"""
        parsed = {
            "original": command,
            "action": None,
            "options": {},
            "flags": []
        }
        
        command_lower = command.lower().strip()
        logger.info(f"Parsing command: '{command_lower}'")
        
        # Determine action - Check for exact matches first
        if command_lower in ["process_emails", "emails", "gmail"]:
            parsed["action"] = "gmail"
            logger.info("Action detected: gmail")
        elif command_lower in ["process_notes", "notes", "summarize"]:
            parsed["action"] = "notes"
            logger.info("Action detected: notes")
        elif command_lower in ["process_receipts", "receipts", "expenses"]:
            parsed["action"] = "expenses"
            logger.info("Action detected: expenses")
        elif command_lower in ["expense_summary", "summary"]:
            parsed["action"] = "expense_summary"
            logger.info("Action detected: expense_summary")
        elif command_lower in ["status"]:
            parsed["action"] = "status"
            logger.info("Action detected: status")
        elif command_lower in ["help", "start"]:
            parsed["action"] = "help"
            logger.info("Action detected: help")
        
        # Parse options
        if "--verbose" in command_lower:
            parsed["flags"].append("verbose")
        if "--force" in command_lower:
            parsed["flags"].append("force")
        if "--quiet" in command_lower:
            parsed["flags"].append("quiet")
        
        # Parse number parameters
        import re
        number_match = re.search(r'(\d+)', command)
        if number_match:
            parsed["options"]["limit"] = int(number_match.group(1))
        
        return parsed
    
    def _validate_inputs(self, state: AgentState) -> Dict[str, Any]:
        """Validate all inputs and directories"""
        errors = []
        data_update = {}
        
        parsed_command = state.get('data', {}).get('parsed_command', {})
        action = parsed_command.get('action', '')
        
        logger.info(f"Validating inputs for action: {action}")
        
        if action == 'notes' and self.notes_agent:
            notes_dir = Path(self.settings.notes_input_dir)
            if not notes_dir.exists():
                errors.append(f"Notes directory not found: {notes_dir}")
            elif not any(notes_dir.iterdir()):
                data_update['no_notes'] = True
                logger.warning("Notes directory is empty")
        
        if action == 'expenses' and self.expenses_agent:
            receipts_dir = Path(self.settings.receipts_dir)
            if not receipts_dir.exists():
                errors.append(f"Receipts directory not found: {receipts_dir}")
        
        if errors:
            error_msg = "; ".join(errors)
            logger.error(f"Validation errors: {error_msg}")
            return {"error": error_msg}
        
        logger.info("Input validation passed")
        return {"data": {**state.get('data', {}), **data_update}}
    
    def _route_command(self, state: AgentState) -> str:
        """Route command to appropriate agent"""
        if state.get('error'):
            return "end"
        
        parsed_command = state.get('data', {}).get('parsed_command', {})
        action = parsed_command.get('action', '')
        
        logger.info(f"Routing command with action: {action}")
        
        if action == "gmail":
            return "gmail"
        elif action == "notes":
            return "notes"
        elif action == "expenses":
            return "expenses"
        elif action == "expense_summary":
            return "expense_summary"  # Route to dedicated summary task
        else:
            return "end"
    
    def _handle_gmail(self, state: AgentState) -> Dict[str, Any]:
        """Handle Gmail operations"""
        logger.info("Handling Gmail operation")
        
        if not self.gmail_agent:
            return {
                "error": "Gmail agent not initialized",
                "result": {"status": "error", "message": "Gmail agent unavailable"}
            }
        
        try:
            limit = state.get('data', {}).get('parsed_command', {}).get('options', {}).get('limit', 50)
            result = self.gmail_agent.process_emails(max_results=limit)
            
            if result.get('status') == 'success':
                result['enhanced_info'] = {
                    'processed_at': datetime.now().isoformat(),
                    'using_llm': bool(self.llm_client),
                    'limit_applied': limit
                }
            
            logger.info(f"Gmail processing completed: {result}")
            
            if self.processing_history:
                self.processing_history[-1]['gmail_result'] = result
            
            return {"result": result}
            
        except Exception as e:
            logger.error(f"Gmail error: {e}", exc_info=True)
            return {"error": str(e)}
    
    def _handle_notes(self, state: AgentState) -> Dict[str, Any]:
        """Handle notes operations"""
        logger.info("Handling Notes operation")
        
        if not self.notes_agent:
            return {
                "error": "Notes agent not initialized",
                "result": {"status": "error", "message": "Notes agent unavailable"}
            }
        
        try:
            # Check if there are notes to process
            if state.get('data', {}).get('no_notes'):
                result = {
                    "status": "skipped",
                    "message": "No notes found in directory",
                    "processed": 0
                }
                return {"result": result}
            
            # Process notes
            logger.info("Calling notes_agent.process_notes()")
            result = self.notes_agent.process_notes()
            logger.info(f"Notes agent returned: {result}")
            
            # Enhance result with file info
            if result.get('status') == 'success':
                output_dir = Path(self.settings.notes_output_dir)
                if output_dir.exists():
                    json_files = list(output_dir.glob("organized_notes_*.json"))
                    if json_files:
                        latest_file = max(json_files, key=lambda x: x.stat().st_mtime)
                        file_info = self.file_manager.get_file_info(latest_file)
                        result['file_info'] = file_info
            
            if self.processing_history:
                self.processing_history[-1]['notes_result'] = result
            
            return {"result": result}
            
        except Exception as e:
            logger.error(f"Notes error: {e}", exc_info=True)
            return {"error": str(e)}
    
    def _handle_expenses(self, state: AgentState) -> Dict[str, Any]:
        """Handle expenses operations"""
        logger.info("Handling Expenses operation")
        
        if not self.expenses_agent:
            return {
                "error": "Expenses agent not initialized",
                "result": {"status": "error", "message": "Expenses agent unavailable"}
            }
        
        try:
            # Process receipts
            logger.info("Calling expenses_agent.process_receipts()")
            result = self.expenses_agent.process_receipts()
            logger.info(f"Expenses agent returned: {result}")
            
            # Enhance result with summary
            if result.get('status') == 'success' and result.get('processed_count', 0) > 0:
                summary = self.expenses_agent.get_expense_summary()
                result['summary'] = summary
            
            if self.processing_history:
                self.processing_history[-1]['expenses_result'] = result
            
            return {"result": result}
            
        except Exception as e:
            logger.error(f"Expenses error: {e}", exc_info=True)
            return {"error": str(e)}
    
    def _generate_report(self, state: AgentState) -> Dict[str, Any]:
        """Generate a comprehensive report"""
        logger.info("Generating report")
        
        if state.get('error'):
            report = {
                "status": "error",
                "error": state['error'],
                "timestamp": datetime.now().isoformat()
            }
        else:
            report = {
                "status": "success",
                "timestamp": datetime.now().isoformat(),
                "command": state['command'],
                "results": {}
            }
            
            if state.get('result'):
                if isinstance(state['result'], dict):
                    report["results"]["primary"] = state['result']
            
            report["agents_status"] = {
                "gmail": self.gmail_agent is not None,
                "notes": self.notes_agent is not None,
                "expenses": self.expenses_agent is not None,
                "llm": self.llm_client is not None
            }
        
        logger.info(f"Report generated: {report['status']}")
        
        return {
            "data": {**state.get('data', {}), "report": report}
        }
    
    def _cleanup(self, state: AgentState) -> Dict[str, Any]:
        """Cleanup temporary files and resources"""
        try:
            if self.processing_history:
                self.processing_history[-1]['status'] = 'completed'
                self.processing_history[-1]['success'] = state.get('error') is None
            
            logger.info("Cleanup completed")
        except Exception as e:
            logger.error(f"Cleanup error: {e}")
        
        return {}
    
    def execute(self, command: str) -> Dict[str, Any]:
        """Execute a command through the workflow"""
        logger.info(f"execute() called with command: '{command}'")
        
        try:
            initial_state: AgentState = {
                "command": command,
                "data": {},
                "result": None,
                "error": None,
                "timestamp": datetime.now().isoformat()
            }
            
            logger.info("Invoking workflow...")
            final_state = self.workflow.invoke(initial_state)
            logger.info(f"Workflow completed")
            
            result = {
                "success": final_state.get('error') is None,
                "result": final_state.get('result'),
                "report": final_state.get('data', {}).get('report', {}),
                "error": final_state.get('error'),
                "timestamp": final_state.get('timestamp')
            }
            
            logger.info(f"Returning result: success={result['success']}")
            return result
            
        except Exception as e:
            logger.error(f"Workflow execution error: {e}", exc_info=True)
            return {
                "success": False,
                "result": None,
                "report": None,
                "error": str(e),
                "timestamp": datetime.now().isoformat()
            }
    
    def get_history(self, limit: int = 10) -> list:
        """Get processing history"""
        return self.processing_history[-limit:]
    
    def get_status(self) -> Dict[str, Any]:
        """Get detailed agent status"""
        return {
            "initialized": True,
            "agents": {
                "gmail": self.gmail_agent is not None,
                "notes": self.notes_agent is not None,
                "expenses": self.expenses_agent is not None
            },
            "utilities": {
                "file_manager": True,
                "email_processor": True,
                "llm_client": self.llm_client is not None
            },
            "history_count": len(self.processing_history),
            "last_command": self.processing_history[-1]['command'] if self.processing_history else None,
            "last_status": self.processing_history[-1]['status'] if self.processing_history else None
        }
    
    def list_commands(self):
        """Display available commands in CLI mode"""
        print("\n" + "="*50)
        print("AVAILABLE COMMANDS")
        print("="*50)
        print("\n📧 Email Commands:")
        print("  process_emails              - Check Gmail and mark non-important emails as READ")
        print("\n📝 Notes Commands:")
        print("  process_notes               - Summarize and organize notes from notes_review folder")
        print("\n💰 Expense Commands:")
        print("  process_receipts            - Process receipts and update expenses CSV")
        print("  expense_summary             - Get expense summary (last month)")
        print("\n📊 System Commands:")
        print("  status                      - Check agent status")
        print("  help                        - Show this help message")
        print("  quit / exit                 - Exit the application")
        print("\n" + "="*50)
    # Add this method to the MasterAgent class
    def _handle_expense_summary(self, state: AgentState) -> Dict[str, Any]:
        """Handle expense summary request - separate from receipt processing"""
        logger.info("Handling Expense Summary request")
        
        if not self.expenses_agent:
            return {
                "error": "Expenses agent not initialized",
                "result": {"status": "error", "message": "Expenses agent unavailable"}
            }
        
        try:
            # Get expense summary (does NOT process receipts)
            summary = self.expenses_agent.get_expense_summary()
            logger.info(f"Expense summary retrieved: {summary}")
            
            # Update history
            if self.processing_history:
                self.processing_history[-1]['expense_summary'] = summary
            
            return {"result": summary}
            
        except Exception as e:
            logger.error(f"Expense summary error: {e}", exc_info=True)
            return {"error": str(e)}

    def _parse_command(self, command: str) -> Dict[str, Any]:
        """Parse command for parameters and options"""
        parsed = {
            "original": command,
            "action": None,
            "options": {},
            "flags": []
        }
        
        command_lower = command.lower().strip()
        logger.info(f"Parsing command: '{command_lower}'")
        
        # Determine action - Check for exact matches first
        if command_lower in ["process_emails", "emails", "gmail"]:
            parsed["action"] = "gmail"
            logger.info("Action detected: gmail")
        elif command_lower in ["process_notes", "notes", "summarize"]:
            parsed["action"] = "notes"
            logger.info("Action detected: notes")
        elif command_lower in ["process_receipts", "receipts", "expenses"]:
            parsed["action"] = "expenses"
            logger.info("Action detected: expenses")
        elif command_lower in ["expense_summary", "summary", "expenses_summary"]:
            parsed["action"] = "expense_summary"  # Important: separate from expenses
            logger.info("Action detected: expense_summary")
        elif command_lower in ["status"]:
            parsed["action"] = "status"
            logger.info("Action detected: status")
        elif command_lower in ["help", "start"]:
            parsed["action"] = "help"
            logger.info("Action detected: help")
        
        # Parse options
        if "--verbose" in command_lower:
            parsed["flags"].append("verbose")
        if "--force" in command_lower:
            parsed["flags"].append("force")
        if "--quiet" in command_lower:
            parsed["flags"].append("quiet")
        
        # Parse number parameters
        import re
        number_match = re.search(r'(\d+)', command)
        if number_match:
            parsed["options"]["limit"] = int(number_match.group(1))
        
        return parsed


__all__ = ['MasterAgent', 'AgentState']