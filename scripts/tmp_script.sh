# Check what methods exist in PatternCache
head -n 20 "$0"


cd ~/myrepo/ai_agent

cat > master_orchestrator.py << 'EOF'
# ai_agent/master_orchestrator.py

import logging
from datetime import datetime
from typing import Any, Dict, Optional, TypedDict

from langgraph.graph import END, StateGraph

from gmail import GmailAccountManager
from utils.llm_utils import LLMClient
from utils.scheduler import AgentScheduler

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

        # ── Gmail Manager (multi-account) ──────────────────────────────────
        self.gmail_manager: Optional[GmailAccountManager] = None
        self._initialize_gmail_manager()

        self.workflow = self._build_workflow()
        self.processing_history: list = []

        logger.info("Master Agent initialised")
        logger.info(f"  gmail_manager  : {self.gmail_manager  is not None} "
                    f"({len(self.gmail_manager) if self.gmail_manager else 0} accounts)")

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
            logger.info(f"✅ GmailAccountManager initialised "
                        f"({len(self.gmail_manager)} active account(s))")
        except Exception as e:
            logger.error(f"GmailAccountManager init failed: {e}", exc_info=True)
            self.gmail_manager = None

    # ------------------------------------------------------------------
    # Workflow
    # ------------------------------------------------------------------

    def _build_workflow(self):
        workflow = StateGraph(AgentState)

        workflow.add_node("process_command",   self._process_command)
        workflow.add_node("validate_inputs",   self._validate_inputs)
        workflow.add_node("gmail_task",        self._handle_gmail)
        workflow.add_node("generate_report",   self._generate_report)
        workflow.add_node("cleanup",           self._cleanup)

        workflow.set_entry_point("process_command")
        workflow.add_edge("process_command", "validate_inputs")

        workflow.add_conditional_edges(
            "validate_inputs",
            self._route_command,
            {
                "gmail": "gmail_task",
                "end":   "generate_report",
            },
        )

        workflow.add_edge("gmail_task",        "generate_report")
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

        if cmd in ("process_emails", "emails", "gmail"):
            parsed["action"] = "gmail"
        elif cmd in ("gmail process all", "gmail_all"):
            parsed["action"] = "gmail"
            parsed["options"] = {"max_results": 50}

        return parsed

    def _validate_inputs(self, state: AgentState) -> Dict:
        action = state.get("data", {}).get("parsed_command", {}).get("action", "")
        logger.info(f"Validating inputs for action: {action}")
        return {}

    def _route_command(self, state: AgentState) -> str:
        action = state.get("data", {}).get("parsed_command", {}).get("action", "")
        routes = {
            "gmail": "gmail",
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
            total_processed  = sum(r.get("processed",   0) for r in results.values())
            total_marked     = sum(r.get("marked_read", 0) for r in results.values())
            return {
                "result": {
                    "status":         "success",
                    "accounts":       results,
                    "processed":      total_processed,
                    "marked_read":    total_marked,
                    "scanned":        total_processed,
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
    # Status / scheduler
    # ------------------------------------------------------------------

    def get_status(self) -> Dict[str, Any]:
        gmail_accounts = (
            self.gmail_manager.list_accounts() if self.gmail_manager else []
        )
        return {
            "initialized": True,
            "agents": {
                "gmail": self.gmail_manager is not None,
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
        print("\n SCHEDULER COMMANDS:")
        print("  scheduler_status        - Show scheduled task status")
        print("\n SYSTEM COMMANDS:")
        print("  status                  - Check agent status")
        print("  help                    - Show this message")
        print("  quit / exit             - Exit")
        print("=" * 60)


__all__ = ["MasterOrchestrator", "AgentState"]
EOF

echo "✅ master_orchestrator.py cleaned up"