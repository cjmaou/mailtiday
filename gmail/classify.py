# gmail/classify.py - LLM only classifies, code decides action

import json
import logging
import re
import os
from typing import Dict, Optional

from .state import GmailState
from .helpers import (
    get_header, get_email_body, has_attachment,
    parse_json_response,
    _normalize_table_body,
    extract_vendor_from_description,
    extract_vendor_from_text,
    extract_amount_from_text,
    mask_sender,
    mask_email,
    sanitize_for_logs,
)
from .preprocessor import preprocess_email
from .prompt_secure import get_prompt_cache
from .cache_pattern import get_pattern_cache
from .cache_sender import SenderCache
from gmail.prompt_manager import get_prompt_manager
from gmail.category_config import get_category_config
from .prompt_learner import get_prompt_learner
from learning.graph_integration import check_user_rules

logger = logging.getLogger(__name__)


# ─── PROMPT BUILDING ──────────────────────────────────────────────────────

def _build_classification_prompt(sender: str, subject: str, body: str) -> str:
    """
    Build the classification prompt for LLM using PromptManager.
    
    Priority:
    1. Bank-specific template (from encrypted templates/*.enc)
    2. Fallback prompt (from encrypted fallback.enc)
    """
    # Get prompt manager (auto-loads all encrypted data)
    prompt_manager = get_prompt_manager()
    
    # Mask sender for logging but use real sender for prompt building
    masked_sender = mask_sender(sender)
    logger.debug(f"📤 Sender: {masked_sender}")
    
    # Compose prompt - automatically picks bank or fallback
    prompt_data = prompt_manager.compose_prompt(
        sender_email=sender,  # Use real email for template matching
        email_body=body,
        subject=subject
    )
    
    # Log which source was used (with masked sender)
    source = prompt_data.get('source', 'unknown')
    if source == 'bank':
        bank_name = prompt_data.get('bank_name', 'Unknown')
        template_id = prompt_data.get('template_id', '')
        logger.info(f"🏦 Using bank-specific prompt: {bank_name} (template: {template_id}) for {masked_sender}")
    else:
        logger.info(f"📝 Using fallback prompt for {masked_sender}")
    
    # Get system and user prompts
    system_prompt = prompt_data.get('system', '')
    user_prompt = prompt_data.get('user', '')
    
    # Combine everything into final context payload
    context_data = f"{user_prompt}\n\nFrom: {sender}\nSubject: {subject}\nBody: {body[:1500]}"
    
    # ✅ FIX: Enforce Qwen ChatML formatting so small local models honor the instruction block
    return (
        f"<|im_start|>system\n{system_prompt}\nYou must respond with a single, valid JSON object and nothing else.<|im_end|>\n"
        f"<|im_start|>user\n{context_data}<|im_end|>\n"
        f"<|im_start|>assistant\n"
    )


# ─── HELPER FUNCTIONS ─────────────────────────────────────────────────────

def _create_amount_pattern(body: str, amount: float) -> str:
    """Create regex pattern to find amount in similar emails."""
    amount_str = f"{amount:.2f}"
    if amount_str in body:
        idx = body.find(amount_str)
        context = body[max(0, idx - 40):min(len(body), idx + 40)]
        if "Purchase Amount:" in context:
            return r'Purchase Amount:\s*\$?(\d+\.\d{2})'
        elif "charged" in context.lower():
            return r'charged\s*\$?(\d+\.\d{2})'
        elif "Total:" in context:
            return r'Total:\s*\$?(\d+\.\d{2})'
        elif "purchase of" in context.lower():
            return r'purchase of\s*\$?(\d+\.\d{2})'
    return r'\$\s*(\d+\.\d{2})'


def _create_vendor_pattern(body: str, vendor: str) -> str:
    """Create regex pattern to find vendor in similar emails."""
    if vendor and vendor in body:
        idx = body.find(vendor)
        context = body[max(0, idx - 50):min(len(body), idx + 30)]
        if "Transaction Description:" in context:
            return r'Transaction Description:\s*(.+?)(?:\n|$)'
        elif "Merchant:" in context:
            return r'Merchant:\s*(.+?)(?:\n|$)'
        elif "at " in context.lower():
            return r'at\s+([A-Z][A-Za-z0-9\-\& ]+?)(?:\s+on\s|\.|$)'
        elif "towards" in context.lower():
            return r'towards\s+(.+?)(?:\.|\n|$)'
    return r''


def _is_learning_enabled() -> bool:
    return os.getenv('GMAIL_SELF_LEARN', 'true').lower() == 'true'


def _get_max_learn_patterns() -> int:
    try:
        return int(os.getenv('GMAIL_MAX_LEARN_PATTERNS', '1000'))
    except ValueError:
        return 1000


# ─── NODE FACTORY ──────────────────────────────────────────────────────────

_structured_cache = get_pattern_cache()
_sender_cache = SenderCache()


def create_classify_node(llm_client):
    """Create the classification node for the Gmail processing graph."""

    def classify_email(state: GmailState) -> Dict:
        logger.info("gmail.classify › classifying emails")
        classified = []
        errors = []
        
        # Get prompt manager for category actions (encrypted)
        prompt_manager = get_prompt_manager()
        
        # Get category config (for backward compatibility, but now using prompt_manager)
        config = get_category_config()
        learner = get_prompt_learner()

        for msg in state.get("raw_messages", []):
            try:
                # ── Raw fields ────────────────────────────────────────────────
                raw_sender = get_header(msg, "From")
                raw_subject = get_header(msg, "Subject")
                raw_body = get_email_body(msg, 2000)
                has_att = has_attachment(msg)

                # ── STEP 1: Pre-process ──────────────────────────────────────
                email_data = preprocess_email(
                    msg=msg,
                    raw_subject=raw_subject,
                    raw_sender=raw_sender,
                    raw_body=_normalize_table_body(raw_body),
                )

                sender = email_data["sender"]
                subject = email_data["subject"]
                body = email_data["body"]
                is_fwd = email_data["is_forwarded"]

                # Mask sender for logging
                masked_sender = mask_sender(sender)
                
                logger.debug(
                    f"🔍 Preprocessed msg {msg.get('id','?')}: sender={masked_sender} "
                    f"subject={subject[:60]!r} has_attachment={has_att} is_forwarded={is_fwd}"
                )
                logger.debug(f"🔍 Body (first 300 chars): {sanitize_for_logs(body[:300])}")

                if is_fwd:
                    original_sender = email_data.get('original_sender', '')
                    masked_original = mask_sender(original_sender) if original_sender else 'Unknown'
                    logger.info(f"📨 Forwarded resolved: {masked_original} → {masked_sender}")

                # ── STEP 1.5: User-taught rules (always win — a human said so) ─
                user_hit = check_user_rules(sender, subject, body)
                if user_hit:
                    primary_category = user_hit["category"]
                    action = user_hit["action"].lower()
                    requires_action = prompt_manager.get_requires_action(primary_category)

                    amount, vendor, date, card_last4, description = 0.0, "", "", "0000", ""
                    if primary_category == "FINANCE_TRANSACTION" and action == "generate":
                        amount = extract_amount_from_text(body)
                        vendor = extract_vendor_from_description(body) or extract_vendor_from_text(body)
                        description = f"{vendor} — {subject}" if vendor else subject

                    logger.info(
                        f"👤 User rule hit ({user_hit['confidence']}): {masked_sender} → "
                        f"{primary_category}/{action} [rule={user_hit['rule_id']}]"
                    )
                    classified.append({
                        "id": msg["id"],
                        "msg": msg,
                        "has_attachment": has_att,
                        "is_forwarded": is_fwd,
                        "importance": "important" if action in ("keep", "generate") else False,
                        "category": primary_category.lower(),
                        "primary_category": primary_category,
                        "subcategory": "",
                        "action": action,
                        "vendor": vendor,
                        "amount": amount,
                        "date": date,
                        "card_last4": card_last4,
                        "description": description,
                        "requires_action": requires_action,
                        "priority": "medium",
                        "reason": f"user_rule_hit ({user_hit['confidence']}, rule={user_hit['rule_id']})",
                    })
                    continue

                # ── STEP 2: Pattern cache ─────────────────────────────────────
                pattern, extraction = _structured_cache.get(sender, subject, body)
                logger.debug(
                    f"📐 Pattern cache lookup → pattern={'hit' if pattern else 'miss'}, "
                    f"extraction={extraction}"
                )

                if pattern and extraction.success and extraction.amount > 0:
                    logger.info(f"📐 Pattern cache hit: {extraction.vendor} ${extraction.amount} for {masked_sender}")
                    classified.append({
                        "id": msg["id"],
                        "msg": msg,
                        "has_attachment": has_att,
                        "is_forwarded": is_fwd,
                        "importance": "important",
                        "category": "bank_transaction",
                        "primary_category": "FINANCE_TRANSACTION",
                        "subcategory": "banking",
                        "action": "generate",
                        "vendor": extraction.vendor,
                        "amount": extraction.amount,
                        "date": extraction.date,
                        "card_last4": extraction.card_last4,
                        "description": f"{extraction.vendor} ${extraction.amount:.2f}" if extraction.vendor else f"${extraction.amount:.2f}",
                        "requires_action": True,
                        "priority": "medium",
                        "reason": "structured_pattern_hit",
                    })
                    continue

                # ── STEP 3: LLM classification ──────────────────────────────
                logger.info(f"🤖 LLM classifying: {masked_sender} / {subject[:50]}")
                
                # Build prompt using PromptManager (encrypted templates)
                prompt = _build_classification_prompt(sender, subject, body)
                logger.debug(f"🤖 LLM prompt ({len(prompt)} chars) source: bank/fallback")
                
                response = llm_client.generate(prompt)
                
                # ✅ FIX: Elevated level from logger.debug to logger.info to make response strings transparent
                logger.info(f"🔮 [LLM RAW RESPONSE]: {response!r}")
                
                # ✅ FIX: Clean markdown code blocks if leaked by the local model engine
                if isinstance(response, str):
                    if response.strip().startswith("```json"):
                        response = response.split("```json")[-1].split("```")[0].strip()
                    elif response.strip().startswith("```"):
                        response = response.split("```")[1].split("```")[0].strip()
                
                data = parse_json_response(response)
                logger.debug(f"🤖 Parsed LLM JSON: {data}")
                
                # ── Parse LLM response ───────────────────────────────────────
                action = data.get('action', 'UNKNOWN')
                category = data.get('category', 'UNKNOWN')
                reason = data.get('reason', 'No reason')
                
                primary_category = data.get("category") or data.get("primary_category") or "OTHER"
                primary_category = str(primary_category).strip().upper()
                confidence = data.get("confidence", 0.5)
                llm_reason = data.get("reason", "")
                
                # ── Extract amount/vendor ────────────────────────────────────
                amount = 0.0
                vendor = ""
                date = ""
                card_last4 = "0000"
                description = ""

                if primary_category == "FINANCE_TRANSACTION":
                    try:
                        amount = float(data.get("amount", 0) or 0)
                    except (ValueError, TypeError):
                        amount = 0.0

                    vendor = str(data.get("vendor", "") or "").strip()
                    date = str(data.get("date", "") or "").strip()
                    card_last4 = str(data.get("card_last4", "") or "").strip() or "0000"

                    if amount <= 0:
                        amount = extract_amount_from_text(body)
                    if not vendor:
                        vendor = extract_vendor_from_description(body) or extract_vendor_from_text(body)

                    description = f"{vendor} — {subject}" if vendor else subject
                else:
                    amount = 0.0
                    vendor = ""
                    date = ""
                    card_last4 = "0000"
                    description = ""

                # ── STEP 4: CODE DECIDES ACTION ──────────────────────────────
                action = prompt_manager.get_default_action(primary_category)
                requires_action = prompt_manager.get_requires_action(primary_category)
                
                # Fallback to config if prompt_manager doesn't have it
                if action == 'KEEP' and primary_category == 'FINANCE_TRANSACTION':
                    action = 'GENERATE'
                    requires_action = False
                
                logger.debug(
                    f"⚙️ Action decision for category={primary_category}: "
                    f"default_action={action}, requires_action={requires_action}"
                )

                if action == "DELETE":
                    logger.debug("⚙️ Overriding DELETE → READ")
                    action = "READ"

                is_important = action in ("KEEP", "GENERATE")

                # ─── CLASSIFICATION LOG (with masked sender) ──────────────
                logger.info(f"📧 {msg['id'][:10]}… → {primary_category} → {action.lower()} (conf: {confidence:.2f}) for {masked_sender}")
                
                if primary_category == "FINANCE_TRANSACTION":
                    if amount > 0:
                        logger.info(f"   💰 Amount: ${amount:.2f} at {vendor}")
                    else:
                        logger.info(f"   ⚠️  FINANCE_TRANSACTION but amount=0")
                else:
                    if amount > 0:
                        logger.info(f"   ⚠️  Amount ${amount:.2f} but category={primary_category} (cleared)")
                    if vendor:
                        logger.info(f"   ⚠️  Vendor '{vendor}' but category={primary_category} (cleared)")

                # ── STEP 5: Learn ─────────────────────────────────────────────
                learning_enabled = _is_learning_enabled()
                max_patterns = _get_max_learn_patterns()

                logger.debug(
                    f"🧠 Learning check: enabled={learning_enabled}, amount={amount}, "
                    f"vendor={vendor!r}, max_patterns={max_patterns}"
                )
                if learning_enabled and amount > 0 and vendor:
                    stats = _structured_cache.get_stats()
                    if stats.get('total_patterns', 0) < max_patterns:
                        amount_pattern = _create_amount_pattern(body, amount)
                        vendor_pattern = _create_vendor_pattern(body, vendor)
                        logger.debug(
                            f"🧠 Learning new pattern: amount_pattern={amount_pattern!r}, "
                            f"vendor_pattern={vendor_pattern!r}"
                        )
                        _structured_cache.learn_pattern(
                            sender=sender, subject=subject, body=body,
                            amount_pattern=amount_pattern, vendor_pattern=vendor_pattern,
                        )
                    else:
                        logger.debug("🧠 Skipping pattern learning: max_patterns reached")

                # ── STEP 6: Self-learning prompt builder ─────────────────────
                if primary_category and action:
                    try:
                        logger.debug(
                            f"📚 Feeding self-learning prompt builder: "
                            f"sender={masked_sender}, category={primary_category}, action={action.lower()}"
                        )
                        learner.learn_from_email(
                            sender=sender,
                            category=primary_category,
                            action=action.lower(),
                            amount=amount,
                            vendor=vendor,
                            date=date,
                            subject=subject,
                            body=body
                        )
                    except Exception as e:
                        logger.warning(f"Self-learning failed: {e}")

                classified.append({
                    "id": msg["id"],
                    "msg": msg,
                    "has_attachment": has_att,
                    "is_forwarded": is_fwd,
                    "importance": "important" if is_important else False,
                    "category": primary_category.lower(),
                    "primary_category": primary_category,
                    "subcategory": "",
                    "action": action.lower(),
                    "vendor": vendor,
                    "amount": amount,
                    "date": date,
                    "card_last4": card_last4,
                    "description": description,
                    "requires_action": requires_action,
                    "priority": "medium",
                    "reason": f"llm: {llm_reason} (conf: {confidence:.2f})",
                })

            except Exception as e:
                logger.error(f"Classify error {msg.get('id','?')[:10]}: {e}", exc_info=True)
                errors.append(str(e))
                classified.append({
                    "id": msg.get("id", ""),
                    "msg": msg,
                    "has_attachment": False,
                    "is_forwarded": False,
                    "importance": "important",
                    "category": "other",
                    "primary_category": "OTHER",
                    "subcategory": "",
                    "action": "keep",
                    "vendor": "", "amount": 0, "date": "",
                    "card_last4": "0000", "description": "",
                    "requires_action": True,
                    "priority": "low",
                    "reason": f"error: {e}",
                })

        # Get stats from prompt manager
        pm_stats = prompt_manager.get_stats()
        logger.info(f"📊 PromptManager: {pm_stats['lookup_size']} domains mapped, {pm_stats['template_cache_size']} templates")
        
        stats = _structured_cache.get_stats()
        logger.info(f"📊 Cache: {stats.get('total_patterns', 0)} patterns")
        
        learner_stats = learner.get_stats()
        logger.info(f"📚 Self-Learning: {learner_stats.get('total_domains', 0)} domains, {learner_stats.get('total_emails_learned', 0)} emails")
        
        return {"classified": classified, "errors": errors}

    return classify_email
