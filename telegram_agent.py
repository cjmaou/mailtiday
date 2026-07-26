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
        # Track background tasks firmly to prevent silent garbage collection mid-execution
        self._background_tasks = set()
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

    def _truncate(self, text: str, length: int) -> str:
        text = text or ""
        return text if len(text) <= length else text[:length - 1].rstrip() + "…"

    def _build_audio_summary_text(self, scanned: int, receipts_saved: int, expenses_total: float,
                                   processed_emails: list, max_items: int = 10) -> str:
        """Builds the plain-text script for the TTS voice note - same who/what/why
        details as the Telegram text report, just phrased for speech instead of
        Markdown. Capped at max_items so the voice note doesn't run too long."""
        parts = [
            f"Mail check complete. {scanned} emails scanned, "
            f"{receipts_saved} receipts saved, total expenses {expenses_total:.2f} dollars."
        ]

        if not processed_emails:
            return " ".join(parts)

        parts.append("Here are the details.")
        for item in processed_emails[:max_items]:
            sender = self._truncate(item.get("sender") or "an unknown sender", 40)
            subject = self._truncate(item.get("subject") or "no subject", 60)
            category = item.get("category", "uncategorized")
            action = (item.get("action") or "read").lower()
            amount = item.get("amount", 0.0) or 0.0
            vendor = item.get("vendor", "")

            if amount and amount > 0:
                detail = f"a {category} expense of {amount:.2f} dollars from {vendor or sender} was saved"
            elif action == "keep":
                detail = "flagged for your review, it needs action"
            else:
                detail = f"classified as {category} and marked as read"

            parts.append(f"From {sender}, subject: {subject}. {detail}.")

        remaining = len(processed_emails) - max_items
        if remaining > 0:
            parts.append(f"And {remaining} more emails were processed.")

        return " ".join(parts)

    def _build_email_detail_report(self, processed_emails: list, max_chars_per_message: int = 3500) -> list:
        """Builds a human-readable, chunked breakdown of who each email was from,
        what was done with it, and why - so /check_email is actionable, not just a count.
        Returns a list of pre-formatted message strings (chunked to respect Telegram limits)."""
        if not processed_emails:
            return ["📭 *No new emails matched during this sweep.*"]

        entries = []
        for idx, item in enumerate(processed_emails, start=1):
            sender = self._escape_markdown(self._truncate(item.get("sender", "Unknown Sender"), 40))
            subject = self._escape_markdown(self._truncate(item.get("subject", "No Subject"), 60))
            account = self._escape_markdown(item.get("account", ""))
            category = self._escape_markdown(item.get("category", "UNCLASSIFIED"))
            action = self._escape_markdown(item.get("action", "READ"))
            reason = self._escape_markdown(self._truncate(item.get("reason", "No reason provided."), 100))
            todo = self._escape_markdown(item.get("todo", ""))

            account_suffix = f" \\({account}\\)" if account else ""
            entry = (
                f"*{idx}\\.* 👤 {sender}{account_suffix}\n"
                f"   ✉️ {subject}\n"
                f"   🏷 {category} → {action}\n"
                f"   💬 {reason}\n"
                f"   {todo}\n"
            )
            entries.append(entry)

        chunks = []
        current = "📧 *Email Details:*\n"
        for entry in entries:
            if len(current) + len(entry) > max_chars_per_message:
                chunks.append(current)
                current = ""
            current += entry
        if current.strip():
            chunks.append(current)
        return chunks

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
            "🔹 /check\\_email — Sweep mailbox & process items\n"
            "🔹 /monthly\\_expenses — View 3-month expense reports\n"
            "🔹 /yearly\\_expenses — View current year summary\n\n"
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
                "❓ *Unknown instruction.*\nUse quick links: /check\\_email, /monthly\\_expenses, or /yearly\\_expenses"
            )

    async def check_email_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
            """Dispatcher: Instantly acknowledges the request and spins off a background task thread."""
            if not self._is_authorized(update):
                return

            await self._safe_send_message(update, "🔎 *Initiating fresh Gmail mailbox sweep scan in background...*")
            
            manager = self.gmail_manager or getattr(self.master_agent, 'gmail_manager', None)
            if not manager:
                await self._safe_send_message(update, "❌ *Error*: Gmail account engine manager unavailable.")
                return

            # Fire and forget the heavy scanning job as an independent task
            task = asyncio.create_task(self._run_background_email_sweep(update, manager))
            
            # Keep a strong reference to prevent garbage collection mid-run
            self._background_tasks.add(task)
            task.add_done_callback(self._background_tasks.discard)

    async def _run_background_email_sweep(self, update: Update, manager):
        """Worker: Handles the execution regardless of time constraints, reporting back when finished."""
        try:
            # Shift the heavy synchronous execution safely out of the async thread loop
            result = await asyncio.to_thread(manager.process_all, 50)
            
            scanned = result.get('scanned', 0)
            receipts_saved = result.get('receipts_saved', 0)
            expenses_total = result.get('expenses_total', 0.0)
            processed_emails = result.get('processed_emails', [])

            summary = (
                f"✅ *Mail Check Complete!*\n\n"
                f"• Emails Scanned: `{scanned}`\n"
                f"• Receipts Saved: `{receipts_saved}`\n"
                f"• Expenses Added: `${expenses_total:.2f}`\n"
            )
            await self._safe_send_message(update, summary)

            # Send the detailed per-email breakdown (who / why / what) as follow-up messages
            for chunk in self._build_email_detail_report(processed_emails):
                await self._safe_send_message(update, chunk)

            await self._safe_send_message(
                update,
                "Quick Shortcuts: /check\\_email | /monthly\\_expenses | /yearly\\_expenses"
            )

            # ─── 🔊 AUDIO VOICE NOTIFICATION CAPABILITY OVERLAY ───
            try:
                from gtts import gTTS
                
                audio_text = self._build_audio_summary_text(scanned, receipts_saved, expenses_total, processed_emails)
                
                audio_dir = self.settings.cache_dir
                audio_dir.mkdir(parents=True, exist_ok=True)
                audio_path = audio_dir / "email_summary.mp3"
                
                tts = gTTS(text=audio_text, lang='en', slow=False)
                tts.save(str(audio_path))

                if audio_path.exists() and update.message:
                    with open(audio_path, 'rb') as audio_file:
                        await update.message.reply_voice(
                            voice=audio_file,
                            caption="🔊 Audio Scan Summary Report"
                        )
                    import os
                    os.remove(audio_path)
            except Exception as audio_err:
                logger.debug(f"Audio voice generation summary skipped: {audio_err}")

        except Exception as e:
            logger.error(f"Telegram background manual scan execution crashed: {e}")
            await self._safe_send_message(update, f"❌ *Processing Fault*: `{self._escape_markdown(str(e))}`")




    async def monthly_expenses_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        try:
            receipts_path = getattr(self.settings, "receipts_dir", None)
            summary_data = build_summary(receipts_path)
            markdown_report = format_for_telegram(summary_data, months=3)
            
            # Append navigation shortcut links to text payload responses with escaped markdown underscores
            markdown_report += "\n\nQuick Shortcuts: /check\\_email | /monthly\\_expenses | /yearly\\_expenses"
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
                    "📊 *Yearly Expense Summary*\n\nNo receipt records discovered.\n\nQuick Shortcuts: /check\\_email"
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

            lines.append("\nQuick Shortcuts: /check\\_email | /monthly\\_expenses | /yearly\\_expenses")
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
        """Asynchronous poller entry point built to function cleanly in explicit thread event loops.

        🐛 FIX: previously, any exception other than CancelledError (e.g. a
        transient "Timed out" while connecting during initialize()/
        start_polling()) would run the finally-block cleanup and then
        propagate straight out of this coroutine. Since whatever thread in
        main.py calls this has no retry/supervisor logic of its own, that
        silently killed the Telegram bot for the rest of the process's
        life - IMAP kept running in its own self-healing loop, but Telegram
        never came back until a full manual restart. This now retries with
        backoff, rebuilding a fresh Application each time, instead of
        letting a single transient error be permanent.
        """
        retry_delay = 5
        max_retry_delay = 60

        while True:
            logger.info("🚀 Starting Telegram bot internal lifecycle frameworks...")
            try:
                await self.application.initialize()
                await self.application.start()

                # Start looking for updates via polling
                await self.application.updater.start_polling(
                    allowed_updates=Update.ALL_TYPES,
                    drop_pending_updates=True,
                    poll_interval=1.0,
                    timeout=30,
                )

                # Successfully up and polling - reset backoff for next time
                retry_delay = 5

                # Keep alive asynchronously while main architecture executes
                await asyncio.Event().wait()

            except asyncio.CancelledError:
                logger.info("🛑 Telegram bot task cancelled")
                raise

            except Exception as e:
                logger.error(f"⚠️ Telegram bot crashed ({e}); will rebuild and retry in {retry_delay}s...", exc_info=True)

            finally:
                logger.info("🛑 Stopping Telegram bot internal lifecycle frameworks...")
                try:
                    if self.application.updater:
                        await self.application.updater.stop()
                except Exception as e:
                    logger.warning(f"Updater stop warning: {e}")

                try:
                    await self.application.stop()
                except Exception as e:
                    logger.warning(f"Application stop warning: {e}")

                try:
                    await self.application.shutdown()
                except Exception as e:
                    logger.warning(f"Application shutdown warning: {e}")

                logger.info("✅ Telegram bot shutdown complete")

            # Only reached after a non-cancellation crash: back off, rebuild
            # a fresh Application/handlers (the old one may be in a broken
            # state after a failed initialize/start), and try again.
            await asyncio.sleep(retry_delay)
            retry_delay = min(retry_delay * 2, max_retry_delay)
            self._setup_application()


__all__ = ["TelegramAgent"]