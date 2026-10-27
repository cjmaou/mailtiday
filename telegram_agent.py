from __future__ import annotations
# telegram_agent.py

import logging
import asyncio
import functools
import os
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from utils.license import get_license, upgrade_text
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    TypeHandler, filters, ContextTypes,
)

from gmail.expense_summary import build_summary, format_for_telegram
from gmail.review_queue import ReviewQueue, _resolve_action_for_category
from learning.user_rule_store import get_user_rule_store

logger = logging.getLogger(__name__)


def _guarded(label: str):
    """Decorator for command handlers: authorizes the caller and guarantees that
    any exception is logged with a traceback AND reported back to the chat.
    Without this, an exception in a handler only reaches error_handler, so the
    user just sees the bot "not responding"."""
    def decorator(fn):
        @functools.wraps(fn)
        async def wrapper(self, update, context):
            if not self._is_authorized(update):
                return
            try:
                await fn(self, update, context)
            except Exception as e:
                logger.error(f"{label} handler failed: {e}", exc_info=True)
                await self._safe_send_message(
                    update, f"❌ *{label} failed*: `{self._code_safe(str(e))}`"
                )
        return wrapper
    return decorator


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
        # Guards against overlapping /email sweeps (concurrent_updates is on)
        self._sweep_running = False
        # chat_id -> {'cards': [...], 'next': int} for the 'show next batch' button
        self._card_backlog = {}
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
        # Diagnostic tap: runs in its own group so it never consumes an update.
        # One log line per incoming update shows whether Telegram is delivering it.
        self.application.add_handler(TypeHandler(Update, self._log_incoming_update), group=-1)

        self.application.add_handler(CommandHandler("start", self.start_command))
        self.application.add_handler(CommandHandler("help", self.start_command))
        
        # Clickable Explicit Slash Commands
        # /email is the single entry point: sweep, then review. The old names stay as aliases.
        self.application.add_handler(CommandHandler(["email", "check_email", "checkemail", "check"], self.email_command))
        self.application.add_handler(CommandHandler("monthly_expenses", self.monthly_expenses_command))
        self.application.add_handler(CommandHandler("yearly_expenses", self.yearly_expenses_command))
        self.application.add_handler(CallbackQueryHandler(self.handle_review_callback, pattern=r"^(rv|em)\|"))
        
        # Text Command Bindings (handles natural text queries backward-compatibility)
        self.application.add_handler(MessageHandler(
            filters.TEXT & (~filters.COMMAND), 
            self.handle_natural_text_commands
        ))
        # Registered last: only fires when no CommandHandler above matched.
        self.application.add_handler(MessageHandler(filters.COMMAND, self.handle_unknown_command))

    def _is_authorized(self, update: Update) -> bool:
        """Enforce strict user matching using TELEGRAM_USER_ID configuration."""
        if not self.settings.telegram_user_id:
            return True

        user = update.effective_user
        if user is None:
            return False
        allowed = str(user.id) == str(self.settings.telegram_user_id).strip()
        if not allowed:
            logger.warning(f"Rejected update {update.update_id} from unauthorized user id {user.id}")
        return allowed

    async def _log_incoming_update(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.effective_message
        text = getattr(msg, "text", None) or ""
        if update.callback_query is not None:
            shown = "callback:" + "|".join((update.callback_query.data or "").split("|")[:2])
        elif text.startswith("/"):
            shown = text.split()[0][:40]
        else:
            shown = f"<text len={len(text)}>"
        user = update.effective_user
        logger.info(f"📥 update={update.update_id} user={user.id if user else None} {shown}")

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

            account_suffix = f" ({account})" if account else ""
            lines = [
                f"*{idx}.* 👤 {sender}{account_suffix}",
                f"   ✉️ {subject}",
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
            if len(current) + len(entry) > max_chars_per_message:
                chunks.append(current)
                current = ""
            current += entry
        if current.strip():
            chunks.append(current)
        return chunks

    _TG_LIMIT = 4000  # Telegram hard limit is 4096 chars per message

    @classmethod
    def _split_for_telegram(cls, text: str) -> list:
        if len(text) <= cls._TG_LIMIT:
            return [text]
        chunks, current = [], ""
        for line in text.split("\n"):
            while len(line) > cls._TG_LIMIT:  # pathological single line
                if current:
                    chunks.append(current)
                    current = ""
                chunks.append(line[:cls._TG_LIMIT])
                line = line[cls._TG_LIMIT:]
            if current and len(current) + len(line) + 1 > cls._TG_LIMIT:
                chunks.append(current)
                current = line
            else:
                current = f"{current}\n{line}" if current else line
        if current:
            chunks.append(current)
        return chunks

    async def _safe_send_message(self, update: Update, text: str, parse_mode: str = "Markdown") -> bool:
        message = update.effective_message
        if message is None:
            return False
        ok = True
        for chunk in self._split_for_telegram(text):
            try:
                await message.reply_text(chunk, parse_mode=parse_mode)
            except Exception as e:
                logger.warning(f"Formatted send failed ({e}); retrying as plain text")
                try:
                    await message.reply_text(self._to_plain_text(chunk), parse_mode=None)
                except Exception as fallback_err:
                    logger.error(f"Telegram critical transport failure: {fallback_err}")
                    ok = False
        return ok

    async def start_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self._is_authorized(update):
            return

        welcome = (
            "🤖 *Gmail Agent Dashboard Started*\n\n"
            "Tap any quick action command below directly:\n"
            "🔹 /email — Sweep mailbox, then confirm or fix each email's category\n"
            "🔹 /monthly\\_expenses — View 3-month expense reports\n"
            "🔹 /yearly\\_expenses — View current year summary\n"
            "\n"
            "💡 _You can also still type 'check email' naturally if preferred._"
        )
        await self._safe_send_message(update, welcome)

    @_guarded("Text command")
    async def handle_natural_text_commands(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Routes regular chat expressions matching your exact requirements."""
        text = " ".join((update.message.text or "").lower().split())  # collapse all whitespace
        if text == "check email":
            await self.email_command(update, context)
        elif text in ("check monthly expenses", "check monthly expense"):
            await self.monthly_expenses_command(update, context)
        elif text in ("check yearly expenses", "check yearly expense"):
            await self.yearly_expenses_command(update, context)
        else:
            await self._safe_send_message(
                update,
                "❓ *Unknown instruction.*\nUse quick links: /email, /monthly\\_expenses, or /yearly\\_expenses"
            )

    @_guarded("Command")
    async def handle_unknown_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await self._safe_send_message(update, "❓ *Unknown command.* Send /start to see what I can do.")

    @_guarded("Email")
    async def email_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """/email: sweep the mailbox, then let the user confirm or correct the
        category of every processed email (plus anything still pending from earlier
        sweeps). Acknowledges instantly and does the work in a background task."""

        # "/check" is accepted as an alias for people typing "/check email"; anything
        # else after it is almost certainly a different request.
        if update.message and update.message.text:
            cmd = update.message.text.split()[0].lstrip("/").split("@")[0].lower()
            args = [a.lower() for a in (context.args or [])]
            if cmd == "check" and args not in ([], ["email"]):
                await self._safe_send_message(update, "❓ Did you mean /email ?")
                return

        manager = self.gmail_manager or getattr(self.master_agent, 'gmail_manager', None)
        if not manager:
            await self._safe_send_message(update, "❌ *Error*: Gmail account engine manager unavailable.")
            return

        # Check-and-set with no await in between, so two quick taps can't both pass.
        if self._sweep_running:
            await self._safe_send_message(
                update, "⏳ *A mailbox sweep is already running.* I'll send the report when it finishes."
            )
            return
        self._sweep_running = True

        try:
            await self._safe_send_message(update, "🔎 *Sweeping your mailbox - results and review cards will follow...*")
            task = asyncio.create_task(self._run_background_email_sweep(update, manager))
        except Exception:
            self._sweep_running = False
            raise

        # Keep a strong reference to prevent garbage collection mid-run
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

    async def _run_background_email_sweep(self, update: Update, manager):
        """Worker: sweep, summarize, then present one review card per email."""
        try:
            # Heavy synchronous work runs off the event loop
            result = await asyncio.to_thread(manager.process_all, 50)
            if not isinstance(result, dict):
                raise RuntimeError(f"process_all returned {type(result).__name__}, expected a dict")

            scanned = result.get('scanned') or 0
            receipts_saved = result.get('receipts_saved') or 0
            expenses_total = result.get('expenses_total') or 0.0
            processed_emails = result.get('processed_emails') or []

            await self._safe_send_message(
                update,
                f"✅ *Mail Check Complete!*\n\n"
                f"• Emails Scanned: `{scanned}`\n"
                f"• Receipts Saved: `{receipts_saved}`\n"
                f"• Expenses Added: `${expenses_total:.2f}`\n\n"
                f"Quick Shortcuts: /email | /monthly\\_expenses | /yearly\\_expenses"
            )

            cards = await asyncio.to_thread(self._collect_cards, processed_emails)
            if cards:
                await self._safe_send_message(
                    update,
                    f"📋 *{len(cards)} email(s) to confirm*, newest first - same order as your inbox.\n"
                    f"Showing the latest {min(self._CARDS_PER_BATCH, len(cards))} now; "
                    f"tap ✅ to confirm or ✏️ to pick the right category:"
                )
                await self._present_cards(update.effective_message, cards)
            else:
                await self._safe_send_message(update, "📭 *No emails to confirm right now.*")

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
    # Curated subset for one-tap correction - the full category enum lives in
    # config/categories.yaml (27 categories). Keeping this list short is
    # deliberate: a wall of buttons is worse UX than a quick common-case set
    # plus a dashboard link for anything else. See the architecture writeup
    # for why Telegram only handles single-field corrections.
    _QUICK_CATEGORIES = [
        "FINANCE_TRANSACTION", "FINANCE_STATEMENT", "FINANCE_INVESTMENT_ALERT",
        "MARKETING", "SHIPPING_UPDATE", "OTHER",
    ]

    def _review_item_keyboard(self, message_id: str, suggested: str = None) -> InlineKeyboardMarkup:
        buttons = []
        if suggested:
            data = f"rv|cat|{message_id}|{suggested}"
            if len(data.encode("utf-8")) <= 64:  # Telegram's callback_data limit
                buttons.append([InlineKeyboardButton(f"🔄 Update to {suggested}", callback_data=data)])
        buttons.append([
            InlineKeyboardButton("✅ Correct", callback_data=f"rv|confirm|{message_id}"),
            InlineKeyboardButton("✏️ Wrong category", callback_data=f"rv|wrong|{message_id}"),
        ])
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
        current = (entry.get("primary_category") or "").strip().upper()
        suggested = None
        try:
            rule = get_user_rule_store().match(
                entry.get("sender", "") or "", entry.get("subject", "") or "", entry.get("body", "") or ""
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

    # ─── PER-EMAIL CONFIRMATION CARDS (used by /email) ──────────────────────
    _CARDS_PER_BATCH = 5  # cards shown before asking whether to continue (set to 1 for strictly one-at-a-time)
    _DATE_KEYS = ("date", "received_at", "received", "internal_date", "timestamp", "datetime", "sent_at")
    _MESSAGE_ID_KEYS = ("message_id", "id", "msg_id", "gmail_id")

    @staticmethod
    def _parse_timestamp(value):
        """Best-effort conversion of an email date (datetime, epoch s/ms, ISO or RFC 2822
        string) to a UTC epoch float. Returns None when it can't be read."""
        if value is None or value == "":
            return None
        try:
            if isinstance(value, datetime):
                dt = value
            else:
                if isinstance(value, str):
                    value = value.strip()
                    if value.isdigit():
                        value = int(value)
                if isinstance(value, (int, float)):
                    return float(value) / 1000.0 if value > 1e11 else float(value)  # epoch ms vs s
                try:
                    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
                except ValueError:
                    dt = parsedate_to_datetime(value)  # e.g. "Sat, 24 Oct 2026 09:15:00 -0600"
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
        except Exception:
            return None

    def _normalize_card(self, item: dict, origin: str) -> dict:
        """Maps either a sweep result row or a ReviewQueue entry onto one card shape."""
        message_id = next((str(item[k]) for k in self._MESSAGE_ID_KEYS if item.get(k)), "")
        try:
            amount = float(item.get("amount") or 0.0)
        except (TypeError, ValueError):
            amount = 0.0
        return {
            "message_id": message_id,
            "origin": origin,
            "ts": next((t for t in (self._parse_timestamp(item.get(k)) for k in self._DATE_KEYS) if t is not None), None),
            "sender": item.get("sender") or "Unknown",
            "subject": item.get("subject") or "No subject",
            "primary_category": item.get("primary_category") or item.get("category") or "UNKNOWN",
            "vendor": item.get("vendor") or "",
            "amount": amount,
            "reason": item.get("reason") or "",
            "confidence": item.get("confidence"),
            "action": item.get("action") or "",
            "body": item.get("body") or "",
        }

    def _collect_cards(self, processed_emails: list) -> list:
        """Blocking (runs in a worker thread). Every email processed in this sweep,
        plus items still pending from earlier sweeps, de-duplicated by message id,
        each category re-verified, newest email first."""
        cards, seen = [], set()
        for item in processed_emails or []:
            card = self._normalize_card(item, "sweep")
            if card["message_id"]:
                seen.add(card["message_id"])
            cards.append(card)

        try:
            for item in ReviewQueue.list_pending():
                card = self._normalize_card(item, "earlier")
                if card["message_id"] and card["message_id"] in seen:
                    continue
                cards.append(card)
        except Exception as e:
            logger.warning(f"Could not load earlier pending reviews: {e}")

        for card in cards:
            card["verdict"] = self._verify_category(card)

        # Same order as the Gmail inbox: newest first. No importance ranking - the
        # verdict is shown on each card but never changes where the card appears.
        if any(c["ts"] is not None for c in cards):
            cards.sort(key=lambda c: c["ts"] if c["ts"] is not None else float("-inf"), reverse=True)
        else:
            logger.warning(
                "No date field found on processed emails (looked for %s); showing them in the "
                "order process_all returned them.", ", ".join(self._DATE_KEYS))
        return cards

    def _card_text(self, card: dict, number: int, total: int) -> str:
        verdict = card["verdict"]
        sender = self._escape_markdown(self._truncate(card["sender"], 40))
        subject = self._escape_markdown(self._truncate(card["subject"], 60))
        category = self._escape_markdown(card["primary_category"])
        vendor = self._escape_markdown(card["vendor"] or "—")
        reason = self._escape_markdown(self._truncate(card["reason"], 80))
        confidence = card["confidence"]
        conf_str = f"{confidence:.0%}" if isinstance(confidence, (int, float)) else "n/a"
        note = self._escape_markdown(verdict["note"])

        if verdict["status"] == "update":
            verdict_line = f"🔄 *Update needed:* {note}"
        elif verdict["status"] == "ok":
            verdict_line = f"✅ *No update needed:* {note}"
        else:
            verdict_line = f"⚠️ *Unverified:* {note}"

        lines = [
            f"*{number}/{total}* 👤 {sender}" + (" · 🕘 earlier" if card["origin"] == "earlier" else ""),
            f"✉️ {subject}",
            f"🏷 {category} | 💵 ${card['amount']:.2f} | {vendor}",
            f"📊 confidence: {conf_str}",
        ]
        if card["action"]:
            lines.append(f"⚙️ action taken: {self._escape_markdown(str(card['action']))}")
        if reason:
            lines.append(f"💬 {reason}")
        lines.append(verdict_line)
        if not card["message_id"]:
            lines.append("ℹ️ _No message id - this one can't be corrected from Telegram._")
        return "\n".join(lines)

    async def _present_cards(self, message, cards: list):
        """Stores the full list for this chat and sends the first batch."""
        self._card_backlog[message.chat_id] = {"cards": cards, "next": 0}
        await self._send_next_batch(message)

    async def _send_next_batch(self, message):
        state = self._card_backlog.get(message.chat_id)
        if not state:
            return
        cards, start = state["cards"], state["next"]
        end = min(start + self._CARDS_PER_BATCH, len(cards))
        state["next"] = end  # claim the batch before awaiting, so a double-tap can't resend it

        for number in range(start, end):
            card = cards[number]
            text = self._card_text(card, number + 1, len(cards))
            keyboard = (
                self._review_item_keyboard(card["message_id"], card["verdict"]["suggested"])
                if card["message_id"] else None
            )
            try:
                await message.reply_text(text, parse_mode="Markdown", reply_markup=keyboard)
            except Exception as e:
                logger.warning(f"Card {card['message_id'] or number} failed as Markdown ({e}); retrying as plain text")
                try:
                    await message.reply_text(self._to_plain_text(text), reply_markup=keyboard)
                except Exception as e2:
                    logger.error(f"Failed to send review card {card['message_id'] or number}: {e2}")

        remaining = len(cards) - end
        if remaining > 0:
            more = InlineKeyboardMarkup([[InlineKeyboardButton(
                f"▶️ Show next {min(self._CARDS_PER_BATCH, remaining)} ({remaining} left)",
                callback_data="em|more",
            )]])
            await message.reply_text(f"…{remaining} more email(s) to confirm.", reply_markup=more)
        else:
            self._card_backlog.pop(message.chat_id, None)

    async def _handle_more_cards(self, query):
        message = query.message
        try:
            await query.edit_message_reply_markup(reply_markup=None)  # one tap per button
        except Exception:
            pass
        if message is None:
            return
        if message.chat_id not in self._card_backlog:
            await message.reply_text("⌛ That list has expired. Run /email again.")
            return
        await self._send_next_batch(message)

    async def handle_review_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handles taps on the /email card buttons. callback_data shape:
        'em|more', 'rv|confirm|<id>', 'rv|wrong|<id>', or 'rv|cat|<id>|<CATEGORY>'."""
        query = update.callback_query
        if not query or not query.data:
            return

        # Inline buttons don't go through _is_authorized's message path,
        # so check the callback's own user.
        if self.settings.telegram_user_id:
            if str(query.from_user.id) != str(self.settings.telegram_user_id).strip():
                await query.answer("Not authorized.", show_alert=True)
                return

        await query.answer()  # stop the Telegram client's loading spinner promptly

        parts = query.data.split("|")
        action = parts[1] if len(parts) > 1 else ""
        message_id = parts[2] if len(parts) > 2 else ""
        if parts[0] == "em":
            try:
                await self._handle_more_cards(query)
            except Exception as e:
                logger.error(f"Show-more callback failed: {e}", exc_info=True)
            return

        # query.message.text is the *rendered* text (entities stripped), so it may
        # contain raw _ * ` [ from sender/subject. Re-sending it with parse_mode
        # Markdown can fail to parse, so the edits below are plain text.
        base = getattr(query.message, "text", None) or ""

        try:
            if action == "confirm":
                await asyncio.to_thread(ReviewQueue.resolve, message_id, resolved_by="telegram")
                await query.edit_message_text(f"{base}\n\n✅ Confirmed correct.")

            elif action == "wrong":
                await query.edit_message_reply_markup(reply_markup=self._category_choice_keyboard(message_id))

            elif action == "cat":
                corrected_category = parts[3] if len(parts) > 3 else ""
                ok = await asyncio.to_thread(
                    ReviewQueue.resolve, message_id,
                    corrected_category=corrected_category, resolved_by="telegram",
                )
                if ok:
                    await query.edit_message_text(
                        f"{base}\n\n✏️ Corrected to {corrected_category}. "
                        f"Future emails from this sender will use this automatically."
                    )
                else:
                    await query.edit_message_text(
                        f"{base}\n\n⚠️ Could not save the correction - the item is not in the review queue or was already resolved."
                    )
        except Exception as e:
            logger.error(f"Review callback '{query.data}' failed: {e}", exc_info=True)
            try:
                await query.message.reply_text(f"❌ Review action failed: {self._truncate(str(e), 200)}")
            except Exception:
                pass

    @_guarded("Monthly expenses")
    async def monthly_expenses_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not get_license().allows("reports"):
            await self._safe_send_message(update, upgrade_text("reports"))
            return
        try:
            receipts_path = getattr(self.settings, "receipts_dir", None)
            # Blocking file/summary work runs in a worker thread so it can't stall the bot's loop
            summary_data = await asyncio.to_thread(build_summary, receipts_path)
            markdown_report = format_for_telegram(summary_data, months=3)

            # Append navigation shortcut links to text payload responses with escaped markdown underscores
            markdown_report += "\n\nQuick Shortcuts: /check\\_email | /monthly\\_expenses | /yearly\\_expenses"
            await self._safe_send_message(update, markdown_report)
        except Exception as e:
            logger.error(f"Failed compiling monthly breakdown: {e}", exc_info=True)
            await self._safe_send_message(update, f"❌ *Summary Error*: `{self._code_safe(str(e))}`")

    @_guarded("Yearly expenses")
    async def yearly_expenses_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not get_license().allows("reports"):
            await self._safe_send_message(update, upgrade_text("reports"))
            return
        try:
            receipts_path = getattr(self.settings, "receipts_dir", None)
            summary_data = await asyncio.to_thread(build_summary, receipts_path)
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