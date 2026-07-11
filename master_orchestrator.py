# master_orchestrator.py

import logging
from datetime import datetime
from typing import Any, Dict, Optional, TypedDict
from pathlib import Path

from langgraph.graph import END, StateGraph

from gmail.account_manager import GmailAccountManager
from gmail.expense_summary import build_summary, format_for_telegram

# Try to import optional agents
try:
    from credit_cards import CreditCardAgent
except ImportError:
    CreditCardAgent = None

try:
    from notes import NotesAgent
except ImportError:
    NotesAgent = None

from utils.llm_utils import LLMClient
from utils.scheduler import (
    AgentScheduler,
    create_process_notes_task,
    create_process_receipts_task,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Master state
# ---------------------------------------------------------------------------

class AgentState(TypedDict):
    command:   str
    data:      Dict[str, Any]
    result:    Optional[Dict[str, Any]]
    error:     Optional[str]
    timestamp: str


# ---------------------------------------------------------------------------
# MasterOrchestrator
# ---------------------------------------------------------------------------

class MasterOrchestrator:
    def __init__(self, settings):
        self.settings = settings
        self.llm_client = LLMClient(settings)

        # ── Other agents ──
        self.notes_agent:       Optional[Any] = None
        self.credit_card_agent: Optional[Any] = None

        self._initialize_notes_agent()
        self._initialize_credit_card_agent()

        # ── Multi-account Gmail manager ──
        self.gmail_manager: Optional[GmailAccountManager] = None
        self._initialize_gmail_manager()

        self.workflow = self._build_workflow()
        self.processing_history: list = []

        # Get account count safely
        account_count = 0
        if self.gmail_manager and hasattr(self.gmail_manager, 'list_accounts'):
            try:
                account_count = len(self.gmail_manager.list_accounts())
            except:
                pass
        
        logger.info("Master Agent initialised")
        logger.info(f"  gmail_manager  : {self.gmail_manager is not None} ({account_count} accounts)")
        logger.info(f"  notes_agent    : {self.notes_agent is not None}")
        logger.info(f"  credit_card_agent: {self.credit_card_agent is not None}")

        self.scheduler = AgentScheduler(self)
        self._setup_scheduled_tasks()

    # ------------------------------------------------------------------
    # Initialisation
    # ------------------------------------------------------------------

    def _initialize_gmail_manager(self):
        """Create the GmailAccountManager that owns all per-account GmailAPIs."""
        try:
            self.gmail_manager = GmailAccountManager(
                self.settings,
                self.llm_client,
            )
            if self.gmail_manager:
                account_count = 0
                if hasattr(self.gmail_manager, 'list_accounts'):
                    try:
                        account_count = len(self.gmail_manager.list_accounts())
                    except:
                        pass
                logger.info(f"✅ GmailAccountManager initialised ({account_count} active account(s))")
            else:
                logger.warning("GmailAccountManager returned None")
        except Exception as e:
            logger.error(f"GmailAccountManager init failed: {e}", exc_info=True)
            self.gmail_manager = None

    def _initialize_notes_agent(self):
        if NotesAgent is None:
            logger.info("NotesAgent not available (module not found)")
            return
        try:
            self.notes_agent = NotesAgent(self.settings, self.llm_client)
            logger.info("✅ NotesAgent initialised")
        except Exception as e:
            logger.error(f"NotesAgent init failed: {e}")
            self.notes_agent = None

    def _initialize_credit_card_agent(self):
        if CreditCardAgent is None:
            logger.info("CreditCardAgent not available (module not found)")
            return
        try:
            self.credit_card_agent = CreditCardAgent(self.settings, self.llm_client)
            logger.info("✅ CreditCardAgent initialised")
        except Exception as e:
            logger.error(f"CreditCardAgent init failed: {e}", exc_info=True)
            self.credit_card_agent = None

    # ------------------------------------------------------------------
    # Workflow
    # ------------------------------------------------------------------

    def _build_workflow(self):
        workflow = StateGraph(AgentState)

        workflow.add_node("process_command",   self._process_command)
        workflow.add_node("validate_inputs",   self._validate_inputs)
        workflow.add_node("gmail_task",        self._handle_gmail)
        workflow.add_node("notes_task",        self._handle_notes)
        workflow.add_node("expenses_task",     self._handle_expenses)
        workflow.add_node("credit_cards_task", self._handle_credit_cards)
        workflow.add_node("generate_report",   self._generate_report)
        workflow.add_node("cleanup",           self._cleanup)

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

        workflow.add_edge("gmail_task",        "generate_report")
        workflow.add_edge("notes_task",        "generate_report")
        workflow.add_edge("expenses_task",     "generate_report")
        workflow.add_edge("credit_cards_task", "generate_report")
        workflow.add_edge("generate_report",   "cleanup")
        workflow.add_edge("cleanup",           END)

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
        elif cmd in ("expense_summary", "summary"):
            parsed["action"] = "expense_summary"
        elif cmd in ("process_notes", "notes"):
            parsed["action"] = "notes"
        elif cmd in ("process_emails", "emails", "gmail"):
            parsed["action"] = "gmail"
        elif cmd in ("process_credit_cards", "credit_cards", "cc"):
            parsed["action"] = "credit_cards"

        return parsed

    def _validate_inputs(self, state: AgentState) -> Dict:
        action = state.get("data", {}).get("parsed_command", {}).get("action", "")
        logger.info(f"Validating inputs for action: {action}")
        return {}

    def _route_command(self, state: AgentState) -> str:
        action = state.get("data", {}).get("parsed_command", {}).get("action", "")
        routes = {
            "gmail":        "gmail",
            "notes":        "notes",
            "expenses":     "expenses",
            "credit_cards": "credit_cards",
            "expense_summary": "expenses",
        }
        return routes.get(action, "end")

    def _handle_gmail(self, state: AgentState) -> Dict:
        """Run process_all() across every configured Gmail account."""
        logger.info("Handling Gmail operation (multi-account)")

        if not self.gmail_manager:
            return {"error": "GmailAccountManager not available", "result": None}

        max_results = (
            state.get("data", {})
                 .get("parsed_command", {})
                 .get("options", {})
                 .get("max_results", 50)
        )

        try:
            results = self.gmail_manager.process_all(max_results=max_results)
            total_processed = sum(r.get("processed", 0) for r in results.values())
            total_marked = sum(r.get("marked_read", 0) for r in results.values())
            return {
                "result": {
                    "status": "success",
                    "accounts": results,
                    "processed": total_processed,
                    "marked_read": total_marked,
                    "scanned": total_processed,
                    "message": (
                        f"Processed {total_processed} emails across "
                        f"{len(results)} account(s), "
                        f"marked {total_marked} as read"
                    ),
                }
            }
        except Exception as e:
            logger.error(f"GmailAccountManager.process_all error: {e}", exc_info=True)
            return {"error": str(e), "result": None}

    def _handle_notes(self, state: AgentState) -> Dict:
        logger.info("Handling Notes operation")
        if not self.notes_agent:
            return {"error": "Notes agent not available", "result": None}
        try:
            result = self.notes_agent.process_notes()
            return {"result": result}
        except Exception as e:
            logger.error(f"Notes error: {e}")
            return {"error": str(e)}

    def _handle_expenses(self, state: AgentState) -> Dict:
        """Handle expense operations using expense_summary module."""
        logger.info("Handling Expenses operation")
        
        try:
            # Get receipts directory from settings
            receipts_dir = getattr(self.settings, 'receipts_dir', None)
            if not receipts_dir:
                receipts_dir = Path.home() / ".gmail_agent" / "data" / "receipts"
            
            receipts_dir = Path(receipts_dir)
            
            # Check if we're generating a summary
            action = state.get("data", {}).get("parsed_command", {}).get("action", "")
            
            if action == "expense_summary":
                # Generate and return summary
                summary = build_summary(receipts_dir, months_back=6)
                formatted = format_for_telegram(summary, months=3)
                
                return {
                    "result": {
                        "status": "success",
                        "summary": summary,
                        "formatted": formatted,
                        "message": f"Expense summary generated from {summary['receipt_count']} receipts"
                    }
                }
            else:
                # Process receipts - scan and categorize
                receipt_files = list(receipts_dir.glob("*.json"))
                total_amount = 0.0
                receipt_count = len(receipt_files)
                
                for rf in receipt_files:
                    try:
                        import json
                        with open(rf) as f:
                            data = json.load(f)
                            amount = float(data.get('amount', 0) or 0)
                            total_amount += amount
                    except:
                        pass
                
                return {
                    "result": {
                        "status": "success",
                        "receipt_count": receipt_count,
                        "total_amount": total_amount,
                        "message": f"Found {receipt_count} receipts totaling ${total_amount:.2f}"
                    }
                }
        except Exception as e:
            logger.error(f"Expenses error: {e}", exc_info=True)
            return {"error": str(e), "result": None}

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
            self.processing_history[-1]["status"] = "completed"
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
                "command": command,
                "data": {},
                "result": None,
                "error": None,
                "timestamp": datetime.now().isoformat(),
            }
            final_state = self.workflow.invoke(initial_state)
            return {
                "success": final_state.get("error") is None,
                "result": final_state.get("result"),
                "error": final_state.get("error"),
                "timestamp": final_state.get("timestamp"),
            }
        except Exception as e:
            logger.error(f"Workflow error: {e}", exc_info=True)
            return {"success": False, "result": None, "error": str(e)}

    # ------------------------------------------------------------------
    # Status / scheduler
    # ------------------------------------------------------------------

    def get_status(self) -> Dict[str, Any]:
        gmail_accounts = []
        if self.gmail_manager and hasattr(self.gmail_manager, 'list_accounts'):
            try:
                gmail_accounts = self.gmail_manager.list_accounts()
            except:
                pass
        
        return {
            "initialized": True,
            "agents": {
                "gmail": self.gmail_manager is not None,
                "notes": self.notes_agent is not None,
                "expenses": True,  # Using expense_summary module
                "credit_cards": self.credit_card_agent is not None,
            },
            "gmail_accounts": gmail_accounts,
            "history_count": len(self.processing_history),
        }

    def _setup_scheduled_tasks(self):
        """Register daily tasks."""
        s = self.settings

        # Gmail — all accounts via GmailAccountManager
        if self.gmail_manager:
            self.scheduler.add_task(
                name="gmail_all_accounts",
                interval_minutes=1440,
                func=lambda: self.gmail_manager.process_all(max_results=50),
                enabled=True,
            )
            logger.info(f"Scheduled gmail_all_accounts daily at {s.schedule_gmail_time}")
        else:
            logger.warning("gmail_manager not available — gmail task not scheduled")

        # Notes
        if self.notes_agent and create_process_notes_task:
            self.scheduler.add_task(
                name="process_notes",
                interval_minutes=1440,
                func=create_process_notes_task(self.notes_agent),
                enabled=True,
            )
            logger.info(f"Scheduled process_notes daily at {s.schedule_notes_time}")
        else:
            logger.warning("notes_agent not available — notes task not scheduled")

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
        print("  gmail / process_emails  - Process all Gmail accounts")
        print("\n NOTES COMMANDS:")
        print("  process_notes           - Summarize notes from input/notes/")
        print("\n EXPENSE COMMANDS:")
        print("  process_receipts        - Scan receipts directory")
        print("  expense_summary         - Summary by month and category")
        print("\n CREDIT CARD COMMANDS:")
        print("  credit_cards            - Process credit card statements")
        print("  credit_summary          - Full credit card summary")
        print("\n SCHEDULER COMMANDS:")
        print("  scheduler_status        - Show scheduled task status")
        print("\n SYSTEM COMMANDS:")
        print("  status                  - Check agent status")
        print("  help                    - Show this message")
        print("  quit / exit             - Exit")
        print("=" * 60)


__all__ = ["MasterOrchestrator", "AgentState"]
