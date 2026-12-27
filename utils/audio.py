from __future__ import annotations
# utils/audio.py
import os
import logging
from pathlib import Path
from typing import List, Dict

logger = logging.getLogger(__name__)

def generate_audio_summary(classified_emails: List[Dict], output_dir: Path) -> Optional[Path]:
    """
    Generates an audio file summary of processed emails using gTTS (or fallback).
    """
    if not classified_emails:
        return None
        
    try:
        from gtts import gTTS
    except ImportError:
        logger.error("❌ gtts library not installed. Run: pip install gTTS")
        return None

    # Count categories for a clean narrative summary
    total = len(classified_emails)
    from gmail.category_config import get_category_config
    receipt_categories = set(get_category_config().get_generate_categories())
    finance_emails = [
        email for email in classified_emails
        if email.get("primary_category") in receipt_categories
    ]
    finance_count = len(finance_emails)
    other_count = total - finance_count
    
    # Build text narrative
    text = f"Hello. I have processed {total} new email messages. "
    if finance_count > 0:
        text += f"Found {finance_count} financial transactions requiring attention. "
    if other_count > 0:
        text += f"Categorized {other_count} other general updates. "
        
    # Summarize specific transactions if available
    if finance_emails:
        text += "Here are the receipt highlights: "
        for idx, email in enumerate(finance_emails[:3]):
            vendor = email.get("vendor", "Unknown Merchant")
            amount = email.get("amount", 0.0)
            text += f"Item {idx + 1}: {amount} dollars spent at {vendor}. "

    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        audio_path = output_dir / "email_summary.mp3"
        
        # Generate speech
        tts = gTTS(text=text, lang='en', slow=False)
        tts.save(str(audio_path))
        logger.debug(f"🔊 Audio summary report generated at {audio_path}")
        return audio_path
    except Exception as e:
        logger.error(f"❌ Failed to generate audio report: {e}")
        return None