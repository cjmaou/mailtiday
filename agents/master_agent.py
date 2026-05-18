# ai_agent/agents/master_agent.py

import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, TypedDict

from langgraph.graph import END, StateGraph

from agents.gmail_agent import GmailAgent
from agents.gmail_subgraph import build_gmail_subgraph
from agents.notes_agent import NotesAgent
from agents.expenses_agent import ExpensesAgent

from utils.llm_utils import LLMClient
from utils.file_utils import FileManager
from utils.email_utils import EmailProcessor
from utils.scheduler import (
    AgentScheduler,
    create_process_notes_task,
    create_process_receipts_task,
    create_process_emails_task,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Master state — unchanged from original
# ---------------------------------------------------------------------------

class AgentState(TypedDict):
    command:   str
    data:      Dict[str, Any]
    result:    Optional[Dict[str, Any]]
    error:     Optional[str]
    timestamp: str


# ---------------------------------------------------------------------------
# MasterAgent
# ---------------------------------------------------------------------------

class MasterAgent:
    def __init__(self, settings):
        self.settings = settings
        self.llm_client = LLMClient(settings)

        self.file_manager    = FileManager()
        self.email_processor = EmailProcessor(settings)

        # Sub-agents
        self.gmail_agent    = None
        self.notes_agent    = None
        self.expenses_agent = None

        # Gmail processing subgraph (built after both agents are ready)
        self.gmail_subgraph = None

        self._initialize_gmail_agent()
        self._initialize_notes_agent()
        self._initialize_expenses_agent()
        self._initialize_gmail_subgraph()   # depends on gmail + expenses

        self.workflow = self._build_workflow()
        self.processing_history: list = []

        logger.info("Master Agent initialised")
        logger.info(f"  gmail_agent    : {self.gmail_agent    is not None}")
        logger.info(f"  notes_agent    : {self.notes_agent    is not None}")
        logger.info(f"  expenses_agent : {self.expenses_agent is not None}")
        logger.info(f"  gmail_subgraph : {self.gmail_subgraph is not None}")

        self.scheduler = AgentScheduler(self)
        self._setup_scheduled_tasks()
        


    # ------------------------------------------------------------------
    # Initialisation
    # ------------------------------------------------------------------

    def _initialize_gmail_agent(self):
        try:
            self.gmail_agent = GmailAgent(self.settings, self.llm_client)
            logger.info("✅ GmailAgent initialised")
        except Exception as e:
            logger.error(f"GmailAgent init failed: {e}")
            self.gmail_agent = None

    def _initialize_notes_agent(self):
        try:
            self.notes_agent = NotesAgent(self.settings, self.llm_client)
            logger.info("✅ NotesAgent initialised")
        except Exception as e:
            logger.error(f"NotesAgent init failed: {e}")
            self.notes_agent = None

    def _initialize_expenses_agent(self):
        try:
            self.expenses_agent = ExpensesAgent(self.settings, self.llm_client)
            logger.info("✅ ExpensesAgent initialised")
            logger.info(f"   receipts_dir : {self.expenses_agent.receipts_dir}")
            logger.info(f"   expenses_dir : {self.expenses_agent.expenses_dir}")
        except Exception as e:
            logger.error(f"ExpensesAgent init failed: {e}", exc_info=True)
            self.expenses_agent = None

    def _initialize_gmail_subgraph(self):
        """
        Build the gmail processing subgraph.
        Requires both gmail_agent and expenses_agent to be available.
        If either is missing the old GmailAgent.process_emails() fallback is used.
        """
        if self.gmail_agent is None:
            logger.warning("gmail_subgraph skipped — GmailAgent unavailable")
            return
        if self.expenses_agent is None:
            logger.warning("gmail_subgraph skipped — ExpensesAgent unavailable (no dedup)")

        try:
            self.gmail_subgraph = build_gmail_subgraph(
                gmail_agent    = self.gmail_agent,
                expenses_agent = self.expenses_agent,   # may be None; subgraph handles it
                llm_client     = self.llm_client,
                settings       = self.settings,
            )
            logger.info("✅ Gmail subgraph compiled")
        except Exception as e:
            logger.error(f"gmail_subgraph build failed: {e}", exc_info=True)
            self.gmail_subgraph = None


    # ------------------------------------------------------------------
    # Workflow
    # ------------------------------------------------------------------

    def _build_workflow(self):
        workflow = StateGraph(AgentState)

        workflow.add_node("process_command", self._process_command)
        workflow.add_node("validate_inputs", self._validate_inputs)
        workflow.add_node("gmail_task",      self._handle_gmail)
        workflow.add_node("notes_task",      self._handle_notes)
        workflow.add_node("expenses_task",   self._handle_expenses)
        workflow.add_node("generate_report", self._generate_report)
        workflow.add_node("cleanup",         self._cleanup)

        workflow.set_entry_point("process_command")
        workflow.add_edge("process_command", "validate_inputs")

        workflow.add_conditional_edges(
            "validate_inputs",
            self._route_command,
            {
                "gmail":    "gmail_task",
                "notes":    "notes_task",
                "expenses": "expenses_task",
                "end":      "generate_report",
            },
        )

        workflow.add_edge("gmail_task",    "generate_report")
        workflow.add_edge("notes_task",    "generate_report")
        workflow.add_edge("expenses_task", "generate_report")
        workflow.add_edge("generate_report", "cleanup")
        workflow.add_edge("cleanup", END)

        return workflow.compile()

    # ------------------------------------------------------------------
    # Nodes
    # ------------------------------------------------------------------

    def _process_command(self, state: AgentState) -> Dict:
        logger.info(f"Processing command: {state['command']}")
        parsed = self._parse_command(state["command"])
        self.processing_history.append({
            "timestamp": state["timestamp"],
            "command":   state["command"],
            "status":    "processing",
        })
        return {"data": {**state.get("data", {}), "parsed_command": parsed}}

    def _parse_command(self, command: str) -> Dict:
        cmd = command.lower().strip()
        parsed = {"original": command, "action": None, "options": {}}

        if cmd in ("process_receipts", "receipts", "expenses"):
            parsed["action"] = "expenses"
        elif cmd in ("process_notes", "notes"):
            parsed["action"] = "notes"
        elif cmd in ("process_emails", "emails", "gmail"):
            parsed["action"] = "gmail"
        elif cmd in ("expense_summary", "summary"):
            parsed["action"] = "expense_summary"

        return parsed

    def _validate_inputs(self, state: AgentState) -> Dict:
        action = state.get("data", {}).get("parsed_command", {}).get("action", "")
        logger.info(f"Validating inputs for action: {action}")
        return {}

    def _route_command(self, state: AgentState) -> str:
        action = state.get("data", {}).get("parsed_command", {}).get("action", "")
        routes = {"gmail": "gmail", "notes": "notes", "expenses": "expenses"}
        return routes.get(action, "end")

    def _handle_gmail(self, state: AgentState) -> Dict:
        """
        Prefer the new gmail_subgraph.  Fall back to the legacy
        gmail_agent.process_emails() if the subgraph is not available.
        """
        logger.info("Handling Gmail operation")

        if self.gmail_subgraph:
            try:
                max_results = (
                    state.get("data", {})
                         .get("parsed_command", {})
                         .get("options", {})
                         .get("max_results", 50)
                )
                result = self.gmail_subgraph.invoke({"max_results": max_results})
                # The subgraph stores its summary under the 'result' key via collect_results
                return {"result": result.get("result", result)}
            except Exception as e:
                logger.error(f"gmail_subgraph error: {e}", exc_info=True)
                return {"error": str(e)}

        # Legacy fallback
        if self.gmail_agent:
            try:
                return {"result": self.gmail_agent.process_emails()}
            except Exception as e:
                logger.error(f"gmail_agent.process_emails error: {e}")
                return {"error": str(e)}

        return {"error": "No Gmail agent available", "result": None}

    def _handle_notes(self, state: AgentState) -> Dict:
        logger.info("Handling Notes operation")
        if not self.notes_agent:
            return {"error": "Notes agent not available", "result": None}
        try:
            return {"result": self.notes_agent.process_notes()}
        except Exception as e:
            logger.error(f"Notes error: {e}")
            return {"error": str(e)}

    def _handle_expenses(self, state: AgentState) -> Dict:
        logger.info("Handling Expenses operation")
        if not self.expenses_agent:
            return {
                "error": "Expenses agent not initialised",
                "result": {"status": "error", "message": "ExpensesAgent unavailable"},
            }
        try:
            result = self.expenses_agent.process_receipts()
            if self.processing_history:
                self.processing_history[-1]["expenses_result"] = result
            return {"result": result}
        except Exception as e:
            logger.error(f"Expenses error: {e}", exc_info=True)
            return {"error": str(e)}

    def _generate_report(self, state: AgentState) -> Dict:
        if state.get("error"):
            report = {"status": "error", "error": state["error"]}
        else:
            report = {"status": "success", "result": state.get("result")}
        return {"data": {**state.get("data", {}), "report": report}}

    def _cleanup(self, state: AgentState) -> Dict:
        if self.processing_history:
            self.processing_history[-1]["status"]  = "completed"
            self.processing_history[-1]["success"] = state.get("error") is None
        logger.info("Cleanup complete")
        return {}

    # ------------------------------------------------------------------
    # Public execute
    # ------------------------------------------------------------------

    def execute(self, command: str) -> Dict[str, Any]:
        logger.info(f"execute() called: '{command}'")
        try:
            initial_state: AgentState = {
                "command":   command,
                "data":      {},
                "result":    None,
                "error":     None,
                "timestamp": datetime.now().isoformat(),
            }
            final_state = self.workflow.invoke(initial_state)
            return {
                "success":   final_state.get("error") is None,
                "result":    final_state.get("result"),
                "error":     final_state.get("error"),
                "timestamp": final_state.get("timestamp"),
            }
        except Exception as e:
            logger.error(f"Workflow error: {e}", exc_info=True)
            return {"success": False, "result": None, "error": str(e)}

    # ------------------------------------------------------------------
    # Status / scheduler (unchanged from original)
    # ------------------------------------------------------------------

    def get_status(self) -> Dict[str, Any]:
        return {
            "initialized": True,
            "agents": {
                "gmail":          self.gmail_agent    is not None,
                "gmail_subgraph": self.gmail_subgraph is not None,
                "notes":          self.notes_agent    is not None,
                "expenses":       self.expenses_agent is not None,
            },
            "history_count": len(self.processing_history),
        }


    def _setup_scheduled_tasks(self):
            """Setup all scheduled tasks for the agent"""
            tasks_added = 0
            
            # Task 1: Gmail processing (using subgraph if available)
            if self.gmail_agent is not None:
                if self.gmail_subgraph is not None:
                    # Use the new subgraph
                    from utils.scheduler import create_process_emails_with_subgraph_task
                    gmail_task = create_process_emails_with_subgraph_task(
                        gmail_agent=self.gmail_agent,
                        expenses_agent=self.expenses_agent,
                        llm_client=self.llm_client,
                        settings=self.settings
                    )
                    logger.info("✅ Using Gmail subgraph for email processing")
                else:
                    # Fallback to legacy method
                    from utils.scheduler import create_process_emails_task
                    gmail_task = create_process_emails_task(self.gmail_agent)
                    logger.info("⚠️ Using legacy GmailAgent.process_emails() fallback")
                
                interval_minutes = getattr(self.settings, 'gmail_check_interval', 15)
                self.scheduler.add_task(
                    name='gmail_processor',
                    interval_minutes=interval_minutes,
                    func=gmail_task,
                    enabled=True
                )
                logger.info(f"✅ Scheduled Gmail processing every {interval_minutes} minutes")
                tasks_added += 1
            else:
                logger.warning("⚠️ Gmail agent not available - skipping email processing task")
            
            # Task 2: Notes processing
            if self.notes_agent is not None:
                from utils.scheduler import create_process_notes_task
                
                notes_interval = getattr(self.settings, 'notes_check_interval', 30)
                self.scheduler.add_task(
                    name='notes_processor',
                    interval_minutes=notes_interval,
                    func=create_process_notes_task(self.notes_agent),
                    enabled=True
                )
                logger.info(f"✅ Scheduled Notes processing every {notes_interval} minutes")
                tasks_added += 1
            else:
                logger.debug("Notes agent not available - skipping notes processing task")
            
            # Task 3: Receipts processing
            if self.expenses_agent is not None:
                from utils.scheduler import create_process_receipts_task
                
                receipts_interval = getattr(self.settings, 'receipts_check_interval', 30)
                self.scheduler.add_task(
                    name='receipts_processor',
                    interval_minutes=receipts_interval,
                    func=create_process_receipts_task(self.expenses_agent),
                    enabled=True
                )
                logger.info(f"✅ Scheduled Receipts processing every {receipts_interval} minutes")
                tasks_added += 1
            else:
                logger.debug("Expenses agent not available - skipping receipts processing task")
            
            # Start the scheduler if any tasks were added
            if tasks_added > 0:
                self.scheduler.start()
                logger.info(f"✅ Background scheduler started with {tasks_added} task(s)")
            else:
                logger.warning("⚠️ No scheduled tasks configured")
                self.scheduler = None
       

    def start_scheduler(self):
        if self.scheduler.tasks:
            self.scheduler.start()
            logger.info("Scheduler started")
        else:
            logger.info("No scheduled tasks configured")

    def stop_scheduler(self):
        self.scheduler.stop()

    def get_scheduler_status(self) -> Dict[str, Any]:
        return self.scheduler.get_status()

    def list_commands(self):
        print("\n" + "=" * 60)
        print("AVAILABLE COMMANDS")
        print("=" * 60)
        print("\n EMAIL COMMANDS:")
        print("  process_emails    - Check Gmail: mark non-important as read,")
        print("                      download receipts, generate bank receipts,")
        print("                      deduplicate against vendor receipts")
        print("\n NOTES COMMANDS:")
        print("  process_notes     - Summarize notes from input/notes/")
        print("\n EXPENSE COMMANDS:")
        print("  process_receipts  - Process receipts from input/receipts/")
        print("  expense_summary   - Summary across all monthly CSVs")
        print("\n SCHEDULER COMMANDS:")
        print("  scheduler_status  - Show scheduled task status")
        print("\n SYSTEM COMMANDS:")
        print("  status            - Check agent status")
        print("  help              - Show this message")
        print("  quit / exit       - Exit")
        print("=" * 60)



__all__ = ["MasterAgent", "AgentState"]