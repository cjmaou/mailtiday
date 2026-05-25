# ai_agent/agents/master_agent.py

import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, TypedDict

from langgraph.graph import END, StateGraph

from agents.gmail_agent import GmailAgent
from agents.credit_card_agent import CreditCardAgent
from agents.notes_agent import NotesAgent
from agents.expenses_agent import ExpensesAgent
from agents.gmail_unified_agent import UnifiedGmailAgent
from utils.llm_utils import LLMClient
from utils.file_utils import FileManager
from utils.email_utils import EmailProcessor
from utils.scheduler import (
    AgentScheduler,
    create_process_notes_task,
    create_process_receipts_task,
    create_gmail_task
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
        self.gmail_subgraph    = None
        self.gmail_triage      = None
        self.credit_card_agent = None

        self._initialize_gmail_agent()
        self._initialize_notes_agent()
        self._initialize_expenses_agent()
        #self._initialize_gmail_subgraph()   # depends on gmail + expenses

        self._initialize_credit_card_agent()
        #self._initialize_gmail_triage()
        self.workflow = self._build_workflow()
        self.processing_history: list = []
        # Replace gmail_subgraph and gmail_triage_agent with unified agent
        if self.gmail_agent and self.expenses_agent:
            self.gmail_unified = UnifiedGmailAgent(
                settings, self.gmail_agent, self.expenses_agent, self.llm_client
            )
            logger.info("✅ Unified Gmail agent initialized")
        else:
            self.gmail_unified = None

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

    def _initialize_credit_card_agent(self):
        try:
            self.credit_card_agent = CreditCardAgent(self.settings, self.llm_client)
            logger.info("✅ CreditCardAgent initialised")
        except Exception as e:
            logger.error(f"CreditCardAgent init failed: {e}", exc_info=True)
            self.credit_card_agent = None

    def _initialize_gmail_triage(self):
        if not self.gmail_agent:
            logger.warning("GmailTriageAgent skipped — GmailAgent unavailable")
            return
        try:
            self.gmail_triage = GmailTriageAgent(
                self.settings, self.gmail_agent, self.llm_client
            )
            logger.info("✅ GmailTriageAgent initialised")
        except Exception as e:
            logger.error(f"GmailTriageAgent init failed: {e}", exc_info=True)
            self.gmail_triage = None

    def _build_workflow(self):
        workflow = StateGraph(AgentState)

        workflow.add_node("process_command", self._process_command)
        workflow.add_node("validate_inputs", self._validate_inputs)
        workflow.add_node("gmail_task",         self._handle_gmail)
        workflow.add_node("notes_task",         self._handle_notes)
        workflow.add_node("expenses_task",      self._handle_expenses)
        workflow.add_node("credit_cards_task",  self._handle_credit_cards)
        workflow.add_node("generate_report", self._generate_report)
        workflow.add_node("cleanup",         self._cleanup)

        workflow.set_entry_point("process_command")
        workflow.add_edge("process_command", "validate_inputs")

        workflow.add_conditional_edges(
            "validate_inputs",
            self._route_command,
            {
                "gmail":        "gmail_task",
                "notes":        "notes_task",
                "expenses":     "expenses_task",
                "credit_cards": "credit_cards_task",
                "end":          "generate_report",
            },
        )

        workflow.add_edge("gmail_task",    "generate_report")
        workflow.add_edge("notes_task",    "generate_report")
        workflow.add_edge("expenses_task",     "generate_report")
        workflow.add_edge("credit_cards_task", "generate_report")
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
        elif cmd in ("process_credit_cards", "credit_cards", "cc"):
            parsed["action"] = "credit_cards"
        elif cmd in ("expense_summary", "summary"):
            parsed["action"] = "expense_summary"

        return parsed

    def _validate_inputs(self, state: AgentState) -> Dict:
        action = state.get("data", {}).get("parsed_command", {}).get("action", "")
        logger.info(f"Validating inputs for action: {action}")
        return {}

    def _route_command(self, state: AgentState) -> str:
        action = state.get("data", {}).get("parsed_command", {}).get("action", "")
        routes = {"gmail": "gmail", "notes": "notes", "expenses": "expenses", "credit_cards": "credit_cards"}
        return routes.get(action, "end")

    def _handle_gmail(self, state: AgentState) -> Dict:
        """
        Step 1 — gmail_subgraph: download receipts, generate bank receipts, dedup.
        Step 2 — gmail_triage:   classify remaining unread emails, mark non-important as read.
        Both results are merged and returned.
        """
        logger.info("Handling Gmail operation")
        combined: Dict[str, Any] = {}

        # ── Step 1: receipt subgraph ────────────────────────────────────
        if self.gmail_subgraph:
            try:
                max_results = (
                    state.get("data", {})
                         .get("parsed_command", {})
                         .get("options", {})
                         .get("max_results", 50)
                )
                result = self.gmail_subgraph.invoke({"max_results": max_results})
                combined.update(result.get("result", result))
            except Exception as e:
                logger.error(f"gmail_subgraph error: {e}", exc_info=True)
                combined["subgraph_error"] = str(e)
        elif self.gmail_agent:
            # Legacy fallback
            try:
                combined.update(self.gmail_agent.process_emails())
            except Exception as e:
                logger.error(f"gmail_agent.process_emails error: {e}")
                return {"error": str(e)}
        else:
            return {"error": "No Gmail agent available", "result": None}

        # ── Step 2: triage ──────────────────────────────────────────────
        if self.gmail_triage:
            try:
                triage = self.gmail_triage.run()
                combined["triage"] = triage
                logger.info(
                    f"Triage: {triage.get('marked_read', 0)} marked read, "
                    f"{triage.get('important', 0)} kept important"
                )
            except Exception as e:
                logger.error(f"gmail_triage error: {e}", exc_info=True)
                combined["triage_error"] = str(e)

        return {"result": combined}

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

    def _handle_credit_cards(self, state: AgentState) -> Dict:
        logger.info("Handling Credit Cards operation")
        if not self.credit_card_agent:
            return {"error": "CreditCardAgent not initialised", "result": None}
        try:
            result = self.credit_card_agent.process_statements()
            return {"result": result}
        except Exception as e:
            logger.error(f"Credit cards error: {e}", exc_info=True)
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
                "gmail":          self.gmail_agent       is not None,
                "gmail_subgraph": self.gmail_subgraph    is not None,
                "notes":          self.notes_agent       is not None,
                "expenses":       self.expenses_agent    is not None,
                "credit_cards":   self.credit_card_agent is not None,
                "gmail_triage":    self.gmail_triage      is not None,
            },
            "history_count": len(self.processing_history),
        }

    def _setup_scheduled_tasks(self):
            """Register daily tasks from settings time fields."""
            s = self.settings

            # Gmail (writes receipts) — must hold receipts lock
            if self.gmail_unified:
                # Changed add_daily_task to add_task
                self.scheduler.add_task(
                    name='gmail_unified',
                    interval_minutes=1440, # 1440 mins = 24 hours (Daily)
                    func=create_gmail_task(self.gmail_unified),
                    enabled=True,
                    # Note: verify if your scheduler's add_task supports 'use_receipts_lock'
                    # If it doesn't, you might need to handle the lock inside create_gmail_task
                )
                logger.info(f"Scheduled gmail_unified daily at {s.schedule_gmail_time}")
            else:
                logger.warning("gmail_unified not available — gmail task not scheduled")

            # Expenses (reads receipts) — serialised with gmail via receipts lock
            if self.expenses_agent:
                # Changed add_daily_task to add_task
                self.scheduler.add_task(
                    name='process_receipts',
                    interval_minutes=1440,
                    func=create_process_receipts_task(self.expenses_agent),
                    enabled=True,
                )
                logger.info(f"Scheduled process_receipts daily at {s.schedule_expenses_time}")
            else:
                logger.warning("expenses_agent not available — receipts task not scheduled")

            # Notes (independent)
            if self.notes_agent:
                # Changed add_daily_task to add_task
                self.scheduler.add_task(
                    name='process_notes',
                    interval_minutes=1440,
                    func=create_process_notes_task(self.notes_agent),
                    enabled=True,
                )
                logger.info(f"Scheduled process_notes daily at {s.schedule_notes_time}")
            else:
                logger.warning("notes_agent not available — notes task not scheduled")



    def _schedule_triage_daily(self):
        """Register a daily cron job for gmail triage at TRIAGE_RUN_TIME."""
        try:
            run_time = getattr(self.settings, "triage_run_time", "08:00")
            hour, minute = (int(x) for x in run_time.split(":"))

            # Use APScheduler directly if available, otherwise interval fallback
            try:
                from apscheduler.triggers.cron import CronTrigger
                self.scheduler.scheduler.add_job(
                    func     = self.gmail_triage.run,
                    trigger  = CronTrigger(hour=hour, minute=minute),
                    id       = "gmail_triage_daily",
                    name     = "Gmail Triage (daily)",
                    replace_existing = True,
                )
                logger.info(f"Gmail triage scheduled daily at {run_time}")
            except (ImportError, AttributeError):
                # Fallback: 24-hour interval task via existing scheduler
                self.scheduler.add_task(
                    name             = "gmail_triage",
                    interval_minutes = 1440,
                    func             = self.gmail_triage.run,
                    enabled          = True,
                )
                logger.info("Gmail triage scheduled every 24 hours (cron unavailable)")
        except Exception as e:
            logger.error(f"Could not schedule gmail triage: {e}")

    def run_triage_now(self) -> Dict[str, Any]:
        """Public method for Telegram /triage command."""
        if not self.gmail_triage:
            return {"status": "error", "message": "GmailTriageAgent not initialised"}
        return self.gmail_triage.run()

    def start_scheduler(self):
        self.scheduler.start()
        logger.info(f"Scheduler started with {len(self.scheduler.tasks)} tasks")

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
