from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, TypedDict

from langgraph.graph import END, StateGraph

from gmail.account_manager import GmailAccountManager
from gmail.expense_summary import (
    build_summary,
    format_for_telegram,
)

try:
    from credit_cards import CreditCardAgent
except ImportError:
    CreditCardAgent = None

from utils.llm_utils import LLMClient
from utils.scheduler import AgentScheduler

logger = logging.getLogger(__name__)


class AgentState(TypedDict):
    command: str
    data: Dict[str, Any]
    result: Optional[Dict[str, Any]]
    error: Optional[str]
    timestamp: str


class MasterOrchestrator:
    def __init__(self, settings):
        self.settings = settings
        self.llm_client = LLMClient(settings)

        self.credit_card_agent: Optional[Any] = None
        self._initialize_credit_card_agent()

        self.gmail_manager: Optional[
            GmailAccountManager
        ] = None
        self._initialize_gmail_manager()

        self.workflow = self._build_workflow()
        self.processing_history: list = []

        account_count = 0

        if (
            self.gmail_manager
            and hasattr(
                self.gmail_manager,
                "list_accounts",
            )
        ):
            try:
                account_count = len(
                    self.gmail_manager.list_accounts()
                )
            except Exception:
                logger.warning(
                    "Unable to list Gmail accounts "
                    "during startup",
                    exc_info=True,
                )

        logger.info("Master Agent initialised")
        logger.info(
            "gmail_manager: %s (%d accounts)",
            self.gmail_manager is not None,
            account_count,
        )
        logger.info(
            "credit_card_agent: %s",
            self.credit_card_agent is not None,
        )

        self.scheduler = AgentScheduler(self)
        self._setup_scheduled_tasks()

    def _initialize_gmail_manager(self):
        try:
            self.gmail_manager = GmailAccountManager(
                self.settings,
                self.llm_client,
            )

            if self.gmail_manager:
                account_count = 0

                if hasattr(
                    self.gmail_manager,
                    "list_accounts",
                ):
                    try:
                        account_count = len(
                            self.gmail_manager.clients
                        )
                    except (AttributeError, TypeError):
                        logger.debug(
                            "Gmail account count is unavailable"
                        )

                logger.info(
                    "GmailAccountManager initialised "
                    "(%d active accounts)",
                    account_count,
                )
            else:
                logger.warning(
                    "GmailAccountManager returned None"
                )

        except Exception as error:
            logger.error(
                "GmailAccountManager init failed: %s",
                error,
                exc_info=True,
            )
            self.gmail_manager = None

    def _initialize_credit_card_agent(self):
        if CreditCardAgent is None:
            logger.info(
                "CreditCardAgent not available "
                "(module not found)"
            )
            return

        try:
            self.credit_card_agent = CreditCardAgent(
                self.settings,
                self.llm_client,
            )
            logger.info("CreditCardAgent initialised")
        except Exception as error:
            logger.error(
                "CreditCardAgent init failed: %s",
                error,
                exc_info=True,
            )
            self.credit_card_agent = None

    def _build_workflow(self):
        workflow = StateGraph(AgentState)

        workflow.add_node(
            "process_command",
            self._process_command,
        )
        workflow.add_node(
            "validate_inputs",
            self._validate_inputs,
        )
        workflow.add_node(
            "gmail_task",
            self._handle_gmail,
        )
        workflow.add_node(
            "expenses_task",
            self._handle_expenses,
        )
        workflow.add_node(
            "credit_cards_task",
            self._handle_credit_cards,
        )
        workflow.add_node(
            "generate_report",
            self._generate_report,
        )
        workflow.add_node(
            "cleanup",
            self._cleanup,
        )

        workflow.set_entry_point("process_command")
        workflow.add_edge(
            "process_command",
            "validate_inputs",
        )

        workflow.add_conditional_edges(
            "validate_inputs",
            self._route_command,
            {
                "gmail": "gmail_task",
                "expenses": "expenses_task",
                "credit_cards": "credit_cards_task",
                "end": "generate_report",
            },
        )

        workflow.add_edge(
            "gmail_task",
            "generate_report",
        )
        workflow.add_edge(
            "expenses_task",
            "generate_report",
        )
        workflow.add_edge(
            "credit_cards_task",
            "generate_report",
        )
        workflow.add_edge(
            "generate_report",
            "cleanup",
        )
        workflow.add_edge("cleanup", END)

        return workflow.compile()

    def _process_command(
        self,
        state: AgentState,
    ) -> Dict:
        logger.info(
            "Processing command: %s",
            state["command"],
        )
        parsed = self._parse_command(
            state["command"]
        )

        self.processing_history.append(
            {
                "timestamp": state["timestamp"],
                "command": state["command"],
                "status": "processing",
            }
        )

        return {
            "data": {
                **state.get("data", {}),
                "parsed_command": parsed,
            }
        }

    def _parse_command(self, command: str) -> Dict:
        cmd = command.lower().strip()
        parsed = {
            "original": command,
            "action": None,
            "options": {},
        }

        if cmd in (
            "process_receipts",
            "receipts",
            "expenses",
        ):
            parsed["action"] = "expenses"

        elif cmd in (
            "expense_summary",
            "summary",
        ):
            parsed["action"] = "expense_summary"

        elif cmd in (
            "process_emails",
            "emails",
            "gmail",
        ):
            parsed["action"] = "gmail"

        elif cmd in (
            "process_credit_cards",
            "credit_cards",
            "cc",
        ):
            parsed["action"] = "credit_cards"

        return parsed

    def _validate_inputs(
        self,
        state: AgentState,
    ) -> Dict:
        action = (
            state.get("data", {})
            .get("parsed_command", {})
            .get("action", "")
        )

        logger.info(
            "Validating inputs for action: %s",
            action,
        )
        return {}

    def _route_command(
        self,
        state: AgentState,
    ) -> str:
        action = (
            state.get("data", {})
            .get("parsed_command", {})
            .get("action", "")
        )

        routes = {
            "gmail": "gmail",
            "expenses": "expenses",
            "credit_cards": "credit_cards",
            "expense_summary": "expenses",
        }

        return routes.get(action, "end")

    def _handle_gmail(
        self,
        state: AgentState,
    ) -> Dict:
        logger.info(
            "Handling Gmail operation (multi-account)"
        )

        if not self.gmail_manager:
            return {
                "error": (
                    "GmailAccountManager not available"
                ),
                "result": None,
            }

        max_results = (
            state.get("data", {})
            .get("parsed_command", {})
            .get("options", {})
            .get("max_results", 50)
        )

        try:
            results = self.gmail_manager.process_all(
                max_emails=max_results
            )

            if not isinstance(results, dict):
                raise TypeError(
                    "GmailAccountManager.process_all "
                    "returned a non-dictionary result"
                )

            accounts = results.get("accounts", {})
            total_processed = results.get(
                "scanned",
                0,
            )
            total_marked = sum(
                account_result.get("marked_read", 0)
                for account_result in accounts.values()
                if isinstance(account_result, dict)
            )
            status = results.get("status", "error")

            result = {
                "status": status,
                "accounts": accounts,
                "processed": total_processed,
                "marked_read": total_marked,
                "scanned": results.get("scanned", 0),
                "receipts_saved": results.get(
                    "receipts_saved",
                    0,
                ),
                "expenses_total": results.get(
                    "expenses_total",
                    0.0,
                ),
                "processed_emails": results.get(
                    "processed_emails",
                    [],
                ),
                "message": (
                    f"Processed {total_processed} "
                    f"emails across {len(accounts)} accounts, "
                    f"marked {total_marked} as read"
                ),
            }

            if status != "success":
                return {
                    "error": (
                        "Gmail processing finished "
                        f"with status {status}"
                    ),
                    "result": result,
                }

            return {"result": result}

        except Exception as error:
            logger.error(
                "GmailAccountManager.process_all error: %s",
                error,
                exc_info=True,
            )
            return {
                "error": str(error),
                "result": None,
            }

    def _handle_expenses(
        self,
        state: AgentState,
    ) -> Dict:
        logger.info("Handling Expenses operation")

        try:
            receipts_dir = getattr(
                self.settings,
                "receipts_dir",
                None,
            )

            if not receipts_dir:
                receipts_dir = (
                    Path.home()
                    / ".gmail_agent"
                    / "data"
                    / "receipts"
                )

            receipts_dir = Path(receipts_dir)

            action = (
                state.get("data", {})
                .get("parsed_command", {})
                .get("action", "")
            )

            if action == "expense_summary":
                summary = build_summary(
                    receipts_dir,
                    months_back=6,
                )
                formatted = format_for_telegram(
                    summary,
                    months=3,
                )

                return {
                    "result": {
                        "status": "success",
                        "summary": summary,
                        "formatted": formatted,
                        "message": (
                            "Expense summary generated from "
                            f"{summary['receipt_count']} receipts"
                        ),
                    }
                }

            receipt_files = list(
                receipts_dir.glob("*.json")
            )
            total_amount = 0.0
            receipt_count = len(receipt_files)

            for receipt_file in receipt_files:
                try:
                    with receipt_file.open() as file_obj:
                        data = json.load(file_obj)

                    amount = float(
                        data.get("amount", 0) or 0
                    )
                    total_amount += amount

                except (
                    OSError,
                    ValueError,
                    TypeError,
                ) as error:
                    logger.warning(
                        "Skipping invalid receipt file %s: %s",
                        receipt_file,
                        error,
                    )

            return {
                "result": {
                    "status": "success",
                    "receipt_count": receipt_count,
                    "total_amount": total_amount,
                    "message": (
                        f"Found {receipt_count} receipts "
                        f"totaling ${total_amount:.2f}"
                    ),
                }
            }

        except Exception as error:
            logger.error(
                "Expenses error: %s",
                error,
                exc_info=True,
            )
            return {
                "error": str(error),
                "result": None,
            }

    def _handle_credit_cards(
        self,
        state: AgentState,
    ) -> Dict:
        logger.info("Handling Credit Cards operation")

        if not self.credit_card_agent:
            return {
                "error": (
                    "CreditCardAgent not initialised"
                ),
                "result": None,
            }

        try:
            result = (
                self.credit_card_agent.process_statements()
            )
            return {"result": result}

        except Exception as error:
            logger.error(
                "Credit cards error: %s",
                error,
                exc_info=True,
            )
            return {"error": str(error)}

    def _generate_report(
        self,
        state: AgentState,
    ) -> Dict:
        if state.get("error"):
            report = {
                "status": "error",
                "error": state["error"],
            }
        else:
            report = {
                "status": "success",
                "result": state.get("result"),
            }

        return {
            "data": {
                **state.get("data", {}),
                "report": report,
            }
        }

    def _cleanup(
        self,
        state: AgentState,
    ) -> Dict:
        if self.processing_history:
            self.processing_history[-1][
                "status"
            ] = "completed"
            self.processing_history[-1][
                "success"
            ] = state.get("error") is None

        logger.info("Cleanup complete")
        return {}

    def execute(
        self,
        command: str,
    ) -> Dict[str, Any]:
        logger.info(
            "execute() called: %r",
            command,
        )

        try:
            initial_state: AgentState = {
                "command": command,
                "data": {},
                "result": None,
                "error": None,
                "timestamp": (
                    datetime.now().isoformat()
                ),
            }

            final_state = self.workflow.invoke(
                initial_state
            )

            return {
                "success": (
                    final_state.get("error") is None
                ),
                "result": final_state.get("result"),
                "error": final_state.get("error"),
                "timestamp": final_state.get(
                    "timestamp"
                ),
            }

        except Exception as error:
            logger.error(
                "Workflow error: %s",
                error,
                exc_info=True,
            )
            return {
                "success": False,
                "result": None,
                "error": str(error),
            }

    def get_status(self) -> Dict[str, Any]:
        gmail_accounts = []

        if self.gmail_manager:
            try:
                gmail_accounts = list(
                    self.gmail_manager.clients
                )
            except Exception:
                logger.warning(
                    "Unable to list Gmail accounts for status",
                    exc_info=True,
                )

        return {
            "initialized": True,
            "agents": {
                "gmail": (
                    self.gmail_manager is not None
                ),
                "notes": False,
                "expenses": True,
                "credit_cards": (
                    self.credit_card_agent is not None
                ),
            },
            "gmail_accounts": gmail_accounts,
            "history_count": len(
                self.processing_history
            ),
        }

    def _setup_scheduled_tasks(self):
        if self.gmail_manager:
            self.scheduler.add_task(
                name="gmail_all_accounts",
                interval_minutes=1440,
                func=lambda: (
                    self.gmail_manager.process_all(
                        max_emails=50
                    )
                ),
                enabled=True,
            )
            logger.info(
                "Scheduled gmail_all_accounts daily at %s",
                self.settings.schedule_gmail_time,
            )
        else:
            logger.warning(
                "gmail_manager not available; "
                "Gmail task not scheduled"
            )

    def start_scheduler(self):
        self.scheduler.start()
        logger.info(
            "Scheduler started with %d tasks",
            len(self.scheduler.tasks),
        )

    def stop_scheduler(self):
        self.scheduler.stop()

    def get_scheduler_status(
        self,
    ) -> Dict[str, Any]:
        return self.scheduler.get_status()

    def list_commands(self):
        print("\n" + "=" * 60)
        print("AVAILABLE COMMANDS")
        print("=" * 60)
        print("\n EMAIL COMMANDS:")
        print(
            "  gmail / process_emails"
            "  - Process all Gmail accounts"
        )
        print("\n EXPENSE COMMANDS:")
        print(
            "  process_receipts"
            "        - Scan receipts directory"
        )
        print(
            "  expense_summary"
            "         - Summary by month and category"
        )
        print("\n CREDIT CARD COMMANDS:")
        print(
            "  credit_cards"
            "            - Process credit card statements"
        )
        print(
            "  credit_summary"
            "          - Full credit card summary"
        )
        print("\n SCHEDULER COMMANDS:")
        print(
            "  scheduler_status"
            "        - Show scheduled task status"
        )
        print("\n SYSTEM COMMANDS:")
        print(
            "  status"
            "                  - Check agent status"
        )
        print(
            "  help"
            "                    - Show this message"
        )
        print(
            "  quit / exit"
            "             - Exit"
        )
        print("=" * 60)


__all__ = [
    "MasterOrchestrator",
    "AgentState",
]