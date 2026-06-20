# ai_agent/telegram_agent.py
#
# Moved from agents/telegram_agent.py — agents/ folder retired,
# all real logic now lives in gmail/, credit_cards/, expenses/, notes/.
# This file is an orchestration wrapper (Telegram I/O only), so it
# stays plain Python — no IP to protect here.

import logging
import asyncio
import httpx
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    filters, ContextTypes, CallbackQueryHandler,
)
from telegram.error import Forbidden, TimedOut, NetworkError, RetryAfter

logger = logging.getLogger(__name__)


class TelegramAgent:
    """Telegram bot agent for receiving commands and sending results."""

    def __init__(self, settings, master_agent):
        self.settings     = settings
        self.master_agent = master_agent
        self.application = None
        self._setup_application()
        logger.info("TelegramAgent initialized successfully")

    def _setup_application(self):
        """Setup the application with better error handling."""
        builder = Application.builder().token(self.settings.telegram_token)
        
        # Add better connection settings
        builder.connect_timeout(30.0)
        builder.read_timeout(30.0)
        builder.write_timeout(30.0)
        builder.pool_timeout(30.0)
        
        self.application = builder.build()
        self.setup_handlers()
        
        # Add error handler
        self.application.add_error_handler(self.error_handler)

    # ------------------------------------------------------------------
    # Handler registration
    # ------------------------------------------------------------------

    def setup_handlers(self):
        add = self.application.add_handler

        add(CommandHandler("start",                self.start_command))
        add(CommandHandler("help",                 self.help_command))
        add(CommandHandler("status",               self.status_command))
        add(CommandHandler("gmail",                self.gmail_command))
        add(CommandHandler("process_notes",        self.process_notes_command))
        add(CommandHandler("process_receipts",     self.process_receipts_command))
        add(CommandHandler("expense_summary",      self.expense_summary_command))
        add(CommandHandler("process_credit_cards", self.process_credit_cards_command))
        add(CommandHandler("credit_summary",       self.credit_summary_command))
        add(CommandHandler("credit_categories",    self.credit_categories_command))
        add(CommandHandler("scheduler_status",     self.scheduler_status_command))
        add(CommandHandler("scheduler_enable",     self.scheduler_enable_command))
        add(CommandHandler("scheduler_disable",    self.scheduler_disable_command))
        add(CallbackQueryHandler(self.button_callback))
        add(MessageHandler(filters.COMMAND, self.unknown_command))

        logger.info("Handlers registered")

    # ------------------------------------------------------------------
    # Error handler
    # ------------------------------------------------------------------

    async def error_handler(self, update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handle errors gracefully with reconnect logic."""
        error = context.error
        
        # Log the error
        logger.error(f"Update {update} caused error {error}")
        
        # Handle specific errors
        if isinstance(error, (httpx.ReadError, httpx.ConnectError, httpx.TimeoutException)):
            logger.warning("Network error detected - will retry on next update")
            # The bot will automatically retry on next poll
            return
        
        if isinstance(error, Forbidden):
            logger.warning(f"Bot was blocked by user. Update: {update}")
            return
        
        if isinstance(error, RetryAfter):
            retry_after = error.retry_after
            logger.warning(f"Rate limited. Retry after {retry_after} seconds")
            await asyncio.sleep(retry_after)
            return
        
        if isinstance(error, TimedOut):
            logger.warning("Timeout error - will retry on next poll")
            return
        
        # For other errors, try to notify the user if possible
        if isinstance(update, Update) and update.effective_message:
            try:
                await update.effective_message.reply_text(
                    "❌ An error occurred while processing your request."
                )
            except Exception:
                pass
        
        # Log the full traceback for debugging
        logger.exception("Error in Telegram bot handler", exc_info=error)

    # ------------------------------------------------------------------
    # Safe message sending helper
    # ------------------------------------------------------------------

    async def _safe_send_message(self, update: Update, text: str, **kwargs) -> bool:
        """
        Safely send a message, handling common errors.
        Returns True if message was sent successfully, False otherwise.
        """
        max_retries = 3
        for attempt in range(max_retries):
            try:
                await update.message.reply_text(text, **kwargs)
                return True
            except Forbidden:
                logger.warning(f"Bot was blocked by user {update.effective_user.id}")
                return False
            except TimedOut:
                logger.warning(f"Timeout when sending message (attempt {attempt + 1})")
                if attempt < max_retries - 1:
                    await asyncio.sleep(2 ** attempt)  # Exponential backoff
                continue
            except NetworkError:
                logger.warning(f"Network error when sending message (attempt {attempt + 1})")
                if attempt < max_retries - 1:
                    await asyncio.sleep(2 ** attempt)
                continue
            except RetryAfter as e:
                logger.warning(f"Rate limited. Retry after {e.retry_after} seconds")
                await asyncio.sleep(e.retry_after)
                continue
            except Exception as e:
                logger.error(f"Unexpected error sending message: {e}")
                return False
        return False

    async def _safe_edit_message(self, query, text: str, **kwargs) -> bool:
        """Safely edit a message, handling common errors."""
        max_retries = 3
        for attempt in range(max_retries):
            try:
                await query.edit_message_text(text, **kwargs)
                return True
            except Forbidden:
                logger.warning(f"Bot was blocked by user {query.from_user.id}")
                return False
            except TimedOut:
                logger.warning(f"Timeout when editing message (attempt {attempt + 1})")
                if attempt < max_retries - 1:
                    await asyncio.sleep(2 ** attempt)
                continue
            except NetworkError:
                logger.warning(f"Network error when editing message (attempt {attempt + 1})")
                if attempt < max_retries - 1:
                    await asyncio.sleep(2 ** attempt)
                continue
            except Exception as e:
                logger.error(f"Unexpected error editing message: {e}")
                return False
        return False

    # ------------------------------------------------------------------
    # Keyboard / help
    # ------------------------------------------------------------------

    _KEYBOARD = [
        [
            InlineKeyboardButton("📧 Gmail",          callback_data="cmd_gmail"),
            InlineKeyboardButton("📝 Process Notes",  callback_data="cmd_process_notes"),
        ],
        [
            InlineKeyboardButton("🧾 Process Receipts",  callback_data="cmd_process_receipts"),
            InlineKeyboardButton("💰 Expense Summary",   callback_data="cmd_expense_summary"),
        ],
        [
            InlineKeyboardButton("💳 Credit Cards",   callback_data="cmd_process_credit_cards"),
            InlineKeyboardButton("📊 Credit Summary", callback_data="cmd_credit_summary"),
        ],
        [
            InlineKeyboardButton("🏷️ Categories & Merchants", callback_data="cmd_credit_categories"),
            InlineKeyboardButton("📊 Status",                  callback_data="cmd_status"),
        ],
        [
            InlineKeyboardButton("⏰ Scheduler", callback_data="cmd_scheduler_status"),
            InlineKeyboardButton("❓ Help",      callback_data="cmd_help"),
        ],
    ]

    _HELP_TEXT = (
        "🤖 <b>AI Agent Commands</b>\n\n"
        "📧 /gmail — Process all Gmail accounts\n"
        "📝 /process_notes — Process notes folder\n"
        "🧾 /process_receipts — Process receipts\n"
        "💰 /expense_summary — Expense summary\n"
        "💳 /process_credit_cards — Process credit card statements\n"
        "📊 /credit_summary — Full summary: totals, banks, categories, merchants\n"
        "🏷 /credit_categories — Alias for /credit_summary\n"
        "📊 /status — Agent status\n"
        "⏰ /scheduler_status — Scheduler status\n"
        "❓ /help — This help"
    )

    async def start_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await self._send_help(update)

    async def help_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await self._send_help(update)

    async def _send_help(self, update: Update):
        await self._safe_send_message(
            update,
            self._HELP_TEXT,
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(self._KEYBOARD),
        )

    # ------------------------------------------------------------------
    # Button dispatcher
    # ------------------------------------------------------------------

    async def button_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = update.callback_query
        
        try:
            await query.answer()
        except (Forbidden, TimedOut, NetworkError):
            logger.warning("Could not answer callback query")
            return
        
        cmd = query.data.replace("cmd_", "")

        dispatch = {
            "help":                 self._cb_help,
            "status":               self._cb_status,
            "gmail":                self._cb_gmail,
            "process_notes":        self._cb_process_notes,
            "process_receipts":     self._cb_process_receipts,
            "expense_summary":      self._cb_expense_summary,
            "process_credit_cards": self._cb_process_credit_cards,
            "credit_summary":       self._cb_credit_summary,
            "credit_categories":    self._cb_credit_categories,
            "scheduler_status":     self._cb_scheduler_status,
        }

        handler = dispatch.get(cmd)
        if handler:
            await handler(query)
        else:
            await self._safe_edit_message(query, f"❌ Unknown command: {cmd}")

    # ------------------------------------------------------------------
    # Shared Gmail helper
    # ------------------------------------------------------------------

    async def _run_gmail(self) -> str:
        """Call GmailAccountManager.process_all() and return formatted result."""
        gm = self.master_agent.gmail_manager
        if not gm:
            return "❌ Gmail manager not available"

        results = gm.process_all(max_results=50)

        if not results:
            return "📭 No Gmail accounts configured or all disabled"

        lines = ["✅ *Gmail Complete*\n"]
        total_processed = 0
        total_marked    = 0

        for account, res in results.items():
            status_icon = "✅" if res.get("status") == "success" else "❌"
            processed   = res.get("processed",   0)
            marked      = res.get("marked_read", 0)
            total_processed += processed
            total_marked    += marked
            lines.append(
                f"{status_icon} *{account}*: "
                f"{processed} scanned, {marked} marked read"
            )
            if res.get("status") != "success":
                lines.append(f"   ⚠️ {res.get('message', 'unknown error')}")

        lines.append(f"\n📊 Total: {total_processed} scanned, {total_marked} marked read")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Callbacks (inline buttons)
    # ------------------------------------------------------------------

    async def _cb_help(self, query):
        await self._safe_edit_message(
            query,
            self._HELP_TEXT,
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(self._KEYBOARD),
        )

    async def _cb_status(self, query):
        await self._safe_edit_message(query, "📊 Checking status…")
        try:
            status = self.master_agent.get_status()
            gm = self.master_agent.gmail_manager

            gmail_lines = ""
            if gm:
                for info in gm.list_accounts():
                    icon = "✅" if info["token_file_exists"] else ("⚠️" if info["needs_first_auth"] else "❌")
                    flag = "" if info["enabled"] else " *(disabled)*"
                    gmail_lines += f"  {icon} {info['name']}{flag}\n"
            else:
                gmail_lines = "  ❌ not available\n"

            msg = (
                "🤖 *AI Agent Status*\n\n"
                f"*LLM:* `{self.settings.llm_host}:{self.settings.llm_port}`\n"
                f"*Model:* `{self.settings.llm_model}`\n\n"
                f"*Gmail accounts:*\n{gmail_lines}\n"
                f"*Notes:*        {'✅' if status['agents'].get('notes')        else '❌'}\n"
                f"*Expenses:*     {'✅' if status['agents'].get('expenses')     else '❌'}\n"
                f"*Credit Cards:* {'✅' if status['agents'].get('credit_cards') else '❌'}\n\n"
                f"*Commands processed:* {status['history_count']}"
            )
            await self._safe_edit_message(query, msg, parse_mode="Markdown")
        except Exception as e:
            logger.error(f"Status callback error: {e}")
            await self._safe_edit_message(query, f"❌ Error: {e}")

    async def _cb_gmail(self, query):
        await self._safe_edit_message(query, "📧 Processing all Gmail accounts… please wait.")
        try:
            msg = await self._run_gmail()
            await self._safe_edit_message(query, msg, parse_mode="Markdown")
        except Exception as e:
            logger.error(f"Gmail callback error: {e}")
            await self._safe_edit_message(query, f"❌ Error: {e}")

    async def _cb_process_notes(self, query):
        await self._safe_edit_message(query, "📝 Processing notes…")
        try:
            result = self.master_agent.execute("process_notes")
            if result.get("success"):
                data = result.get("result", {})
                msg  = f"✅ *Notes Complete*\n📄 Processed: {data.get('notes_processed', 0)}"
                await self._safe_edit_message(query, msg, parse_mode="Markdown")
            else:
                await self._safe_edit_message(query, f"❌ Error: {result.get('error', 'Unknown')}")
        except Exception as e:
            await self._safe_edit_message(query, f"❌ Error: {e}")

    async def _cb_process_receipts(self, query):
        await self._safe_edit_message(query, "🧾 Processing receipts…")
        try:
            result = self.master_agent.execute("process_receipts")
            if result.get("success"):
                data = result.get("result", {})
                msg  = (
                    f"✅ *Receipts*\n"
                    f"✅ Success: {data.get('successful', 0)}\n"
                    f"💰 Total: ${data.get('total_amount', 0):.2f}"
                )
                await self._safe_edit_message(query, msg, parse_mode="Markdown")
            else:
                await self._safe_edit_message(query, f"❌ Error: {result.get('error', 'Unknown')}")
        except Exception as e:
            await self._safe_edit_message(query, f"❌ Error: {e}")

    async def _cb_expense_summary(self, query):
        await self._safe_edit_message(query, "📊 Getting expense summary…")
        try:
            if not self.master_agent.expenses_agent:
                await self._safe_edit_message(query, "❌ Expenses agent not available")
                return
            summary = self.master_agent.expenses_agent.get_expense_summary()
            if summary.get("status") == "success":
                msg = (
                    f"📊 *Expenses*\n"
                    f"💰 Total: ${summary.get('total_expenses', 0):.2f}\n"
                    f"📝 Count: {summary.get('transaction_count', 0)}"
                )
                await self._safe_edit_message(query, msg, parse_mode="Markdown")
            else:
                await self._safe_edit_message(query, f"📊 {summary.get('message', 'No data')}")
        except Exception as e:
            await self._safe_edit_message(query, f"❌ Error: {e}")

    async def _cb_process_credit_cards(self, query):
        await self._safe_edit_message(query, "💳 Processing credit cards…")
        try:
            if not self.master_agent.credit_card_agent:
                await self._safe_edit_message(query, "❌ Credit card agent not available")
                return
            result = self.master_agent.credit_card_agent.process_statements()
            if result.get("status") == "success":
                msg = (
                    f"✅ *Credit Cards*\n"
                    f"💳 Transactions: {result.get('new_transactions', 0)}\n"
                    f"💰 Total: ${result.get('total_spent_cad', 0):.2f}"
                )
                await self._safe_edit_message(query, msg, parse_mode="Markdown")
            else:
                await self._safe_edit_message(query, f"❌ {result.get('message', 'Unknown error')}")
        except Exception as e:
            await self._safe_edit_message(query, f"❌ Error: {e}")

    async def _cb_credit_summary(self, query):
        await self._safe_edit_message(query, "📊 Getting credit summary…")
        try:
            if not self.master_agent.credit_card_agent:
                await self._safe_edit_message(query, "❌ Credit card agent not available")
                return
            from credit_cards import CreditCardSummary
            now      = datetime.now()
            agent    = self.master_agent.credit_card_agent
            summary  = agent.get_summary_up_to_date(now.year, now.month)
            formatter = CreditCardSummary(agent.output_dir)
            msg      = formatter.format_for_telegram(summary)
            await self._safe_edit_message(query, msg, parse_mode="Markdown")
        except Exception as e:
            logger.error(f"Credit summary callback error: {e}")
            await self._safe_edit_message(query, f"❌ Error: {e}")

    async def _cb_credit_categories(self, query):
        await self._cb_credit_summary(query)

    async def _cb_scheduler_status(self, query):
        status = self.master_agent.get_scheduler_status()
        msg    = f"⏰ *Scheduler*\nRunning: {'✅' if status['running'] else '❌'}\n\n"
        for task in status["tasks"]:
            msg += f"• {task['name']}: {task['interval_minutes']}min {'✅' if task['enabled'] else '❌'}\n"
        await self._safe_edit_message(query, msg, parse_mode="Markdown")

    # ------------------------------------------------------------------
    # Regular command handlers
    # ------------------------------------------------------------------

    async def status_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        try:
            status = self.master_agent.get_status()
            gm     = self.master_agent.gmail_manager
            gmail_lines = ""
            if gm:
                for info in gm.list_accounts():
                    icon = "✅" if info["token_file_exists"] else ("⚠️" if info["needs_first_auth"] else "❌")
                    flag = "" if info["enabled"] else " *(disabled)*"
                    gmail_lines += f"  {icon} {info['name']}{flag}\n"
            else:
                gmail_lines = "  ❌ not available\n"

            msg = (
                "🤖 *AI Agent Status*\n\n"
                f"*LLM:* `{self.settings.llm_host}:{self.settings.llm_port}`\n\n"
                f"*Gmail accounts:*\n{gmail_lines}\n"
                f"*Notes:*        {'✅' if status['agents'].get('notes')        else '❌'}\n"
                f"*Expenses:*     {'✅' if status['agents'].get('expenses')     else '❌'}\n"
                f"*Credit Cards:* {'✅' if status['agents'].get('credit_cards') else '❌'}\n"
            )
            await self._safe_send_message(update, msg, parse_mode="Markdown")
        except Exception as e:
            await self._safe_send_message(update, f"❌ Error: {e}")

    async def gmail_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self._safe_send_message(update, "📧 Processing all Gmail accounts…"):
            return
        try:
            msg = await self._run_gmail()
            await self._safe_send_message(update, msg, parse_mode="Markdown")
        except Exception as e:
            await self._safe_send_message(update, f"❌ Error: {e}")

    async def process_notes_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self._safe_send_message(update, "📝 Processing notes…"):
            return
        try:
            result = self.master_agent.execute("process_notes")
            msg = "✅ Notes complete" if result.get("success") else f"❌ {result.get('error')}"
            await self._safe_send_message(update, msg)
        except Exception as e:
            await self._safe_send_message(update, f"❌ Error: {e}")

    async def process_receipts_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self._safe_send_message(update, "🧾 Processing receipts…"):
            return
        try:
            result = self.master_agent.execute("process_receipts")
            data   = result.get("result", {})
            if result.get("success"):
                await self._safe_send_message(
                    update,
                    f"✅ {data.get('successful', 0)} added, {data.get('failed', 0)} failed"
                )
            else:
                await self._safe_send_message(update, f"❌ {result.get('error')}")
        except Exception as e:
            await self._safe_send_message(update, f"❌ Error: {e}")

    async def expense_summary_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self._safe_send_message(update, "📊 Getting expense summary…"):
            return
        try:
            if not self.master_agent.expenses_agent:
                await self._safe_send_message(update, "❌ Expenses agent not available")
                return
            summary = self.master_agent.expenses_agent.get_expense_summary()
            if summary.get("status") == "success":
                await self._safe_send_message(update, f"📊 Total: ${summary.get('total_expenses', 0):.2f}")
            else:
                await self._safe_send_message(update, f"📊 {summary.get('message', 'No data')}")
        except Exception as e:
            await self._safe_send_message(update, f"❌ Error: {e}")

    async def process_credit_cards_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self._safe_send_message(update, "💳 Processing credit cards…"):
            return
        try:
            if not self.master_agent.credit_card_agent:
                await self._safe_send_message(update, "❌ Credit card agent not available")
                return
            result = self.master_agent.credit_card_agent.process_statements()
            if result.get("status") == "success":
                await self._safe_send_message(update, f"✅ ${result.get('total_spent_cad', 0):.2f}")
            else:
                await self._safe_send_message(update, f"❌ {result.get('message')}")
        except Exception as e:
            await self._safe_send_message(update, f"❌ Error: {e}")

    async def credit_summary_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self._safe_send_message(update, "📊 Getting credit summary…"):
            return
        try:
            if not self.master_agent.credit_card_agent:
                await self._safe_send_message(update, "❌ Credit card agent not available")
                return
            from credit_cards import CreditCardSummary
            now       = datetime.now()
            agent     = self.master_agent.credit_card_agent
            summary   = agent.get_summary_up_to_date(now.year, now.month)
            formatter = CreditCardSummary(agent.output_dir)
            msg       = formatter.format_for_telegram(summary)
            await self._safe_send_message(update, msg, parse_mode="Markdown")
        except Exception as e:
            await self._safe_send_message(update, f"❌ Error: {e}")

    async def credit_categories_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await self.credit_summary_command(update, context)

    async def scheduler_status_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        status = self.master_agent.get_scheduler_status()
        msg    = f"⏰ Scheduler\nRunning: {'Yes' if status['running'] else 'No'}\n\n"
        for task in status["tasks"]:
            msg += f"• {task['name']}: {task['interval_minutes']}min ({'ON' if task['enabled'] else 'OFF'})\n"
        await self._safe_send_message(update, msg)

    async def scheduler_enable_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not context.args:
            await self._safe_send_message(
                update,
                "Usage: /scheduler_enable <task_name>\n"
                "Tasks: process_notes, process_receipts, gmail_all_accounts"
            )
            return
        task_name = context.args[0]
        for task in self.master_agent.scheduler.tasks:
            if task["name"] == task_name:
                task["enabled"] = True
                await self._safe_send_message(update, f"✅ Enabled: {task_name}")
                return
        await self._safe_send_message(update, f"❌ Task '{task_name}' not found")

    async def scheduler_disable_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not context.args:
            await self._safe_send_message(
                update,
                "Usage: /scheduler_disable <task_name>\n"
                "Tasks: process_notes, process_receipts, gmail_all_accounts"
            )
            return
        task_name = context.args[0]
        for task in self.master_agent.scheduler.tasks:
            if task["name"] == task_name:
                task["enabled"] = False
                await self._safe_send_message(update, f"✅ Disabled: {task_name}")
                return
        await self._safe_send_message(update, f"❌ Task '{task_name}' not found")

    async def unknown_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await self._safe_send_message(update, "❓ Unknown command. Type /help to see available commands.")

    # ------------------------------------------------------------------
    # Start with auto-reconnect
    # ------------------------------------------------------------------

    def start(self):
        """Start the Telegram bot with auto-reconnect and better error handling."""
        logger.info("Starting Telegram bot with auto-reconnect…")
        
        # Run with better error handling
        while True:
            try:
                self.application.run_polling(
                    allowed_updates=Update.ALL_TYPES,
                    poll_interval=2.0,
                    timeout=30,
                    drop_pending_updates=True,
                )
                break
            except (httpx.ReadError, httpx.ConnectError, httpx.TimeoutException) as e:
                logger.error(f"Connection error: {e}. Reconnecting in 10 seconds...")
                import time
                time.sleep(10)
                continue
            except Exception as e:
                logger.error(f"Unexpected error: {e}. Restarting...")
                import time
                time.sleep(5)
                continue


__all__ = ["TelegramAgent"]

