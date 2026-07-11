# telegram_agent.py

import logging
import asyncio
from datetime import datetime
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

from gmail.expense_summary import build_summary, format_for_telegram

logger = logging.getLogger(__name__)


class TelegramAgent:
    """Telegram bot agent for receiving commands and sending results."""

    def __init__(self, settings, master_agent):
        self.settings = settings
        self.master_agent = master_agent
        self.gmail_manager = getattr(master_agent, 'gmail_manager', None)
        self.application = None
        self._setup_application()
        logger.info("TelegramAgent initialized successfully")

    def _setup_application(self):
        """Setup the application with configurations."""
        builder = Application.builder().token(self.settings.telegram_token)
        builder.connect_timeout(30.0)
        builder.read_timeout(30.0)
        builder.write_timeout(30.0)
        builder.pool_timeout(30.0)
        
        self.application = builder.build()
        self.setup_handlers()
        self.application.add_error_handler(self.error_handler)

    def setup_handlers(self):
        """Register conversation command routes."""
        self.application.add_handler(CommandHandler("start", self.start_command))
        self.application.add_handler(CommandHandler("help", self.start_command))
        
        # Text Command Bindings (handles text queries without a leading slash directly)
        self.application.add_handler(MessageHandler(
            filters.TEXT & (~filters.COMMAND), 
            self.handle_natural_text_commands
        ))

    def _is_authorized(self, update: Update) -> bool:
        """Enforce strict user matching using TELEGRAM_USER_ID configuration."""
        if not self.settings.telegram_user_id:
            return True
        
        user_id = str(update.effective_user.id)
        config_id = str(self.settings.telegram_user_id).strip()
        return user_id == config_id

    async def _safe_send_message(self, update: Update, text: str) -> bool:
        try:
            if update.message:
                await update.message.reply_text(text, parse_mode="Markdown")
                return True
        except Exception as e:
            logger.error(f"Failed to transmit Telegram message packet: {e}")
        return False

    async def start_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return

        welcome = (
            "🤖 *Gmail Agent Dashboard Started*\n\n"
            "Send one of these text commands directly:\n"
            "🔹 `check email`\n"
            "🔹 `check monthly expenses`\n"
            "🔹 `check yearly expense`"
        )
        await self._safe_send_message(update, welcome)

    async def handle_natural_text_commands(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Routes regular chat expressions matching your exact requirements."""
        if not self._is_authorized(update):
            return
            
        text = update.message.text.lower().strip().replace("  ", " ")
        if text == "check email":
            await self.check_email_command(update, context)
        elif text == "check monthly expenses":
            await self.monthly_expenses_command(update, context)
        elif text == "check yearly expense":
            await self.yearly_expenses_command(update, context)
        else:
            await self._safe_send_message(update, "❓ *Unknown instruction.* Try typing `check email` or `check monthly expenses`.")

    async def check_email_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await self._safe_send_message(update, "🔎 *Initiating fresh Gmail mailbox sweep scan...*")
        manager = self.gmail_manager or getattr(self.master_agent, 'gmail_manager', None)
        if not manager:
            await self._safe_send_message(update, "❌ *Error*: Gmail account engine manager unavailable.")
            return

        try:
            result = await asyncio.to_thread(manager.process_all, 50)
            summary = (
                f"✅ *Mail Check Complete!*\n\n"
                f"• Emails Scanned: `{result.get('scanned', 0)}`\n"
                f"• Receipts Saved: `{result.get('receipts_saved', 0)}`\n"
                f"• Expenses Added: `${result.get('expenses_total', 0.0):.2f}`"
            )
            await self._safe_send_message(update, summary)
        except Exception as e:
            logger.error(f"Telegram manual scan execution crashed: {e}")
            await self._safe_send_message(update, f"❌ *Processing Fault*: `{e}`")

    async def monthly_expenses_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        try:
            # ✅ Extracted receipts_dir path string from settings instead of passing entire Settings object
            receipts_path = getattr(self.settings, "receipts_dir", None)
            summary_data = build_summary(receipts_path)
            markdown_report = format_for_telegram(summary_data, months=3)
            await self._safe_send_message(update, markdown_report)
        except Exception as e:
            logger.error(f"Failed compiling monthly breakdown: {e}", exc_info=True)
            await self._safe_send_message(update, f"❌ *Summary Error*: `{e}`")

    async def yearly_expenses_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        try:
            # ✅ Extracted receipts_dir path string from settings instead of passing entire Settings object
            receipts_path = getattr(self.settings, "receipts_dir", None)
            summary_data = build_summary(receipts_path)
            if summary_data["receipt_count"] == 0:
                await self._safe_send_message(update, "📊 *Yearly Expense Summary*\n\nNo receipt records discovered.")
                return

            current_year = str(datetime.now().year)
            yearly_total = 0.0
            category_breakdown = {}

            for month_str, cats in summary_data.get("by_month_category", {}).items():
                if month_str.startswith(current_year):
                    for cat, amt in cats.items():
                        category_breakdown[cat] = category_breakdown.get(cat, 0.0) + amt
                        yearly_total += amt

            lines = [
                f"📊 *Yearly Financial Summary ({current_year})*",
                f"💰 Total Expensed: `${yearly_total:.2f}`\n",
                "*Spending by Category:*"
            ]
            for cat, amt in sorted(category_breakdown.items(), key=lambda x: -x[1]):
                lines.append(f"  • {cat}: `${amt:.2f}`")

            await self._safe_send_message(update, "\n".join(lines))
        except Exception as e:
            logger.error(f"Failed compiling yearly breakdown: {e}", exc_info=True)
            await self._safe_send_message(update, f"❌ *Summary Error*: `{e}`")

    async def error_handler(self, update: object, context: ContextTypes.DEFAULT_TYPE):
        logger.error(f"Telegram context framework update error: {context.error}")

    async def start(self):
        """Asynchronous poller entry point built to function cleanly in explicit thread event loops."""
        logger.info("🚀 Starting Telegram bot internal lifecycle frameworks...")
        await self.application.initialize()
        await self.application.start()
        
        # Start looking for updates via polling
        await self.application.updater.start_polling(
            allowed_updates=Update.ALL_TYPES,
            drop_pending_updates=True
        )
        
        # Keep alive asynchronously while main architecture executes
        while True:
            await asyncio.sleep(3600)


__all__ = ["TelegramAgent"]