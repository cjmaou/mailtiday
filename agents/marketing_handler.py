# ai_agent/agents/marketing_handler.py

from .bank_base_handler import BaseBankHandler
import json
import re
import logging
from datetime import datetime

logger = logging.getLogger(__name__)

_MARKETING_PROMPT = """Analyze this email and determine if it's marketing/promotional content that should be marked as read (archived) without user interaction.

Email details:
From: {sender}
Subject: {subject}
Body preview: {body}

Return ONLY a valid JSON object with these exact keys:
{{
  "is_marketing": <true/false>,
  "confidence": <0.0 to 1.0>,
  "reason": "<brief explanation>",
  "action": "<archive|keep>"
}}

Rules for marketing classification (is_marketing = true):
- Newsletters and promotional emails
- Course enrollment deadlines and reminders
- Sales and discount offers
- Webinar invitations and event promotions
- Product announcements and updates
- Automated marketing sequences
- "Last chance", "limited time", "enrollment closing" messages
- Educational content designed to sell a product
- Emails with "Click here to join", "Register now", "Sign up" calls-to-action
- Emails from individuals promoting courses/coaching (e.g., Manuel, Chris, etc.)

Rules for non-marketing (is_marketing = false):
- Personal correspondence from real people (non-promotional)
- Transaction receipts and bank alerts
- Important account notifications
- Work-related communications
- Direct replies from customer service to specific inquiries

Action mapping:
- If is_marketing = true: action = "archive" (mark as read)
- If is_marketing = false: action = "keep" (leave unread)

Return ONLY the JSON object, no explanation."""


class MarketingHandler(BaseBankHandler):
    """Handler for marketing/promotional emails to mark them as read."""
    
    def __init__(self):
        super().__init__()
        self.bank_name = "Marketing Email Handler"
        # Broad patterns to catch marketing emails
        self.marketing_patterns = [
            # Common marketing sender domains
            r'@(?:mail\.)?[a-z]+\.(?:com|net|io|co|org)',
            r'@(?:newsletter|marketing|promo|updates)\.',
            r'@(?:substack|medium|beehiiv|convertkit|mailchimp|sendgrid|hubspot)\.',
        ]
        
        # Keywords that strongly suggest marketing content
        self.marketing_keywords = [
            r'enrollment', r'register', r'webinar', r'workshop', r'course',
            r'newsletter', r'unsubscribe', r'promo', r'discount', r'sale',
            r'limited time', r'last chance', r'click here', r'join us',
            r'early bird', r'special offer', r'exclusive', r'don\'t miss',
            r'free training', r'live event', r'bonus', r'upgrade',
            r'congratulations.*you.*qualified', r'you\'re invited',
            r'claim your', r'reserve your spot', r'[0-9]+% off',
            r'closes tonight', r'hours left', r'final hours', r'enrollment.*closes',
            r'count down to', r'double your confidence', r'speaking confidence',
        ]
    
    def can_handle(self, sender: str, subject: str, body: str) -> bool:
        """Check if this email is likely marketing content."""
        combined = f"{subject} {body[:500]}".lower()
        
        # Check for unsubscribe links (strong indicator)
        if 'unsubscribe' in combined:
            logger.debug("Found unsubscribe link - marketing detected")
            return True
        
        # Check for marketing keywords
        for keyword in self.marketing_keywords:
            if re.search(keyword, combined, re.IGNORECASE):
                logger.debug(f"Marketing keyword matched: {keyword}")
                return True
        
        # Check for call-to-action patterns (strong indicators)
        cta_patterns = [
            r'click here', r'sign up', r'register now', r'join now',
            r'get started', r'claim your', r'reserve your', r'buy now',
            r'enroll now', r'secure your spot',
        ]
        for pattern in cta_patterns:
            if re.search(pattern, combined, re.IGNORECASE):
                logger.debug(f"CTA pattern matched: {pattern}")
                return True
        
        # Check for urgency words with marketing context
        urgency_words = ['urgent', 'last chance', 'final', 'closes', 'deadline', 'hours left']
        for word in urgency_words:
            if word in combined:
                # Look for enrollment/registration context
                if any(ctx in combined for ctx in ['enroll', 'register', 'join', 'course', 'program']):
                    logger.debug(f"Urgency + context matched: {word}")
                    return True
        
        # Check if sender contains common marketing patterns
        for pattern in self.marketing_patterns:
            if re.search(pattern, sender.lower(), re.IGNORECASE):
                logger.debug(f"Marketing sender pattern matched: {pattern}")
                return True
        
        # Check for promotional subject lines
        promo_subject_patterns = [
            r'last chance', r'final call', r'hours left', r'enrollment',
            r'limited time', r'don\'t miss', r'act now',
        ]
        for pattern in promo_subject_patterns:
            if re.search(pattern, subject.lower(), re.IGNORECASE):
                logger.debug(f"Promo subject pattern matched: {pattern}")
                return True
        
        return False
    
    def llm_extract(self, sender: str, subject: str, body: str, llm_client) -> dict | None:
        """Use LLM to determine if email is marketing content."""
        try:
            # Truncate body to avoid token limits
            body_preview = body[:1500] if body else ""
            
            prompt = _MARKETING_PROMPT.format(
                sender=sender[:200],
                subject=subject[:200],
                body=body_preview
            )
            
            response = llm_client.generate(prompt)
            
            # Strip markdown fences if present
            clean = re.sub(r'```(?:json)?|```', '', response).strip()
            data = json.loads(clean)
            
            is_marketing = data.get("is_marketing", False)
            confidence = data.get("confidence", 0.0)
            reason = data.get("reason", "")
            action = data.get("action", "keep" if not is_marketing else "archive")
            
            # Only archive if high confidence
            if is_marketing and confidence >= 0.6:  # Lowered threshold
                result = {
                    "action": "archive",
                    "is_marketing": True,
                    "confidence": confidence,
                    "reason": reason,
                }
                logger.info(f"Marketing LLM decision: ARCHIVE - {reason}")
                return result
            elif is_marketing and confidence < 0.6:
                logger.info(f"Marketing LLM low confidence ({confidence}), keeping unread: {reason}")
                return {"action": "keep", "is_marketing": True, "confidence": confidence, "reason": reason}
            else:
                logger.info(f"Marketing LLM decision: KEEP - not marketing ({reason})")
                return {"action": "keep", "is_marketing": False, "confidence": confidence, "reason": reason}
                
        except Exception as e:
            logger.warning(f"Marketing LLM extract failed ({e}), falling back to regex")
            return None
    
    def extract_transaction(self, sender: str, subject: str, body: str) -> dict:
        """Regex fallback for marketing detection."""
        combined = f"{subject} {body[:500]}".lower()
        
        # Count marketing indicators
        marketing_score = 0
        
        # Check for unsubscribe (strong indicator)
        if 'unsubscribe' in combined:
            marketing_score += 3
        
        # Check each keyword
        for keyword in self.marketing_keywords:
            if re.search(keyword, combined, re.IGNORECASE):
                marketing_score += 1
        
        # Check for call-to-action patterns
        cta_patterns = [
            r'click here', r'sign up', r'register now', r'join now',
            r'get started', r'claim your', r'reserve your', r'buy now',
            r'enroll now', r'secure your spot',
        ]
        for pattern in cta_patterns:
            if re.search(pattern, combined, re.IGNORECASE):
                marketing_score += 2  # Higher weight for CTAs
        
        # Check for urgency
        urgency_patterns = [
            r'last chance', r'hours left', r'closes tonight', r'final call',
            r'limited time', r'enrollment.*closes', r'deadline',
        ]
        for pattern in urgency_patterns:
            if re.search(pattern, combined, re.IGNORECASE):
                marketing_score += 2
        
        # Check for sender patterns
        for pattern in self.marketing_patterns:
            if re.search(pattern, sender.lower(), re.IGNORECASE):
                marketing_score += 1
        
        # Check subject line for marketing indicators
        subject_lower = subject.lower()
        if any(word in subject_lower for word in ['last call', 'final', 'enrollment', 'limited']):
            marketing_score += 2
        
        # Decision based on score
        is_marketing = marketing_score >= 2
        confidence = min(0.6 + (marketing_score * 0.1), 0.95) if is_marketing else max(0.1, 1.0 - (marketing_score * 0.15))
        
        result = {
            "action": "archive" if is_marketing else "keep",
            "is_marketing": is_marketing,
            "confidence": confidence,
            "reason": f"Marketing score: {marketing_score}",
        }
        
        logger.info(f"Marketing regex decision: {result}")
        return result
    
    def get_bank_code(self) -> str:
        """Return a handler identifier."""
        return "MARKETING"


class DeadlineReminderHandler(MarketingHandler):
    """Specific handler for deadline reminder emails."""
    
    def __init__(self):
        super().__init__()
        self.bank_name = "Deadline Reminder Handler"
        self.deadline_patterns = [
            r'enrollment.*closes',
            r'last chance',
            r'final hours',
            r'deadline.*tonight',
            r'ends.*midnight',
            r'countdown',
            r'hours left',
            r'registration.*closing',
            r'closes tonight',
            r'final call',
        ]
    
    def can_handle(self, sender: str, subject: str, body: str) -> bool:
        """Check specifically for deadline reminders."""
        combined = f"{subject} {body[:500]}".lower()
        
        # Strong deadline indicators
        for pattern in self.deadline_patterns:
            if re.search(pattern, combined, re.IGNORECASE):
                logger.debug(f"Deadline pattern matched: {pattern}")
                return True
        
        # Check for urgency words with enrollment context
        urgency_words = ['urgent', 'last chance', 'final', 'closes', 'deadline', 'hours left']
        for word in urgency_words:
            if word in combined:
                # Check if paired with enrollment context
                enrollment_context = ['enroll', 'register', 'sign up', 'join', 'course', 'program']
                if any(ctx in combined for ctx in enrollment_context):
                    logger.debug(f"Urgency + enrollment context matched: {word}")
                    return True
        
        # Also check standard marketing patterns
        return super().can_handle(sender, subject, body)
    
    def get_bank_code(self) -> str:
        return "DEADLINE"