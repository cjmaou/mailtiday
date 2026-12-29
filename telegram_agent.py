# telegram_agent.py

import logging
import asyncio
import os
import re
from datetime import datetime, time, timedelta
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import BadRequest
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes

from gmail.expense_summary import build_summary, format_for_telegram
from gmail.review_queue import ReviewQueue, _resolve_action_for_category
from learning.user_rule_store import get_user_rule_store
from utils.license import get_license, upgrade_text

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
        # Guards against overlapping manual mailbox scans (concurrent_updates is on)
        self._sweep_running = False
        # Track message IDs for cleanup
        self._message_ids = set()
        logger.debug("TelegramAgent initialized successfully")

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
        self.application.add_handler(CommandHandler(
            ["reprocess_24h", "check_email", "checkemail", "check"], self.check_email_command,
        ))
        self.application.add_handler(CommandHandler("today", self.today_command))
        self.application.add_handler(CommandHandler("monthly_expenses", self.monthly_expenses_command))
        self.application.add_handler(CommandHandler("yearly_expenses", self.yearly_expenses_command))
        self.application.add_handler(CommandHandler("review", self.review_command))
        self.application.add_handler(CommandHandler("recent", self.recent_command))
        self.application.add_handler(CommandHandler("clear_chat", self.clear_chat_command))
        self.application.add_handler(CallbackQueryHandler(self.handle_review_callback, pattern=r"^rv\|"))
        
        # Text Command Bindings (handles natural text queries backward-compatibility)
        self.application.add_handler(MessageHandler(
            filters.TEXT & (~filters.COMMAND), 
            self.handle_natural_text_commands
        ))
        
        # Register commands with Telegram so they appear in the UI
        self.application.post_init = self._setup_telegram_commands

    async def _setup_telegram_commands(self, application):
        """Register bot commands with Telegram for UI display."""
        from telegram import BotCommand
        commands = [
            BotCommand("start", "Start the bot and show help"),
            BotCommand("reprocess_24h", "Reprocess Inbox mail received in the last 24 hours"),
            BotCommand("today", "Today's processed emails and agent status"),
            BotCommand("monthly_expenses", "View 3-month expense reports"),
            BotCommand("yearly_expenses", "View current year summary"),
            BotCommand("review", "Review flagged emails [page]"),
            BotCommand("recent", "Browse last processed emails [n]"),
            BotCommand("clear_chat", "Clear bot messages from this chat"),
        ]
        await application.bot.set_my_commands(commands)

    def _is_authorized(self, update: Update) -> bool:
        """Enforce strict user matching using TELEGRAM_USER_ID configuration."""
        if not self.settings.telegram_user_id:
            return True
        
        user_id = str(update.effective_user.id)
        config_id = str(self.settings.telegram_user_id).strip()
        return user_id == config_id

    def _escape_markdown(self, text: str) -> str:
        """Escape text for Telegram's legacy parse_mode="Markdown".

        Legacy Markdown only recognises _ * ` [ as special (and only those can be
        backslash-escaped). Escaping anything else (. - ( ) | ! ...) would show up
        as literal backslashes in the message."""
        if not text:
            return ""
        for char in ['_', '*', '`', '[']:
            text = text.replace(char, f"\\{char}")
        return text

    @staticmethod
    def _code_safe(text: str, length: int = 300) -> str:
        """Text for use inside a `code span` (no escaping allowed there)."""
        text = (text or "").replace("`", "'")
        return text if len(text) <= length else text[:length - 1] + "…"

    @staticmethod
    def _to_plain_text(text: str) -> str:
        """Strip legacy-Markdown markers but keep literal (escaped) _ * ` [ characters."""
        stash = {"_": "\x00u", "*": "\x00s", "`": "\x00b", "[": "\x00l"}
        text = re.sub(r"\\([_*`\[])", lambda m: stash[m.group(1)], text)
        text = text.replace("*", "").replace("`", "").replace("_", "")
        for char, token in stash.items():
            text = text.replace(token, char)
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

            if item.get("receipt_saved") is True and amount and amount > 0:
                detail = f"a {category} expense of {amount:.2f} dollars from {vendor or sender} was saved"
            elif action == "generate":
                detail = "receipt saving was not confirmed; please review the email"
            elif action == "keep":
                detail = "flagged for your review, it needs action"
            elif item.get("marked_read") is True:
                detail = f"classified as {category} and marked as read"
            else:
                detail = f"classified as {category}; read status was not confirmed"

            parts.append(f"From {sender}, subject: {subject}. {detail}.")

        remaining = len(processed_emails) - max_items
        if remaining > 0:
            parts.append(f"And {remaining} more emails were processed.")

        return " ".join(parts)

    def _build_email_detail_report(self, processed_emails: list, max_chars_per_message: int = 3500) -> list:
        """Builds a human-readable, chunked breakdown of who each email was from,
        what was done with it, and why - so recent reprocessing is actionable, not just a count.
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

            account_suffix = f" ({account})" if account else ""
            received = item.get("received", "")
            lines = [
                f"*{idx}.* 👤 {sender}{account_suffix}",
                f"   ✉️ {subject}",
                *([f"   🕒 {received}"] if received else []),
                f"   🏷 {category} → {action}",
                f"   💬 {reason}",
            ]
            if todo:
                lines.append(f"   {todo}")
            entry = "\n".join(lines) + "\n"
            entries.append(entry)

        chunks = []
        current = "📧 *Email Details:*\n"
        for entry in entries:
            if len((current + entry).encode("utf-16-le")) // 2 > max_chars_per_message:
                chunks.append(current)
                current = ""
            current += entry
        if current.strip():
            chunks.append(current)
        return chunks

    async def _safe_send_message(self, update: Update, text: str, parse_mode: str = "Markdown") -> bool:
        try:
            if update.message:
                msg = await update.message.reply_text(text, parse_mode=parse_mode)
                self._message_ids.add(msg.message_id)
                return True
        except Exception as e:
            logger.error(f"Failed to transmit Telegram message packet: {e}")
            # Fallback execution: Try transmitting as unformatted plain text to preserve system operations
            try:
                clean_text = self._to_plain_text(text)
                msg = await update.message.reply_text(clean_text, parse_mode=None)
                self._message_ids.add(msg.message_id)
                return True
            except Exception as fallback_err:
                logger.error(f"Telegram critical transport failure: {fallback_err}")
        return False

    async def start_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return

        welcome = (
            "🤖 *MailTiday Dashboard Started*\n\n"
            "Tap any quick action command below directly:\n"
            "🔹 /reprocess\\_24h — Reprocess Inbox mail received in the last 24 hours\n"
            "🔹 /today — Today's processed emails and agent status\n"
            "🔹 /monthly\\_expenses — View 3-month expense reports\n"
            "🔹 /yearly\\_expenses — View current year summary\n"
            "🔹 /review — Verify category & fix flagged emails\n"
            "🔹 /recent [n] — Browse the last processed emails (any action) and fix a category\n\n"
            "🔹 /clear\\_chat — Clear bot messages from this session\n\n"
            "💡 _Reports are on demand; automatic scans do not send Telegram updates._"
        )
        await self._safe_send_message(update, welcome)

    async def handle_natural_text_commands(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Routes regular chat expressions matching your exact requirements."""
        if not self._is_authorized(update):
            return
            
        text = update.message.text.lower().strip().replace("  ", " ")
        if text in ("check email", "reprocess last 24 hours", "repeat last 24 hours"):
            await self.check_email_command(update, context)
        elif text in ("today", "today's emails", "todays emails"):
            await self.today_command(update, context)
        elif text == "check monthly expenses":
            await self.monthly_expenses_command(update, context)
        elif text == "check yearly expense":
            await self.yearly_expenses_command(update, context)
        else:
            await self._safe_send_message(
                update, 
                "❓ *Unknown instruction.*\nUse quick links: /reprocess\\_24h, /monthly\\_expenses, or /yearly\\_expenses"
            )

    async def today_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Pull today's decision log and latest agent scan without starting a scan."""
        configured_id = str(self.settings.telegram_user_id or "").strip()
        if not configured_id:
            await self._safe_send_message(update, "Today's report requires TELEGRAM_USER_ID to be configured.",
                                          parse_mode=None)
            return
        user = update.effective_user
        chat = update.effective_chat
        if user is None or str(user.id) != configured_id:
            return
        if chat is None or chat.type != "private" or chat.id != user.id:
            await self._safe_send_message(update, "Today's report is available only in a private chat.",
                                          parse_mode=None)
            return

        today = datetime.now().date()
        start = datetime.combine(today, time.min).timestamp()
        end = datetime.combine(today + timedelta(days=1), time.min).timestamp()
        rows = await asyncio.to_thread(ReviewQueue.list_processed_between, start, end)
        manager = self.gmail_manager or getattr(self.master_agent, "gmail_manager", None)
        status = manager.get_scan_status() if manager else None
        if status is None:
            status_text = "Agent unavailable"
        else:
            status_text = "Polling active" if status["polling"] else "Polling inactive"
            last_scan = status.get("last_scan")
            if last_scan:
                status_text += (f"\nLast scan: {last_scan['completed_at']} — "
                                f"{last_scan['status']} ({last_scan['scanned']} scanned)")
            else:
                status_text += "\nNo scan completed since startup"

        await self._safe_send_message(
            update,
            f"📅 *Processed today ({today.isoformat()}, local time):* {len(rows)} email(s)\n"
            f"🤖 *Agent update:* {self._escape_markdown(status_text)}\n"
            "This shows recorded decisions, not all mail received today. Use /reprocess\\_24h to reprocess recent Inbox mail.",
        )
        if rows:
            from utils.privacy import mask_email
            items = [{
                "sender": row.get("sender") or "Unknown Sender",
                "subject": row.get("subject") or "No Subject",
                "account": mask_email(row.get("account_email") or ""),
                "category": row.get("corrected_category") or row.get("primary_category") or "UNCLASSIFIED",
                "action": row.get("action") or "not recorded",
                "reason": row.get("reason") or "No reason recorded.",
                "todo": "Needs review" if row.get("status") == "pending" else "",
            } for row in rows]
            for chunk in self._build_email_detail_report(items):
                await self._safe_send_message(update, chunk)

    async def check_email_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Dispatcher: instantly acknowledges the request and spins off a background task."""
        if not self._is_authorized(update):
            return

        # Keep legacy command aliases; all now request explicit last-24-hour reprocessing.
        if update.message and update.message.text:
            cmd = update.message.text.split()[0].lstrip("/").split("@")[0].lower()
            args = [a.lower() for a in (context.args or [])]
            if cmd == "check" and args not in ([], ["email"]):
                await self._safe_send_message(update, "❓ Did you mean /reprocess\\_24h ?")
                return

        manager = self.gmail_manager or getattr(self.master_agent, 'gmail_manager', None)
        if not manager:
            await self._safe_send_message(update, "❌ *Error*: Gmail account engine manager unavailable.")
            return

        # Check-and-set with no await in between, so two quick taps can't both pass.
        if self._sweep_running:
            await self._safe_send_message(
                update, "⏳ *A mailbox scan is already running.* I'll send the report when it finishes."
            )
            return
        self._sweep_running = True

        try:
            await self._safe_send_message(
                update,
                "🔁 *Reprocessing Inbox mail received in the last 24 hours* (read and unread). "
                "This bypasses the processed-email tracker; existing saved receipts are not duplicated.",
            )
            reprocess_since = datetime.now().astimezone().timestamp() - 24 * 60 * 60
            task = asyncio.create_task(self._run_background_email_sweep(update, manager, reprocess_since))
        except Exception:
            self._sweep_running = False
            raise

        # Keep a strong reference to prevent garbage collection mid-run
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

    async def _run_background_email_sweep(
        self, update: Update, manager, reprocess_since: float | None = None,
    ):
        """Worker: runs the sweep regardless of duration, reporting back when finished."""
        try:
            # Heavy synchronous work runs off the event loop
            if reprocess_since is None:
                result = await asyncio.to_thread(manager.process_all, 50)
            else:
                result = await asyncio.to_thread(
                    manager.process_all, None, reprocess_since=reprocess_since,
                )
            if not isinstance(result, dict):
                raise RuntimeError(f"process_all returned {type(result).__name__}, expected a dict")

            scanned = result.get('scanned') or 0
            receipts_saved = result.get('receipts_saved') or 0
            expenses_total = result.get('expenses_total') or 0.0
            processed_emails = result.get('processed_emails') or []

            status = result.get('status', 'unknown')
            heading = "✅ *Recent Reprocessing Complete!*" if status == "success" else (
                f"⚠️ *Recent Reprocessing Status:* {self._escape_markdown(str(status))}"
            )
            summary = (
                f"{heading}\n\n"
                f"• Emails Scanned: `{scanned}`\n"
                f"• Receipts Saved: `{receipts_saved}`\n"
                f"• Expenses Added: `${expenses_total:.2f}`\n"
            )
            await self._safe_send_message(update, summary)

            # Per-email breakdown (who / what / why) as follow-up messages
            if processed_emails or status == "success":
                for chunk in self._build_email_detail_report(processed_emails):
                    await self._safe_send_message(update, chunk)

            await self._safe_send_message(
                update,
                "Quick Shortcuts: /reprocess\\_24h | /monthly\\_expenses | /yearly\\_expenses | /review"
            )

            await self._send_audio_summary(
                update,
                self._build_audio_summary_text(scanned, receipts_saved, expenses_total, processed_emails),
            )

        except Exception as e:
            logger.error(f"Telegram background manual scan execution crashed: {e}", exc_info=True)
            await self._safe_send_message(update, f"❌ *Processing Fault*: `{self._code_safe(str(e))}`")
        finally:
            self._sweep_running = False

    @staticmethod
    def _synthesize_speech(text: str, path) -> None:
        from gtts import gTTS
        gTTS(text=text, lang='en', slow=False).save(str(path))

    async def _send_audio_summary(self, update: Update, audio_text: str):
        """🔊 Optional voice note. gTTS makes a blocking network call, so it runs in a
        worker thread; a failure here must never affect the text report."""
        audio_path = None
        try:
            audio_dir = self.settings.cache_dir
            audio_dir.mkdir(parents=True, exist_ok=True)
            audio_path = audio_dir / f"email_summary_{update.update_id}.mp3"

            await asyncio.to_thread(self._synthesize_speech, audio_text, audio_path)

            if audio_path.exists() and update.message:
                with open(audio_path, 'rb') as audio_file:
                    await update.message.reply_voice(
                        voice=audio_file,
                        caption="🔊 Audio Scan Summary Report"
                    )
        except Exception as audio_err:
            logger.warning(f"Audio voice summary skipped: {audio_err}")
        finally:
            if audio_path is not None:
                try:
                    audio_path.unlink(missing_ok=True)
                except Exception:
                    pass

    # ─── REVIEW / CORRECTION WORKFLOW ───────────────────────────────────────
    _CALLBACK_LIMIT = 64  # Telegram's callback_data limit, in bytes

    def _review_item_keyboard(self, message_id: str, suggested: str = None, expense: bool = False) -> InlineKeyboardMarkup:
        buttons = []
        if suggested:
            data = f"rv|cat|{message_id}|{suggested}"
            if len(data.encode("utf-8")) <= self._CALLBACK_LIMIT:
                buttons.append([InlineKeyboardButton(f"🔄 Update to {suggested}", callback_data=data)])
        buttons.append([
            InlineKeyboardButton("✅ Correct", callback_data=f"rv|confirm|{message_id}"),
            InlineKeyboardButton("✏️ Change category", callback_data=f"rv|wrong|{message_id}"),
        ])
        if expense:
            buttons.append([InlineKeyboardButton("💳 Approve and save expense", callback_data=f"rv|expense|{message_id}")])
        return InlineKeyboardMarkup(buttons)

    def _category_names(self) -> list:
        """All names from the loaded policy; never offer a stale Python catalog."""
        try:
            from gmail.category_config import get_category_config
            names = sorted(str(n) for n in get_category_config().get_categories())
            if not names:
                raise ValueError("Category policy contains no categories")
            return names
        except Exception:
            logger.exception("Could not load category policy for review picker")
            raise

    @staticmethod
    def _group_categories(names: list) -> list:
        """Group sorted names by prefix (text before the first '_'). A prefix shared by 2+ names
        becomes a group; the rest are singletons shown directly. Returns entries in display order:
        ("grp", key, [name indexes]) or ("cat", name, [name index])."""
        by_prefix = {}
        for j, name in enumerate(names):
            by_prefix.setdefault(name.split("_", 1)[0] if "_" in name else name, []).append(j)
        entries = []
        for key in sorted(by_prefix):
            idxs = by_prefix[key]
            if len(idxs) >= 2:
                entries.append(("grp", key, idxs))
            else:
                entries.append(("cat", names[idxs[0]], idxs))
        return entries

    def _category_choice_keyboard(self, message_id: str, current: str = None,
                                  group: int = None) -> InlineKeyboardMarkup:
        """Two-level picker. Level 1 (group=None): groups + singleton categories, Back -> review card.
        Level 2 (group=<i>): that group's categories, Back -> level 1. callback_data uses compact
        indexes into the sorted category list ('rv|grp|<id>|<i>', 'rv|cat|<id>|<j>') to stay <= 64 bytes."""
        names = self._category_names()
        entries = self._group_categories(names)
        current = (current or "").strip().upper()
        mark = lambda name: f"● {name}" if name == current else name  # noqa: E731

        rows = []
        if group is None:
            row = []
            groups_seen = 0
            for kind, label, idxs in entries:
                if kind == "grp":
                    text = f"📂 {label} ({len(idxs)})"
                    if current and current in (names[j] for j in idxs):
                        text = "● " + text
                    data = f"rv|grp|{message_id}|{groups_seen}"
                    groups_seen += 1
                else:
                    text, data = mark(label), f"rv|cat|{message_id}|{idxs[0]}"
                row.append(InlineKeyboardButton(text, callback_data=data))
                if len(row) == 2:
                    rows.append(row)
                    row = []
            if row:
                rows.append(row)
            rows.append([InlineKeyboardButton("⬅ Back", callback_data=f"rv|back|{message_id}")])
        else:
            groups = [e for e in entries if e[0] == "grp"]
            idxs = groups[group][2] if 0 <= group < len(groups) else []
            ordered = sorted(idxs, key=lambda j: names[j] != current)  # current first, stable
            for j in ordered:
                rows.append([InlineKeyboardButton(mark(names[j]), callback_data=f"rv|cat|{message_id}|{j}")])
            rows.append([InlineKeyboardButton("⬅ Back to groups", callback_data=f"rv|wrong|{message_id}")])
        return InlineKeyboardMarkup(rows)

    def _resolve_picker_group(self, token: str):
        """'<i>' -> group index if valid else None."""
        if not token.isdigit():
            return None
        groups = [e for e in self._group_categories(self._category_names()) if e[0] == "grp"]
        return int(token) if int(token) < len(groups) else None

    def _resolve_picker_category(self, token: str):
        """Callback token -> category name. Digits = index into the sorted list (None if out of range);
        anything else is a literal name (the 'Update to X' suggestion button)."""
        if token.isdigit():
            names = self._category_names()
            return names[int(token)] if int(token) < len(names) else None
        return token or None

    async def _current_review_category(self, message_id: str):
        try:
            entry = await asyncio.to_thread(ReviewQueue.get, message_id)
            return ((entry or {}).get("corrected_category") or (entry or {}).get("primary_category") or "").strip().upper() or None
        except Exception as e:
            logger.debug(f"Could not look up current category for {message_id}: {e}")
            return None
    _UNCATEGORIZED = {"", "UNKNOWN", "UNCLASSIFIED", "UNCATEGORIZED"}
    _VERDICT_ORDER = {"update": 0, "unverified": 1, "ok": 2}

    @staticmethod
    def _rule_category(rule):
        if rule is None:
            return None
        if isinstance(rule, dict):
            return rule.get("category")
        return getattr(rule, "category", None)

    def _verify_category(self, entry: dict) -> dict:
        """Re-check a flagged item's category against the live learned-rule store.

        Returns {"status": "update" | "ok" | "unverified",
                 "suggested": <category or None>, "note": <short explanation>}."""
        current = (entry.get("corrected_category") or entry.get("primary_category") or "").strip().upper()
        suggested = None
        try:
            rule = get_user_rule_store().match(
                entry.get("sender", "") or "", entry.get("subject", "") or "", entry.get("body", "") or "",
                raw_sender=entry.get("raw_from", "") or "", record_usage=False,
            )
            suggested = self._rule_category(rule)
        except Exception as e:
            logger.warning(f"Category verification lookup failed for {entry.get('message_id')}: {e}")

        if suggested and str(suggested).strip().upper() != current:
            return {"status": "update", "suggested": str(suggested).strip(),
                    "note": f"a learned rule for this sender says {suggested}"}
        if current in self._UNCATEGORIZED:
            return {"status": "update", "suggested": None,
                    "note": "no valid category assigned - please pick one"}
        if suggested:
            return {"status": "ok", "suggested": None,
                    "note": "matches the learned rule for this sender"}

        confidence = entry.get("confidence")
        threshold = getattr(self.settings, "review_confidence_threshold", 0.7)
        if isinstance(confidence, (int, float)) and confidence >= threshold:
            return {"status": "ok", "suggested": None, "note": f"confidence {confidence:.0%}"}
        return {"status": "unverified", "suggested": None,
                "note": "no learned rule and low confidence - please confirm"}

    async def review_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """On-demand pull of everything currently flagged for review. Each item's
        category is re-verified first, and items that need an update are shown first
        with a one-tap update button when a better category is known."""
        if not self._is_authorized(update):
            return

        pending = ReviewQueue.list_pending()
        if not pending:
            await self._safe_send_message(update, "✅ *Nothing needs review right now.*")
            return

        try:
            page = max(1, int(context.args[0])) if context.args else 1
        except (ValueError, TypeError):
            page = 1

        verified = [(entry, self._verify_category(entry)) for entry in pending]
        # Sort by verdict status priority, then by newest first (timestamp)
        verified.sort(key=lambda pair: (self._VERDICT_ORDER[pair[1]["status"]], 
                                       -int(pair[0].get("flagged_at", 0) or 0)))
        pages = (len(verified) + 9) // 10
        if page > pages:
            await self._safe_send_message(update, f"There are {pages} review page(s). Use /review {pages}.")
            return

        n_update = sum(1 for _, v in verified if v["status"] == "update")
        n_unverified = sum(1 for _, v in verified if v["status"] == "unverified")
        n_ok = len(verified) - n_update - n_unverified
        await self._safe_send_message(
            update,
            f"📋 *{len(verified)} item(s) need review* (page {page}/{pages}) — "
            f"🔄 {n_update} need a category update, ⚠️ {n_unverified} unverified, ✅ {n_ok} look correct:"
        )

        for entry, verdict in verified[(page - 1) * 10:page * 10]:
            message_id = entry["message_id"]
            sender = self._escape_markdown(self._truncate(entry.get("sender", "Unknown"), 40))
            subject = self._escape_markdown(self._truncate(entry.get("subject", "No subject"), 60))
            category = self._escape_markdown(entry.get("corrected_category") or entry.get("primary_category") or "UNKNOWN")
            vendor = self._escape_markdown(entry.get("vendor", "") or "—")
            amount = entry.get("amount", 0.0) or 0.0
            reason = self._escape_markdown(self._truncate(entry.get("reason", ""), 80))
            confidence = entry.get("confidence")
            conf_str = f"{confidence:.0%}" if isinstance(confidence, (int, float)) else "n/a"

            note = self._escape_markdown(verdict["note"])
            if verdict["status"] == "update":
                verdict_line = f"🔄 *Update needed:* {note}"
            elif verdict["status"] == "ok":
                verdict_line = f"✅ *No update needed:* {note}"
            else:
                verdict_line = f"⚠️ *Unverified:* {note}"

            text = (
                f"👤 {sender}\n"
                f"✉️ {subject}\n"
                f"🏷 {category} | 💵 ${amount:.2f} | {vendor}\n"
                f"📅 {self._escape_markdown(entry.get('date') or 'not extracted')}\n"
                f"📊 confidence: {conf_str}\n"
                f"💬 {reason}\n"
                f"{verdict_line}"
            )
            try:
                msg = await update.message.reply_text(
                    text, parse_mode="Markdown",
                    reply_markup=self._review_item_keyboard(message_id, verdict["suggested"],
                        (entry.get("corrected_category") or entry.get("primary_category", "")).upper() == "FINANCE_EXPENSE"),
                )
                self._message_ids.add(msg.message_id)
            except Exception as e:
                logger.error(f"Failed to send review item {message_id}: {e}")

        if page < pages:
            await self._safe_send_message(update, f"More items: use /review {page + 1}.")

    async def recent_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Decision log: the most recent processed emails (READ, KEEP, GENERATE ...), each with
        the same confirm / change-category buttons as /review. Usage: /recent [count]"""
        if not self._is_authorized(update):
            return
        try:
            limit = max(1, min(int(context.args[0]), 20)) if context.args else 10
        except (ValueError, TypeError):
            limit = 10

        rows = await asyncio.to_thread(ReviewQueue.list_recent, limit)
        if not rows:
            await self._safe_send_message(update, "📭 *No processed emails logged yet.*")
            return
        await self._safe_send_message(update, f"🕘 *Last {len(rows)} processed email(s)* — tap to confirm or fix:")
        for entry in rows:
            sender = self._escape_markdown(self._truncate(entry.get("sender", "Unknown"), 40))
            subject = self._escape_markdown(self._truncate(entry.get("subject", "No subject"), 60))
            category = self._escape_markdown(entry.get("primary_category", "UNKNOWN"))
            action = self._escape_markdown(entry.get("action") or "—")
            status = {"pending": "⏳ needs review", "resolved": "✅ reviewed"}.get(entry.get("status"), "🗂 logged")
            text = (
                f"👤 {sender}\n✉️ {subject}\n"
                f"🏷 {category} → {action} | {status}\n"
                f"💵 ${float(entry.get('amount') or 0):.2f} | {self._escape_markdown(entry.get('vendor') or '—')}\n"
                f"📅 {self._escape_markdown(entry.get('date') or 'not extracted')}\n"
                f"💬 {self._escape_markdown(self._truncate(entry.get('reason', ''), 80))}"
            )
            try:
                msg = await update.message.reply_text(
                    text, parse_mode="Markdown",
                    reply_markup=self._review_item_keyboard(entry["message_id"], expense=(
                        entry.get("corrected_category") or entry.get("primary_category", "")).upper() == "FINANCE_EXPENSE"),
                )
                self._message_ids.add(msg.message_id)
            except Exception as e:
                logger.error(f"Failed to send recent item {entry.get('message_id')}: {e}")

    async def clear_chat_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Delete all messages sent by the bot in this chat."""
        if not self._is_authorized(update):
            return

        await self._setup_telegram_commands(self.application)

        if not self._message_ids:
            await self._safe_send_message(update, "📭 *No messages to clear.* Chat is already clean.")
            return

        chat_id = update.message.chat_id
        deleted_count = 0
        failed_count = 0

        for msg_id in list(self._message_ids):
            try:
                await self.application.bot.delete_message(chat_id, msg_id)
                deleted_count += 1
            except Exception as e:
                logger.debug(f"Could not delete message {msg_id}: {e}")
                failed_count += 1

        self._message_ids.clear()

        if deleted_count > 0:
            await self._safe_send_message(
                update,
                f"🧹 *Cleared {deleted_count} message(s).*" + 
                (f" ({failed_count} already deleted)" if failed_count > 0 else "")
            )
            logger.debug(f"📭 Chat cleared: {deleted_count} messages deleted")
        elif failed_count > 0:
            await self._safe_send_message(update, "⚠️ *Messages already deleted.* Chat is clean.")

    async def handle_review_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handles taps on the /review inline buttons. callback_data shape:
        'rv|confirm|<id>', 'rv|wrong|<id>', 'rv|grp|<id>|<group idx>', 'rv|cat|<id>|<idx>' or\n        legacy 'rv|cat|<id>|<CATEGORY>'."""
        query = update.callback_query
        if not query or not query.data:
            return

        # Authorization: inline buttons don't go through _is_authorized's
        # update.message path, so check the callback's own effective_user.
        if self.settings.telegram_user_id:
            if str(query.from_user.id) != str(self.settings.telegram_user_id).strip():
                await query.answer("Not authorized.", show_alert=True)
                return

        await query.answer()  # stop the Telegram client's loading spinner promptly

        parts = query.data.split("|")
        action = parts[1] if len(parts) > 1 else ""
        message_id = parts[2] if len(parts) > 2 else ""

        if action in ("wrong", "grp", "cat"):
            try:
                self._category_names()
            except Exception:
                await query.answer(
                    "Category policy could not be loaded. Check the configuration and try again.",
                    show_alert=True,
                )
                return

        if action == "confirm":
            try:
                result = await asyncio.to_thread(ReviewQueue.resolve_with_result, message_id, resolved_by="telegram")
            except Exception as e:
                logger.error(f"Review confirm failed for {message_id}: {e}", exc_info=True)
                await self._close_review_message(
                    query, f"❌ *Could not save:* `{self._code_safe(str(e), 120)}` - try again.", keep_buttons=True)
                return
            if not result.get("ok"):
                await self._close_review_message(query, "⚠️ *Item no longer in the decision log.*")
            elif result.get("expense_pending"):
                await self._close_review_message(query,
                    "✅ *Category confirmed; expense not yet saved.*\n"
                    "Tap *Approve and save expense*, or return with /review later.",
                    reply_markup=self._review_item_keyboard(message_id, expense=True))
            else:
                await self._close_review_message(
                    query, "✅ *Category confirmed; no expense was created.*\n"
                    "You can still change the category below.",
                    reply_markup=self._review_item_keyboard(message_id))

        elif action == "expense":
            try:
                result = await asyncio.to_thread(ReviewQueue.approve_expense, message_id, self.settings)
            except Exception as e:
                logger.warning("Expense approval failed for %s: %s", message_id, e)
                await self._close_review_message(query,
                    f"❌ *Expense not saved:* {self._escape_markdown(str(e))}", keep_buttons=True)
                return
            note = "✅ *Expense already saved; no duplicate created.*" if result.get("already_saved") else "✅ *Expense receipt saved.*"
            if result.get("date_fallback"):
                note += "\n⚠️ No valid transaction date was extracted; today's date was used."
            if result.get("trust_warning"):
                note += "\n⚠️ " + self._escape_markdown(result["trust_warning"])
            await self._close_review_message(query, note + "\nThe email was not marked read.")

        elif action in ("wrong", "grp"):
            group = None
            if action == "grp":
                group = self._resolve_picker_group(parts[3] if len(parts) > 3 else "")
                if group is None:
                    await query.answer("That group is no longer available - pick again.", show_alert=True)
                    return
            current = await self._current_review_category(message_id)
            try:
                await query.edit_message_reply_markup(
                    reply_markup=self._category_choice_keyboard(message_id, current=current, group=group))
            except BadRequest as e:
                logger.debug(f"category keyboard not changed: {e}")

        elif action == "back":
            try:
                entry = await asyncio.to_thread(ReviewQueue.get, message_id) or {}
                expense = (entry.get("corrected_category") or entry.get("primary_category") or "").upper() == "FINANCE_EXPENSE"
                await query.edit_message_reply_markup(reply_markup=self._review_item_keyboard(message_id, expense=expense))
            except BadRequest as e:
                logger.debug(f"back keyboard not changed: {e}")

        elif action == "cat":
            corrected_category = self._resolve_picker_category(parts[3] if len(parts) > 3 else "")
            if not corrected_category:
                await query.answer("Unknown category - pick again.", show_alert=True)
                return
            try:
                result = await asyncio.to_thread(
                    ReviewQueue.resolve_with_result, message_id,
                    corrected_category=corrected_category, resolved_by="telegram",
                )
            except Exception as e:
                logger.error(f"Review correction failed for {message_id}: {e}", exc_info=True)
                await self._close_review_message(
                    query, f"❌ *Could not save correction:* `{self._code_safe(str(e), 120)}` - tap a category to retry.",
                    keep_buttons=True)
                return

            cat = self._escape_markdown(corrected_category)
            review_markup = self._review_item_keyboard(
                message_id, expense=bool(result.get("expense_pending")))
            expense_note = "\n💳 *Expense not yet saved.* Approve below or return with /review." if result.get("expense_pending") else ""
            if not result.get("ok"):
                reason = self._escape_markdown(result.get("reason") or "item no longer pending")
                await self._close_review_message(query, f"⚠️ *Could not apply correction:* {reason}")
            elif result.get("rule_created"):
                summary = self._escape_markdown(result.get("summary") or "")
                safety_note = result.get("reason")
                await self._close_review_message(
                    query,
                    f"✏️ *Corrected to {cat}.*\n🧠 *Rule saved:* {summary}\n"
                    f"Similar emails from this sender will be classified this way automatically."
                    + (f"\n⚠️ {self._escape_markdown(safety_note)}" if safety_note else "") + expense_note,
                    reply_markup=review_markup,
                )
            else:
                reason = self._escape_markdown(result.get("reason") or "no rule needed")
                await self._close_review_message(
                    query, f"✏️ *Corrected to {cat}.*\n⚠️ *No rule saved:* {reason}"
                    + expense_note + "\nYou can still change the category below.",
                    reply_markup=review_markup)

    async def _close_review_message(self, query, note: str, keep_buttons: bool = False, reply_markup=None):
        """Replace a /review card with its final state and remove its buttons.

        query.message.text is PLAIN text (formatting and escapes already stripped), so it
        must be re-escaped before being sent back with parse_mode="Markdown" - otherwise any
        '_' or '*' in a sender/category (e.g. FINANCE_EXPENSE) makes Telegram reject the
        edit and the buttons stay on screen. Falls back to plain text, and as a last resort
        just removes the keyboard, so the card always closes."""
        base = (query.message.text or "") if query.message else ""
        markup = reply_markup if reply_markup is not None else (query.message.reply_markup if (keep_buttons and query.message) else None)
        try:
            await query.edit_message_text(
                f"{self._escape_markdown(base)}\n\n{note}", parse_mode="Markdown", reply_markup=markup)
            return
        except BadRequest as e:
            if "not modified" in str(e).lower():
                return
            logger.warning(f"Markdown edit of review card failed, retrying as plain text: {e}")
        try:
            await query.edit_message_text(f"{base}\n\n{self._to_plain_text(note)}", reply_markup=markup)
            return
        except BadRequest as e:
            if "not modified" in str(e).lower():
                return
            logger.warning(f"Plain-text edit of review card failed: {e}")
        if not keep_buttons and reply_markup is None:
            try:
                await query.edit_message_reply_markup(reply_markup=None)
            except Exception as e:
                logger.warning(f"Could not remove review buttons: {e}")

    async def _can_show_expense_report(self, update: Update) -> bool:
        configured_id = str(self.settings.telegram_user_id or "").strip()
        if not configured_id:
            logger.warning("Expense reports require TELEGRAM_USER_ID to be configured.")
            await self._safe_send_message(update, "Expense reports require TELEGRAM_USER_ID to be configured.",
                                          parse_mode=None)
            return False
        user = update.effective_user
        chat = update.effective_chat
        if user is None or str(user.id) != configured_id:
            logger.warning("Denied an expense report request from an unauthorized Telegram user.")
            return False
        if chat is None or chat.type != "private" or chat.id != user.id:
            logger.warning("Denied an expense report request outside a private Telegram chat.")
            await self._safe_send_message(update, "Expense reports are available only in a private chat.",
                                          parse_mode=None)
            return False
        if not get_license().allows("reports"):
            await self._safe_send_message(update, upgrade_text("reports"))
            return False
        return True

    async def monthly_expenses_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self._can_show_expense_report(update):
            return
        try:
            receipts_path = getattr(self.settings, "receipts_dir", None)
            summary_data = build_summary(receipts_path)
            markdown_report = format_for_telegram(summary_data, months=3)
            
            # Append navigation shortcut links to text payload responses with escaped markdown underscores
            markdown_report += "\n\nQuick Shortcuts: /check\\_email | /monthly\\_expenses | /yearly\\_expenses"
            await self._safe_send_message(update, markdown_report)
        except Exception as e:
            logger.error(f"Failed compiling monthly breakdown: {e}", exc_info=True)
            await self._safe_send_message(update, f"❌ *Summary Error*: `{self._code_safe(str(e))}`")

    async def yearly_expenses_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self._can_show_expense_report(update):
            return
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
            await self._safe_send_message(update, f"❌ *Summary Error*: `{self._code_safe(str(e))}`")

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
            logger.debug("🚀 Starting Telegram bot internal lifecycle frameworks...")
            try:
                await self.application.initialize()
                await self._setup_telegram_commands(self.application)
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
                logger.debug("🛑 Telegram bot task cancelled")
                raise

            except Exception as e:
                logger.error(f"⚠️ Telegram bot crashed ({e}); will rebuild and retry in {retry_delay}s...", exc_info=True)

            finally:
                logger.debug("🛑 Stopping Telegram bot internal lifecycle frameworks...")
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

                logger.debug("✅ Telegram bot shutdown complete")

            # Only reached after a non-cancellation crash: back off, rebuild
            # a fresh Application/handlers (the old one may be in a broken
            # state after a failed initialize/start), and try again.
            await asyncio.sleep(retry_delay)
            retry_delay = min(retry_delay * 2, max_retry_delay)
            self._setup_application()


__all__ = ["TelegramAgent"]