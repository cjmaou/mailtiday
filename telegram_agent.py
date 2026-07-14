# telegram_agent.py

import logging
import asyncio
import os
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
        # ✅ By default PTB processes updates strictly one at a time - the next
        # queued update isn't dispatched until the current handler coroutine
        # fully returns. If one handler ever hangs (e.g. a downstream call
        # that gets stuck), every other command - even from other chats -
        # freezes indefinitely with it. Concurrent processing means a stuck
        # handler only affects itself.
        builder.concurrent_updates(True)
        
        self.application = builder.build()
        self.setup_handlers()
        self.application.add_error_handler(self.error_handler)

    def setup_handlers(self):
        """Register conversation command routes."""
        self.application.add_handler(CommandHandler("start", self.start_command))
        self.application.add_handler(CommandHandler("help", self.start_command))
        
        # Clickable Explicit Slash Commands
        self.application.add_handler(CommandHandler("check_email", self.check_email_command))
        self.application.add_handler(CommandHandler("monthly_expenses", self.monthly_expenses_command))
        self.application.add_handler(CommandHandler("yearly_expenses", self.yearly_expenses_command))
        
        # Text Command Bindings (handles natural text queries backward-compatibility)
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

    def _escape_markdown(self, text: str) -> str:
        """Helper to escape standalone markdown symbols that break the Telegram entity parser."""
        if not text:
            return ""
        # Escape characters that have special meaning outside of planned bold/code blocks
        for char in ['_', '*', '[', ']', '(', ')', '~', '`', '>', '#', '+', '-', '=', '|', '{', '}', '.', '!']:
            text = text.replace(char, f"\\{char}")
        return text

    async def _safe_send_message(self, update: Update, text: str, parse_mode: str = "Markdown") -> bool:
        try:
            if update.message:
                await update.message.reply_text(text, parse_mode=parse_mode)
                return True
        except Exception as e:
            logger.error(f"Failed to transmit Telegram message packet: {e}")
            # Fallback execution: Try transmitting as unformatted plain text to preserve system operations
            try:
                clean_text = text.replace("*", "").replace("`", "").replace("_", "")
                await update.message.reply_text(clean_text, parse_mode=None)
                return True
            except Exception as fallback_err:
                logger.error(f"Telegram critical transport failure: {fallback_err}")
        return False

    async def start_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return

        welcome = (
            "🤖 *Gmail Agent Dashboard Started*\n\n"
            "Tap any quick action command below directly:\n"
            "🔹 /check\_email — Sweep mailbox & process items\n"
            "🔹 /monthly\_expenses — View 3-month expense reports\n"
            "🔹 /yearly\_expenses — View current year summary\n\n"
            "💡 _You can also still type 'check email' naturally if preferred._"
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
            await self._safe_send_message(
                update, 
                "❓ *Unknown instruction.*\nUse quick links: /check\_email, /monthly\_expenses, or /yearly\_expenses"
            )

    async def check_email_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await self._safe_send_message(update, "🔎 *Initiating fresh Gmail mailbox sweep scan...*")
        manager = self.gmail_manager or getattr(self.master_agent, 'gmail_manager', None)
        if not manager:
            await self._safe_send_message(update, "❌ *Error*: Gmail account engine manager unavailable.")
            return

        try:
            # ✅ Defense-in-depth: even with the underlying IMAP client's
            # locking fixed, bound this call so a future/unforeseen hang
            # anywhere downstream fails loudly after a few minutes instead of
            # leaving this handler coroutine stuck forever.
            result = await asyncio.wait_for(
                asyncio.to_thread(manager.process_all, 50),
                timeout=180.0,
            )
            
            scanned = result.get('scanned', 0)
            receipts_saved = result.get('receipts_saved', 0)
            expenses_total = result.get('expenses_total', 0.0)

            summary = (
                f"✅ *Mail Check Complete!*\n\n"
                f"• Emails Scanned: `{scanned}`\n"
                f"• Receipts Saved: `{receipts_saved}`\n"
                f"• Expenses Added: `${expenses_total:.2f}`\n\n"
                f"Quick Shortcuts: /check\_email | /monthly\_expenses | /yearly\_expenses"
            )
            await self._safe_send_message(update, summary)

            # ─── 🔊 GENERATE AUDIO REPORT OVERLAY ───
            try:
                from gtts import gTTS
                
                # Compose audio summary transcript text
                audio_text = f"Mail check complete. Scanned {scanned} emails. Saved {receipts_saved} receipts. Total expenses added: {int(expenses_total)} dollars."
                
                # Build audio file inside project cache folder
                audio_dir = self.settings.cache_dir
                audio_dir.mkdir(parents=True, exist_ok=True)
                audio_path = audio_dir / "email_summary.mp3"
                
                tts = gTTS(text=audio_text, lang='en', slow=False)
                tts.save(str(audio_path))

                # Broadcast audio packet to user telegram channel
                if audio_path.exists() and update.message:
                    with open(audio_path, 'rb') as audio_file:
                        await update.message.reply_voice(
                            voice=audio_file,
                            caption="🔊 Audio Scan Summary Report"
                        )
                    os.remove(audio_path) # Clean file buffer from storage cache
            except ImportError:
                logger.warning("⚠️ gTTS not installed. Run `pip install gTTS` to enable voice summaries.")
            except Exception as audio_err:
                logger.error(f"Failed to generate/transmit audio voice file: {audio_err}")

        except asyncio.TimeoutError:
            logger.error("Telegram manual scan timed out after 180s - a downstream call is likely stuck")
            await self._safe_send_message(
                update,
                "⏱️ *Timed out* after 3 minutes waiting on the mailbox sweep. "
                "This usually means an account connection got stuck - try `/check\\_email` "
                "again in a moment, or check the server logs if it keeps happening."
            )
        except Exception as e:
            logger.error(f"Telegram manual scan execution crashed: {e}")
            await self._safe_send_message(update, f"❌ *Processing Fault*: `{self._escape_markdown(str(e))}`")

    async def monthly_expenses_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        try:
            receipts_path = getattr(self.settings, "receipts_dir", None)
            summary_data = build_summary(receipts_path)
            markdown_report = format_for_telegram(summary_data, months=3)
            
            # Append navigation shortcut links to text payload responses with escaped markdown underscores
            markdown_report += "\n\nQuick Shortcuts: /check\_email | /monthly\_expenses | /yearly\_expenses"
            await self._safe_send_message(update, markdown_report)
        except Exception as e:
            logger.error(f"Failed compiling monthly breakdown: {e}", exc_info=True)
            await self._safe_send_message(update, f"❌ *Summary Error*: `{self._escape_markdown(str(e))}`")

    async def yearly_expenses_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        try:
            receipts_path = getattr(self.settings, "receipts_dir", None)
            summary_data = build_summary(receipts_path)
            if summary_data["receipt_count"] == 0:
                await self._safe_send_message(
                    update, 
                    "📊 *Yearly Expense Summary*\n\nNo receipt records discovered.\n\nQuick Shortcuts: /check\_email"
                )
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
                escaped_cat = self._escape_markdown(str(cat))
                lines.append(f"  • {escaped_cat}: `${amt:.2f}`")

            lines.append("\nQuick Shortcuts: /check\_email | /monthly\_expenses | /yearly\_expenses")
            await self._safe_send_message(update, "\n".join(lines))
        except Exception as e:
            logger.error(f"Failed compiling yearly breakdown: {e}", exc_info=True)
            await self._safe_send_message(update, f"❌ *Summary Error*: `{self._escape_markdown(str(e))}`")

    async def error_handler(self, update: object, context: ContextTypes.DEFAULT_TYPE):
            """Globally intercept errors happening inside the PTB framework."""
            from telegram.error import NetworkError
            
            err = context.error
            err_msg = str(err)
            
            # Suppress long stack traces for normal cloud edge/gateway dropouts
            if isinstance(err, NetworkError) or "Bad Gateway" in err_msg or "ReadError" in err_msg:
                logger.warning(f"📡 Telegram Network Warning (Cloud Drop): {err_msg}")
            else:
                # Keep full logs for actual code errors or parsing crashes
                logger.error(f"Telegram context framework update error: {err}", exc_info=err)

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