# ai_agent/agents/telegram_agent.py

import logging
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    filters, ContextTypes, CallbackQueryHandler,
)
from telegram.error import NetworkError, TimedOut

logger = logging.getLogger(__name__)


class TelegramAgent:

    async def _error_handler(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Log errors without crashing the bot."""
        error = context.error
        if isinstance(error, (NetworkError, TimedOut, ConnectionError)):
            logger.warning(f"Network error in Telegram bot: {error}")
        else:
            logger.error(f"Telegram bot error: {error}", exc_info=error)
        return True

    """Telegram bot agent for receiving commands and sending results."""

    def __init__(self, settings, master_agent):
        self.settings     = settings
        self.master_agent = master_agent

        self.application = Application.builder().token(self.settings.telegram_token).build()
        self.setup_handlers()
        self.application.add_error_handler(self._error_handler)
        logger.info("TelegramAgent initialized successfully")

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
        add(CommandHandler("scheduler_status",     self.scheduler_status_command))
        add(CommandHandler("scheduler_enable",     self.scheduler_enable_command))
        add(CommandHandler("scheduler_disable",    self.scheduler_disable_command))
        add(CallbackQueryHandler(self.button_callback))
        add(MessageHandler(filters.COMMAND, self.unknown_command))

        logger.info("Handlers registered")

    # ------------------------------------------------------------------
    # Helper methods
    # ------------------------------------------------------------------

    async def _send_message(self, update: Update, text: str, parse_mode: str = None, reply_markup=None):
        """Safely send a message, handling both direct messages and callbacks."""
        try:
            if update.callback_query:
                try:
                    await update.callback_query.edit_message_text(
                        text, parse_mode=parse_mode, reply_markup=reply_markup
                    )
                    return
                except Exception as e:
                    logger.warning(f"Could not edit message: {e}")
            
            if update.message:
                await update.message.reply_text(text, parse_mode=parse_mode, reply_markup=reply_markup)
            elif update.callback_query and update.callback_query.message:
                await update.callback_query.message.reply_text(text, parse_mode=parse_mode, reply_markup=reply_markup)
        except Exception as e:
            logger.error(f"Failed to send message: {e}")

    async def _send_help(self, update: Update):
        await self._send_message(
            update,
            self._HELP_TEXT,
            parse_mode=None,
            reply_markup=InlineKeyboardMarkup(self._KEYBOARD),
        )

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
            InlineKeyboardButton("📊 Status",                  callback_data="cmd_status"),
            InlineKeyboardButton("⏰ Scheduler", callback_data="cmd_scheduler_status"),
        ],
        [
            InlineKeyboardButton("❓ Help",      callback_data="cmd_help"),
        ],
    ]

    _HELP_TEXT = (
        "🤖 AI Agent Commands\n\n"
        "📧 /gmail - Process all Gmail accounts\n"
        "📝 /process_notes - Process notes folder\n"
        "🧾 /process_receipts - Process receipts\n"
        "💰 /expense_summary - Expense summary\n"
        "💳 /process_credit_cards - Process credit card statements\n"
        "💰 /credit_summary - Credit summary\n"   
        "📊 /status - Agent status\n"
        "⏰ /scheduler_status - Scheduler status\n"
        "❓ /help - This help"
    )

    async def start_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await self._send_help(update)

    async def help_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await self._send_help(update)

    # ------------------------------------------------------------------
    # Button dispatcher
    # ------------------------------------------------------------------

    async def button_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = update.callback_query
        await query.answer()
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
            "scheduler_status":     self._cb_scheduler_status,
        }

        handler = dispatch.get(cmd)
        if handler:
            await handler(update)
        else:
            await self._send_message(update, f"❌ Unknown command: {cmd}")

    # ------------------------------------------------------------------
    # Shared Gmail helper
    # ------------------------------------------------------------------

    async def _run_gmail(self) -> str:
        gm = self.master_agent.gmail_manager
        if not gm:
            return "❌ Gmail manager not available"

        results = gm.process_all(max_results=50)

        if not results:
            return "📭 No Gmail accounts configured or all disabled"

        lines = ["✅ Gmail Complete\n"]
        total_processed = 0
        total_marked    = 0

        for account, res in results.items():
            status_icon = "✅" if res.get("status") == "success" else "❌"
            processed   = res.get("processed",   0)
            marked      = res.get("marked_read", 0)
            total_processed += processed
            total_marked    += marked
            lines.append(
                f"{status_icon} {account}: "
                f"{processed} scanned, {marked} marked read"
            )
            if res.get("status") != "success":
                lines.append(f"   ⚠️ {res.get('message', 'unknown error')}")

        lines.append(f"\n📊 Total: {total_processed} scanned, {total_marked} marked read")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Callbacks (inline buttons)
    # ------------------------------------------------------------------

    async def _cb_help(self, update: Update):
        await self._send_message(
            update,
            self._HELP_TEXT,
            parse_mode=None,
            reply_markup=InlineKeyboardMarkup(self._KEYBOARD),
        )

    async def _cb_status(self, update: Update):
        await self._send_message(update, "📊 Checking status...")
        try:
            status = self.master_agent.get_status()
            gm = self.master_agent.gmail_manager

            gmail_lines = ""
            if gm and hasattr(gm, 'list_accounts'):
                for info in gm.list_accounts():
                    icon = "✅" if info["token_file_exists"] else ("⚠️" if info["needs_first_auth"] else "❌")
                    flag = "" if info["enabled"] else " (disabled)"
                    gmail_lines += f"  {icon} {info['name']}{flag}\n"
            else:
                gmail_lines = "  ❌ not available\n"

            msg = (
                "🤖 AI Agent Status\n\n"
                f"LLM: {self.settings.llm_host}:{self.settings.llm_port}\n"
                f"Model: {self.settings.llm_model}\n\n"
                f"Gmail accounts:\n{gmail_lines}\n"
                f"Notes:        {'✅' if status['agents'].get('notes') else '❌'}\n"
                f"Expenses:     {'✅' if status['agents'].get('expenses') else '❌'}\n"
                f"Credit Cards: {'✅' if status['agents'].get('credit_cards') else '❌'}\n\n"
                f"Commands processed: {status['history_count']}"
            )
            await self._send_message(update, msg, parse_mode=None)
        except Exception as e:
            logger.error(f"Status callback error: {e}")
            await self._send_message(update, f"❌ Error: {e}")

    async def _cb_gmail(self, update: Update):
        await self._send_message(update, "📧 Processing all Gmail accounts... please wait.")
        try:
            msg = await self._run_gmail()
            await self._send_message(update, msg, parse_mode=None)
        except Exception as e:
            logger.error(f"Gmail callback error: {e}")
            await self._send_message(update, f"❌ Error: {e}")

    async def _cb_process_notes(self, update: Update):
        await self._send_message(update, "📝 Processing notes...")
        try:
            result = self.master_agent.execute("process_notes")
            if result.get("success"):
                data = result.get("result", {})
                msg  = f"✅ Notes Complete\n📄 Processed: {data.get('notes_processed', 0)}"
                await self._send_message(update, msg, parse_mode=None)
            else:
                await self._send_message(update, f"❌ Error: {result.get('error', 'Unknown')}")
        except Exception as e:
            await self._send_message(update, f"❌ Error: {e}")

    async def _cb_process_receipts(self, update: Update):
        await self._send_message(update, "🧾 Processing receipts...")
        try:
            result = self.master_agent.execute("process_receipts")
            if result.get("success"):
                data = result.get("result", {})
                msg  = (
                    f"✅ Receipts\n"
                    f"Success: {data.get('successful', 0)}\n"
                    f"Total: ${data.get('total_amount', 0):.2f}"
                )
                await self._send_message(update, msg, parse_mode=None)
            else:
                await self._send_message(update, f"❌ Error: {result.get('error', 'Unknown')}")
        except Exception as e:
            await self._send_message(update, f"❌ Error: {e}")

    async def _cb_expense_summary(self, update: Update):
        await self._send_message(update, "📊 Getting expense summary...")
        try:
            if not self.master_agent.expenses_agent:
                await self._send_message(update, "❌ Expenses agent not available")
                return
            summary = self.master_agent.expenses_agent.get_expense_summary()
            if summary.get("status") == "success":
                msg = (
                    f"📊 Expenses\n"
                    f"Total: ${summary.get('total_expenses', 0):.2f}\n"
                    f"Count: {summary.get('transaction_count', 0)}"
                )
                await self._send_message(update, msg, parse_mode=None)
            else:
                await self._send_message(update, f"📊 {summary.get('message', 'No data')}")
        except Exception as e:
            await self._send_message(update, f"❌ Error: {e}")

    async def _cb_process_credit_cards(self, update: Update):
        await self._send_message(update, "💳 Processing credit cards...")
        try:
            if not self.master_agent.credit_card_agent:
                await self._send_message(update, "❌ Credit card agent not available")
                return
            result = self.master_agent.credit_card_agent.process_statements()
            if result.get("status") == "success":
                msg = (
                    f"✅ Credit Cards\n"
                    f"Transactions: {result.get('new_transactions', 0)}\n"
                    f"Total: ${result.get('total_spent_cad', 0):.2f}"
                )
                await self._send_message(update, msg, parse_mode=None)
            else:
                await self._send_message(update, f"❌ {result.get('message', 'Unknown error')}")
        except Exception as e:
            await self._send_message(update, f"❌ Error: {e}")

    async def _cb_credit_summary(self, update: Update):
        await self._send_message(update, "📊 Getting credit summary...")
        try:
            if not self.master_agent.credit_card_agent:
                await self._send_message(update, "❌ Credit card agent not available")
                return
            from agents.credit_card_summary import CreditCardSummary
            now      = datetime.now()
            agent    = self.master_agent.credit_card_agent
            summary  = agent.get_summary_up_to_date(now.year, now.month)
            formatter = CreditCardSummary(agent.output_dir)
            msg      = formatter.format_for_telegram(summary)
            await self._send_message(update, msg, parse_mode=None)
        except Exception as e:
            logger.error(f"Credit summary callback error: {e}")
            await self._send_message(update, f"❌ Error: {e}")

    async def _cb_scheduler_status(self, update: Update):
        status = self.master_agent.get_scheduler_status()
        msg    = f"⏰ Scheduler\nRunning: {'✅' if status['running'] else '❌'}\n\n"
        for task in status["tasks"]:
            msg += f"• {task['name']}: {task['interval_minutes']}min {'✅' if task['enabled'] else '❌'}\n"
        await self._send_message(update, msg, parse_mode=None)

    # ------------------------------------------------------------------
    # Regular command handlers
    # ------------------------------------------------------------------

    async def status_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        try:
            status = self.master_agent.get_status()
            gm     = self.master_agent.gmail_manager
            gmail_lines = ""
            if gm and hasattr(gm, 'list_accounts'):
                for info in gm.list_accounts():
                    icon = "✅" if info["token_file_exists"] else ("⚠️" if info["needs_first_auth"] else "❌")
                    flag = "" if info["enabled"] else " (disabled)"
                    gmail_lines += f"  {icon} {info['name']}{flag}\n"
            else:
                gmail_lines = "  ❌ not available\n"

            msg = (
                "🤖 AI Agent Status\n\n"
                f"LLM: {self.settings.llm_host}:{self.settings.llm_port}\n\n"
                f"Gmail accounts:\n{gmail_lines}\n"
                f"Notes:        {'✅' if status['agents'].get('notes') else '❌'}\n"
                f"Expenses:     {'✅' if status['agents'].get('expenses') else '❌'}\n"
                f"Credit Cards: {'✅' if status['agents'].get('credit_cards') else '❌'}\n"
            )
            await update.message.reply_text(msg)
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {e}")

    async def gmail_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.message.reply_text("📧 Processing all Gmail accounts...")
        try:
            msg = await self._run_gmail()
            await update.message.reply_text(msg)
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {e}")

    async def process_notes_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.message.reply_text("📝 Processing notes...")
        try:
            result = self.master_agent.execute("process_notes")
            msg = "✅ Notes complete" if result.get("success") else f"❌ {result.get('error')}"
            await update.message.reply_text(msg)
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {e}")

    async def process_receipts_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.message.reply_text("🧾 Processing receipts...")
        try:
            result = self.master_agent.execute("process_receipts")
            data   = result.get("result", {})
            if result.get("success"):
                await update.message.reply_text(
                    f"✅ {data.get('successful', 0)} added, {data.get('failed', 0)} failed"
                )
            else:
                await update.message.reply_text(f"❌ {result.get('error')}")
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {e}")

    async def expense_summary_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.message.reply_text("📊 Getting expense summary...")
        try:
            if not self.master_agent.expenses_agent:
                await update.message.reply_text("❌ Expenses agent not available")
                return
            summary = self.master_agent.expenses_agent.get_expense_summary()
            if summary.get("status") == "success":
                await update.message.reply_text(f"📊 Total: ${summary.get('total_expenses', 0):.2f}")
            else:
                await update.message.reply_text(f"📊 {summary.get('message', 'No data')}")
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {e}")

    async def process_credit_cards_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.message.reply_text("💳 Processing credit cards...")
        try:
            if not self.master_agent.credit_card_agent:
                await update.message.reply_text("❌ Credit card agent not available")
                return
            result = self.master_agent.credit_card_agent.process_statements()
            if result.get("status") == "success":
                await update.message.reply_text(f"✅ ${result.get('total_spent_cad', 0):.2f}")
            else:
                await update.message.reply_text(f"❌ {result.get('message')}")
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {e}")

    async def credit_summary_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.message.reply_text("📊 Getting credit summary...")
        try:
            if not self.master_agent.credit_card_agent:
                await update.message.reply_text("❌ Credit card agent not available")
                return
            from agents.credit_card_summary import CreditCardSummary
            now       = datetime.now()
            agent     = self.master_agent.credit_card_agent
            summary   = agent.get_summary_up_to_date(now.year, now.month)
            formatter = CreditCardSummary(agent.output_dir)
            msg       = formatter.format_for_telegram(summary)
            await update.message.reply_text(msg)
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {e}")

    async def scheduler_status_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        status = self.master_agent.get_scheduler_status()
        msg    = f"⏰ Scheduler\nRunning: {'Yes' if status['running'] else 'No'}\n\n"
        for task in status["tasks"]:
            msg += f"• {task['name']}: {task['interval_minutes']}min ({'ON' if task['enabled'] else 'OFF'})\n"
        await update.message.reply_text(msg)

    async def scheduler_enable_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not context.args:
            await update.message.reply_text(
                "Usage: /scheduler_enable <task_name>\n"
                "Tasks: process_notes, process_receipts, gmail_all_accounts"
            )
            return
        task_name = context.args[0]
        for task in self.master_agent.scheduler.tasks:
            if task["name"] == task_name:
                task["enabled"] = True
                await update.message.reply_text(f"✅ Enabled: {task_name}")
                return
        await update.message.reply_text(f"❌ Task '{task_name}' not found")

    async def scheduler_disable_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not context.args:
            await update.message.reply_text(
                "Usage: /scheduler_disable <task_name>\n"
                "Tasks: process_notes, process_receipts, gmail_all_accounts"
            )
            return
        task_name = context.args[0]
        for task in self.master_agent.scheduler.tasks:
            if task["name"] == task_name:
                task["enabled"] = False
                await update.message.reply_text(f"✅ Disabled: {task_name}")
                return
        await update.message.reply_text(f"❌ Task '{task_name}' not found")

    async def unknown_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.message.reply_text("❓ Unknown command. Type /help to see available commands.")

    # ------------------------------------------------------------------
    # Start - Simple version (library handles reconnection)
    # ------------------------------------------------------------------

    def start(self):
        """Start Telegram bot - library handles reconnection automatically."""
        logger.info("Starting Telegram bot...")
        self.application.run_polling(
            allowed_updates=Update.ALL_TYPES,
            poll_interval=3.0,
            timeout=30,
            drop_pending_updates=True,
        )


__all__ = ["TelegramAgent"]