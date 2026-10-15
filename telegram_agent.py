# telegram_agent.py

import logging
import asyncio
import os
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes

from gmail.expense_summary import build_summary, format_for_telegram
from gmail.review_queue import ReviewQueue, _resolve_action_for_category
from gmail.safety import is_protected, is_protected_sender
from learning.user_rule_store import get_user_rule_store

logger = logging.getLogger(__name__)


class TelegramAgent:
    """Telegram bot agent for receiving commands and sending results."""

    def __init__(self, settings, master_agent):
        self.settings = settings
        self.master_agent = master_agent
        self.gmail_manager = getattr(master_agent, 'gmail_manager', None)
        self.application = None
        self._browse_sessions = {}
        self._browse_item_to_chat = {}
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
        self.application.add_handler(CommandHandler("review", self.review_command))
        self.application.add_handler(CommandHandler("browse", self.browse_command))
        self.application.add_handler(CommandHandler("cancel_browse", self.cancel_browse_command))
        self.application.add_handler(CommandHandler("rules", self.rules_command))
        self.application.add_handler(CallbackQueryHandler(self.handle_rules_callback, pattern=r"^ru\|"))
        self.application.add_handler(CallbackQueryHandler(self.handle_review_callback, pattern=r"^rv\|"))
        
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
            "🔹 /yearly\\_expenses — View current year summary\n"
            "🔹 /review — Review low-confidence classifications\n"
            "🔹 /browse — Browse emails newest to oldest\n"
            "🔹 /cancel_browse — Stop the current browse session\n"
            "🔹 /rules — View, change or delete learned sender rules\n\n"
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

    # ─── INTERACTIVE MAILBOX BROWSING ────────────────────────────────────────
    async def browse_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Browse INBOX emails newest-to-oldest, one at a time, until cancelled."""
        if not self._is_authorized(update):
            return
        manager = self.gmail_manager or getattr(self.master_agent, "gmail_manager", None)
        clients = getattr(manager, "clients", None) if manager else None
        if not clients:
            await self._safe_send_message(update, "❌ Gmail account engine manager unavailable.")
            return

        chat_id = update.effective_chat.id
        dated_refs = []
        for account_email, client in list(clients.items()):
            try:
                list_dated = getattr(client, "list_all_message_ids_with_dates", None)
                if callable(list_dated):
                    dated_ids = list_dated()
                else:
                    list_ids = getattr(client, "list_all_message_ids", None)
                    dated_ids = [(uid, float(uid)) for uid in list_ids()] if callable(list_ids) else []
                for uid, timestamp in dated_ids:
                    dated_refs.append((float(timestamp), account_email, client, str(uid)))
            except Exception as exc:
                logger.warning("Unable to list browse messages for one account: %s", exc)

        if not dated_refs:
            await self._safe_send_message(update, "📭 No emails were found in the configured inboxes.")
            return

        # Compare IMAP INTERNALDATE across accounts, not just each account's UID sequence.
        dated_refs.sort(key=lambda item: item[0], reverse=True)
        ordered = [(account_email, client, uid)
                   for _, account_email, client, uid in dated_refs]

        self._browse_sessions[chat_id] = {
            "items": ordered, "index": 0, "total": len(ordered), "active": True,
        }
        await self._safe_send_message(
            update,
            f"📬 *Browse started:* {len(ordered)} email(s), newest first. "
            "Tap Correct or choose a replacement category. Send /cancel_browse to stop."
        )
        await self._show_next_browse_email(chat_id, context)

    async def cancel_browse_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return
        chat_id = update.effective_chat.id
        session = self._browse_sessions.pop(chat_id, None)
        if session:
            session["active"] = False
            for item_id, mapped_chat_id in list(self._browse_item_to_chat.items()):
                if mapped_chat_id == chat_id:
                    self._browse_item_to_chat.pop(item_id, None)
            await self._safe_send_message(
                update, f"🛑 Browse cancelled. Reviewed {session['index']} of {session['total']} email(s)."
            )
        else:
            await self._safe_send_message(update, "There is no active browse session.")

    async def _show_next_browse_email(self, chat_id: int, context: ContextTypes.DEFAULT_TYPE):
        session = self._browse_sessions.get(chat_id)
        if not session or not session.get("active"):
            return
        if session["index"] >= len(session["items"]):
            self._browse_sessions.pop(chat_id, None)
            await context.bot.send_message(
                chat_id=chat_id, text=f"✅ Browse complete. Reviewed all {session['total']} email(s)."
            )
            return

        account_email, client, uid = session["items"][session["index"]]
        session["index"] += 1
        try:
            fetch_one = getattr(client, "fetch_message_for_browse", None)
            email_item = fetch_one(uid) if callable(fetch_one) else None
        except Exception as exc:
            logger.warning("Browse fetch failed for message %s: %s", uid, exc)
            email_item = None

        if not email_item:
            await context.bot.send_message(
                chat_id=chat_id, text=f"⚠️ Could not read one email (UID {uid}); moving to the next."
            )
            await self._show_next_browse_email(chat_id, context)
            return

        sender = email_item.get("sender", "") or "Unknown sender"
        subject = email_item.get("subject", "") or "(No subject)"
        body = email_item.get("body", "") or ""
        matched_rule = get_user_rule_store().match(sender, subject, body)
        category = getattr(matched_rule, "category", None) or "UNCLASSIFIED"
        browse_id = "br_" + __import__("hashlib").sha256(
            f"{account_email}|{uid}".encode("utf-8")
        ).hexdigest()[:20]

        ReviewQueue.enqueue(
            {"id": browse_id, "sender": sender, "subject": subject,
             "primary_category": category, "date": email_item.get("date", ""),
             "confidence": 1.0 if matched_rule else None},
            account_email=account_email, reason="Interactive mailbox browse", body=body,
        )
        self._browse_item_to_chat[browse_id] = chat_id
        text = (
            f"📧 *Email {session['index']} of {session['total']}*\n"
            f"👤 {self._escape_markdown(self._truncate(sender, 160))}\n"
            f"✉️ {self._escape_markdown(self._truncate(subject, 220))}\n"
            f"🗓 {self._escape_markdown(self._truncate(email_item.get('date', ''), 80))}\n"
            f"🏷 Suggested category: *{self._escape_markdown(category)}*\n"
            f"📝 {self._escape_markdown(self._truncate(body, 700) or '(No text preview available)')}"
        )
        await context.bot.send_message(
            chat_id=chat_id, text=text, parse_mode="Markdown",
            reply_markup=self._review_item_keyboard(browse_id),
        )

    async def _advance_browse_if_active(self, message_id: str, context: ContextTypes.DEFAULT_TYPE):
        chat_id = self._browse_item_to_chat.pop(message_id, None)
        if chat_id is not None:
            await self._show_next_browse_email(chat_id, context)

    # ─── REVIEW / CORRECTION WORKFLOW ───────────────────────────────────────
    # Curated subset for one-tap correction - the full category enum lives in
    # config/categories.yaml (27 categories). Keeping this list short is
    # deliberate: a wall of buttons is worse UX than a quick common-case set
    # plus a dashboard link for anything else. See the architecture writeup
    # for why Telegram only handles single-field corrections.
    _QUICK_CATEGORIES = [
        "FINANCE_TRANSACTION", "FINANCE_STATEMENT", "FINANCE_INVESTMENT_ALERT",
        "MARKETING", "SHIPPING_UPDATE", "OTHER",
    ]

    def _review_item_keyboard(self, message_id: str) -> InlineKeyboardMarkup:
        buttons = [[
            InlineKeyboardButton("✅ Correct", callback_data=f"rv|confirm|{message_id}"),
            InlineKeyboardButton("✏️ Wrong category", callback_data=f"rv|wrong|{message_id}"),
        ]]
        ui_base_url = getattr(self.settings, "ui_base_url", None)
        if ui_base_url:
            buttons.append([InlineKeyboardButton(
                "🔗 Edit vendor/amount/date in dashboard",
                url=f"{ui_base_url.rstrip('/')}/rules?review_id={message_id}",
            )])
        return InlineKeyboardMarkup(buttons)

    def _category_choice_keyboard(self, message_id: str) -> InlineKeyboardMarkup:
        rows = []
        row = []
        for cat in self._QUICK_CATEGORIES:
            row.append(InlineKeyboardButton(cat, callback_data=f"rv|cat|{message_id}|{cat}"))
            if len(row) == 2:
                rows.append(row)
                row = []
        if row:
            rows.append(row)
        ui_base_url = getattr(self.settings, "ui_base_url", None)
        if ui_base_url:
            rows.append([InlineKeyboardButton(
                "More categories → dashboard",
                url=f"{ui_base_url.rstrip('/')}/rules?review_id={message_id}",
            )])
        return InlineKeyboardMarkup(rows)

    async def review_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """On-demand pull of everything currently flagged for review. (A
        scheduled push digest - reusing utils/scheduler.py's existing daily
        job - is the natural next step here, once that module's exact
        scheduling API is confirmed; this command works standalone in the
        meantime.)"""
        if not self._is_authorized(update):
            return

        pending = ReviewQueue.list_pending()
        if not pending:
            await self._safe_send_message(update, "✅ *Nothing needs review right now.*")
            return

        await self._safe_send_message(update, f"📋 *{len(pending)} item(s) need review:*")

        for entry in pending[:10]:  # cap per invocation - avoid flooding the chat
            message_id = entry["message_id"]
            sender = self._escape_markdown(self._truncate(entry.get("sender", "Unknown"), 40))
            subject = self._escape_markdown(self._truncate(entry.get("subject", "No subject"), 60))
            category = self._escape_markdown(entry.get("primary_category", "UNKNOWN"))
            vendor = self._escape_markdown(entry.get("vendor", "") or "—")
            amount = entry.get("amount", 0.0) or 0.0
            reason = self._escape_markdown(self._truncate(entry.get("reason", ""), 80))
            confidence = entry.get("confidence")
            conf_str = f"{confidence:.0%}" if isinstance(confidence, (int, float)) else "n/a"

            text = (
                f"👤 {sender}\n"
                f"✉️ {subject}\n"
                f"🏷 {category} \\| 💵 ${amount:.2f} \\| {vendor}\n"
                f"📊 confidence: {conf_str}\n"
                f"💬 {reason}"
            )
            try:
                await update.message.reply_text(
                    text, parse_mode="Markdown", reply_markup=self._review_item_keyboard(message_id)
                )
            except Exception as e:
                logger.error(f"Failed to send review item {message_id}: {e}")

        remaining = len(pending) - 10
        if remaining > 0:
            await self._safe_send_message(update, f"…and {remaining} more. Run /review again to see the rest.")

    async def handle_review_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handles taps on the /review inline buttons. callback_data shape:
        'rv|confirm|<id>', 'rv|wrong|<id>', or 'rv|cat|<id>|<CATEGORY>'."""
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

        if action == "confirm":
            ReviewQueue.resolve(message_id, resolved_by="telegram")
            await query.edit_message_text(f"{query.message.text}\n\n✅ *Confirmed correct.*", parse_mode="Markdown")
            await self._advance_browse_if_active(message_id, context)

        elif action == "wrong":
            await query.edit_message_reply_markup(reply_markup=self._category_choice_keyboard(message_id))

        elif action == "cat":
            corrected_category = parts[3] if len(parts) > 3 else ""
            ok = ReviewQueue.resolve(message_id, corrected_category=corrected_category, resolved_by="telegram")
            if ok:
                await query.edit_message_text(
                    f"{query.message.text}\n\n✏️ *Corrected to {self._escape_markdown(corrected_category)}.* "
                    f"Future emails from this sender will use this automatically.",
                    parse_mode="Markdown",
                )
                await self._advance_browse_if_active(message_id, context)
            else:
                await query.edit_message_text(
                    f"{query.message.text}\n\n⚠️ *Could not apply correction - item no longer pending.*",
                    parse_mode="Markdown",
                )

    # ─── RULE MANAGEMENT (/rules) ───────────────────────────────────────────
    # Lets you change or delete rules in the live UserRuleStore (the same
    # singleton classify.py consults), so edits take effect immediately -
    # no restart and no risk of the running agent overwriting a hand-edit.
    _RULE_CATEGORIES = [
        "GOVERNMENT_LEGAL", "FINANCE_TAX", "FINANCE_TRANSACTION", "FINANCE_STATEMENT",
        "FINANCE_INVESTMENT_ALERT", "MARKETING", "SHIPPING_UPDATE", "PERSONAL", "OTHER",
    ]

    def _callback_authorized(self, query) -> bool:
        if self.settings.telegram_user_id:
            return str(query.from_user.id) == str(self.settings.telegram_user_id).strip()
        return True

    @staticmethod
    def _find_rule(store, rule_id: str):
        for r in store.list_rules():
            if r.get("rule_id") == rule_id:
                return r
        return None

    def _rule_text(self, rule) -> str:
        sender = self._escape_markdown(self._truncate(rule.get("sender_pattern", ""), 45))
        shield = "🛡️ " if is_protected_sender(rule.get("sender_pattern", "")) else ""
        scope = rule.get("match_scope", "exact_sender")
        subj = " + subject pattern" if rule.get("subject_pattern") else ""
        text = (
            f"{shield}{sender}\n"
            f"scope: {self._escape_markdown(scope)}{subj}\n"
            f"→ {self._escape_markdown(rule.get('category', '?'))} / {self._escape_markdown(str(rule.get('action', '?')))}"
            f" \\| used {rule.get('uses', 0)}×"
        )
        if shield and str(rule.get("action", "")).upper() == "READ":
            text += "\n⚠️ _Protected sender: will always stay unread regardless of this rule._"
        return text

    def _rule_keyboard(self, rule_id: str) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup([[
            InlineKeyboardButton("✏️ Change category", callback_data=f"ru|chg|{rule_id}"),
            InlineKeyboardButton("🗑 Delete", callback_data=f"ru|del|{rule_id}"),
        ]])

    async def rules_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return
        store = get_user_rule_store()
        rules = store.list_rules()
        if not rules:
            await self._safe_send_message(update, "📭 *No learned rules yet.*")
            return

        rules = sorted(rules, key=lambda r: r.get("last_updated", ""), reverse=True)
        await self._safe_send_message(update, f"📚 *{len(rules)} rule(s)* — showing the 8 most recently changed:")
        for rule in rules[:8]:
            try:
                await update.message.reply_text(
                    self._rule_text(rule), parse_mode="Markdown",
                    reply_markup=self._rule_keyboard(rule["rule_id"]),
                )
            except Exception as e:
                logger.error(f"Failed to send rule {rule.get('rule_id')}: {e}")

    async def handle_rules_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """callback_data: 'ru|chg|<id>', 'ru|set|<id>|<CATEGORY>', 'ru|del|<id>',
        'ru|delyes|<id>', 'ru|cancel|<id>'."""
        query = update.callback_query
        if not query or not query.data:
            return
        if not self._callback_authorized(query):
            await query.answer("Not authorized.", show_alert=True)
            return
        await query.answer()

        parts = query.data.split("|")
        action = parts[1] if len(parts) > 1 else ""
        rule_id = parts[2] if len(parts) > 2 else ""
        store = get_user_rule_store()
        rule = self._find_rule(store, rule_id)

        if rule is None:
            await query.edit_message_text("⚠️ This rule no longer exists.")
            return

        if action == "chg":
            rows, row = [], []
            for cat in self._RULE_CATEGORIES:
                row.append(InlineKeyboardButton(cat, callback_data=f"ru|set|{rule_id}|{cat}"))
                if len(row) == 2:
                    rows.append(row); row = []
            if row:
                rows.append(row)
            rows.append([InlineKeyboardButton("↩️ Cancel", callback_data=f"ru|cancel|{rule_id}")])
            await query.edit_message_reply_markup(reply_markup=InlineKeyboardMarkup(rows))

        elif action == "set":
            new_category = parts[3] if len(parts) > 3 else ""
            new_action = _resolve_action_for_category(new_category)
            # Safety: never let a protected sender be turned into an auto-READ rule.
            if str(new_action).upper() == "READ" and is_protected(new_category, rule.get("sender_pattern", "")):
                await query.edit_message_text(
                    f"🛡️ *Refused:* {self._escape_markdown(rule.get('sender_pattern', ''))} is a protected "
                    f"(government/tax/legal) sender and can't be set to {self._escape_markdown(new_category)} "
                    f"({self._escape_markdown(str(new_action))}). Pick a category that keeps it unread.",
                    parse_mode="Markdown", reply_markup=self._rule_keyboard(rule_id),
                )
                return
            # add_rule() with an identical (sender, scope, subject_pattern) key
            # updates that rule in place rather than creating a duplicate.
            store.add_rule(
                sender_pattern=rule["sender_pattern"], category=new_category, action=new_action,
                match_scope=rule.get("match_scope", "exact_sender"),
                subject_pattern=rule.get("subject_pattern"), keywords=rule.get("keywords"),
                notes="Edited via Telegram /rules",
            )
            updated = self._find_rule(store, rule_id) or rule
            await query.edit_message_text(
                f"✅ *Updated*\n{self._rule_text(updated)}", parse_mode="Markdown",
                reply_markup=self._rule_keyboard(rule_id),
            )

        elif action == "del":
            await query.edit_message_reply_markup(reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("✅ Yes, delete", callback_data=f"ru|delyes|{rule_id}"),
                InlineKeyboardButton("↩️ Cancel", callback_data=f"ru|cancel|{rule_id}"),
            ]]))

        elif action == "delyes":
            store.delete_rule(rule_id)
            await query.edit_message_text(
                f"🗑 *Deleted.* Future mail from {self._escape_markdown(rule.get('sender_pattern', ''))} "
                f"goes back through normal classification.", parse_mode="Markdown",
            )

        elif action == "cancel":
            await query.edit_message_reply_markup(reply_markup=self._rule_keyboard(rule_id))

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