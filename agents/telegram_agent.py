# ai_agent/agents/telegram_agent.py

import logging
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    filters, ContextTypes, CallbackQueryHandler,
)

logger = logging.getLogger(__name__)


class TelegramAgent:
    """Telegram bot agent for receiving commands and sending results."""

    def __init__(self, settings, master_agent):
        self.settings     = settings
        self.master_agent = master_agent

        self.application = Application.builder().token(self.settings.telegram_token).build()
        self.setup_handlers()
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
        add(CommandHandler("credit_categories",    self.credit_categories_command))
        add(CommandHandler("scheduler_status",     self.scheduler_status_command))
        add(CommandHandler("scheduler_enable",     self.scheduler_enable_command))
        add(CommandHandler("scheduler_disable",    self.scheduler_disable_command))
        add(CallbackQueryHandler(self.button_callback))
        add(MessageHandler(filters.COMMAND, self.unknown_command))

        logger.info("Handlers registered")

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
        await update.message.reply_text(
            self._HELP_TEXT,
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(self._KEYBOARD),
        )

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
            "credit_categories":    self._cb_credit_categories,
            "scheduler_status":     self._cb_scheduler_status,
        }

        handler = dispatch.get(cmd)
        if handler:
            await handler(query)
        else:
            await query.edit_message_text(f"❌ Unknown command: {cmd}")

    # ------------------------------------------------------------------
    # Shared Gmail helper — used by both /gmail command and button
    # ------------------------------------------------------------------

    async def _run_gmail(self) -> str:
        """
        Call GmailAccountManager.process_all() and return a formatted
        result string suitable for both command and callback responses.
        """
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
        await query.edit_message_text(
            self._HELP_TEXT,
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(self._KEYBOARD),
        )

    async def _cb_status(self, query):
        await query.edit_message_text("📊 Checking status…")
        try:
            status = self.master_agent.get_status()
            gm = self.master_agent.gmail_manager

            # Per-account Gmail lines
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
            await query.edit_message_text(msg, parse_mode="Markdown")
        except Exception as e:
            logger.error(f"Status callback error: {e}")
            await query.edit_message_text(f"❌ Error: {e}")

    async def _cb_gmail(self, query):
        await query.edit_message_text("📧 Processing all Gmail accounts… please wait.")
        try:
            msg = await self._run_gmail()
            await query.edit_message_text(msg, parse_mode="Markdown")
        except Exception as e:
            logger.error(f"Gmail callback error: {e}")
            await query.edit_message_text(f"❌ Error: {e}")

    async def _cb_process_notes(self, query):
        await query.edit_message_text("📝 Processing notes…")
        try:
            result = self.master_agent.execute("process_notes")
            if result.get("success"):
                data = result.get("result", {})
                msg  = f"✅ *Notes Complete*\n📄 Processed: {data.get('notes_processed', 0)}"
                await query.edit_message_text(msg, parse_mode="Markdown")
            else:
                await query.edit_message_text(f"❌ Error: {result.get('error', 'Unknown')}")
        except Exception as e:
            await query.edit_message_text(f"❌ Error: {e}")

    async def _cb_process_receipts(self, query):
        await query.edit_message_text("🧾 Processing receipts…")
        try:
            result = self.master_agent.execute("process_receipts")
            if result.get("success"):
                data = result.get("result", {})
                msg  = (
                    f"✅ *Receipts*\n"
                    f"✅ Success: {data.get('successful', 0)}\n"
                    f"💰 Total: ${data.get('total_amount', 0):.2f}"
                )
                await query.edit_message_text(msg, parse_mode="Markdown")
            else:
                await query.edit_message_text(f"❌ Error: {result.get('error', 'Unknown')}")
        except Exception as e:
            await query.edit_message_text(f"❌ Error: {e}")

    async def _cb_expense_summary(self, query):
        await query.edit_message_text("📊 Getting expense summary…")
        try:
            if not self.master_agent.expenses_agent:
                await query.edit_message_text("❌ Expenses agent not available")
                return
            summary = self.master_agent.expenses_agent.get_expense_summary()
            if summary.get("status") == "success":
                msg = (
                    f"📊 *Expenses*\n"
                    f"💰 Total: ${summary.get('total_expenses', 0):.2f}\n"
                    f"📝 Count: {summary.get('transaction_count', 0)}"
                )
                await query.edit_message_text(msg, parse_mode="Markdown")
            else:
                await query.edit_message_text(f"📊 {summary.get('message', 'No data')}")
        except Exception as e:
            await query.edit_message_text(f"❌ Error: {e}")

    async def _cb_process_credit_cards(self, query):
        await query.edit_message_text("💳 Processing credit cards…")
        try:
            if not self.master_agent.credit_card_agent:
                await query.edit_message_text("❌ Credit card agent not available")
                return
            result = self.master_agent.credit_card_agent.process_statements()
            if result.get("status") == "success":
                msg = (
                    f"✅ *Credit Cards*\n"
                    f"💳 Transactions: {result.get('new_transactions', 0)}\n"
                    f"💰 Total: ${result.get('total_spent_cad', 0):.2f}"
                )
                await query.edit_message_text(msg, parse_mode="Markdown")
            else:
                await query.edit_message_text(f"❌ {result.get('message', 'Unknown error')}")
        except Exception as e:
            await query.edit_message_text(f"❌ Error: {e}")

    async def _cb_credit_summary(self, query):
        await query.edit_message_text("📊 Getting credit summary…")
        try:
            if not self.master_agent.credit_card_agent:
                await query.edit_message_text("❌ Credit card agent not available")
                return
            from credit_cards import CreditCardSummary
            now      = datetime.now()
            agent    = self.master_agent.credit_card_agent
            summary  = agent.get_summary_up_to_date(now.year, now.month)
            formatter = CreditCardSummary(agent.output_dir)
            msg      = formatter.format_for_telegram(summary)
            await query.edit_message_text(msg, parse_mode="Markdown")
        except Exception as e:
            logger.error(f"Credit summary callback error: {e}")
            await query.edit_message_text(f"❌ Error: {e}")

    # credit_categories is now folded into credit_summary — button retained for
    # backward compat but routes to the same full summary.
    async def _cb_credit_categories(self, query):
        await self._cb_credit_summary(query)

    async def _cb_scheduler_status(self, query):
        status = self.master_agent.get_scheduler_status()
        msg    = f"⏰ *Scheduler*\nRunning: {'✅' if status['running'] else '❌'}\n\n"
        for task in status["tasks"]:
            msg += f"• {task['name']}: {task['interval_minutes']}min {'✅' if task['enabled'] else '❌'}\n"
        await query.edit_message_text(msg, parse_mode="Markdown")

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
            await update.message.reply_text(msg, parse_mode="Markdown")
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {e}")

    async def gmail_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.message.reply_text("📧 Processing all Gmail accounts…")
        try:
            msg = await self._run_gmail()
            await update.message.reply_text(msg, parse_mode="Markdown")
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {e}")

    async def process_notes_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.message.reply_text("📝 Processing notes…")
        try:
            result = self.master_agent.execute("process_notes")
            msg = "✅ Notes complete" if result.get("success") else f"❌ {result.get('error')}"
            await update.message.reply_text(msg)
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {e}")

    async def process_receipts_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.message.reply_text("🧾 Processing receipts…")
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
        await update.message.reply_text("📊 Getting expense summary…")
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
        await update.message.reply_text("💳 Processing credit cards…")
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
        await update.message.reply_text("📊 Getting credit summary…")
        try:
            if not self.master_agent.credit_card_agent:
                await update.message.reply_text("❌ Credit card agent not available")
                return
            from credit_cards import CreditCardSummary
            now       = datetime.now()
            agent     = self.master_agent.credit_card_agent
            summary   = agent.get_summary_up_to_date(now.year, now.month)
            formatter = CreditCardSummary(agent.output_dir)
            msg       = formatter.format_for_telegram(summary)
            await update.message.reply_text(msg, parse_mode="Markdown")
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {e}")

    # /credit_categories now shows the full summary (categories, merchants, months).
    async def credit_categories_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await self.credit_summary_command(update, context)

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
    # Start
    # ------------------------------------------------------------------

    def start(self):
        logger.info("Starting Telegram bot…")
        self.application.run_polling(
            allowed_updates=Update.ALL_TYPES,
            poll_interval=2.0,
            timeout=10,
        )


__all__ = ["TelegramAgent"]
