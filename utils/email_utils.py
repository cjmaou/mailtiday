# ai_agent/utils/email_utils.py
import re
import email
import imaplib
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import List, Dict, Optional, Tuple
from dataclasses import dataclass
from datetime import datetime
import logging

logger = logging.getLogger(__name__)

@dataclass
class EmailMessage:
    """Data class for email messages"""
    message_id: str
    subject: str
    sender: str
    recipient: str
    date: datetime
    body: str
    is_read: bool = False
    labels: List[str] = None
    attachments: List[str] = None

class EmailProcessor:
    """Utility class for email processing operations"""
    
    def __init__(self, settings):
        self.settings = settings
        self.imap_server = "imap.gmail.com"
        self.smtp_server = "smtp.gmail.com"
    
    def extract_email_headers(self, message: Dict) -> Dict:
        """Extract and parse email headers"""
        headers = {}
        
        try:
            # Extract common headers
            header_fields = ['From', 'To', 'Subject', 'Date', 'Reply-To', 
                           'Message-ID', 'References', 'In-Reply-To']
            
            for field in header_fields:
                if field in message.get('payload', {}).get('headers', []):
                    headers[field.lower().replace('-', '_')] = message['payload']['headers'][field]
            
            # Parse date
            if 'date' in headers:
                try:
                    from email.utils import parsedate_to_datetime
                    headers['date_parsed'] = parsedate_to_datetime(headers['date'])
                except:
                    headers['date_parsed'] = datetime.now()
            
        except Exception as e:
            logger.error(f"Error extracting email headers: {e}")
        
        return headers
    
    def is_newsletter(self, sender: str, subject: str) -> bool:
        """Check if email is likely a newsletter"""
        newsletter_indicators = [
            'unsubscribe', 'newsletter', 'weekly digest', 
            'mailing list', 'no-reply', 'noreply', 
            'donotreply', 'do-not-reply'
        ]
        
        sender_lower = sender.lower()
        subject_lower = subject.lower()
        
        for indicator in newsletter_indicators:
            if indicator in sender_lower or indicator in subject_lower:
                return True
        
        return False
    
    def is_promotion(self, sender: str, subject: str) -> bool:
        """Check if email is likely a promotion"""
        promotion_indicators = [
            'sale', 'offer', 'discount', 'promo', 'coupon',
            'limited time', 'special offer', 'free shipping',
            '% off', 'save $', 'buy one get one'
        ]
        
        subject_lower = subject.lower()
        
        for indicator in promotion_indicators:
            if indicator in subject_lower:
                return True
        
        return False
    
    def is_social_media(self, sender: str) -> bool:
        """Check if email is from social media"""
        social_media_domains = [
            'facebook.com', 'twitter.com', 'instagram.com',
            'linkedin.com', 'tiktok.com', 'snapchat.com',
            'pinterest.com', 'reddit.com', 'youtube.com'
        ]
        
        sender_lower = sender.lower()
        
        for domain in social_media_domains:
            if domain in sender_lower:
                return True
        
        return False
    
    def extract_email_body_text(self, message: Dict) -> str:
        """Extract plain text from email body"""
        body = ""
        
        try:
            if 'payload' in message:
                # Handle different email structures
                if 'parts' in message['payload']:
                    for part in message['payload']['parts']:
                        if part.get('mimeType') == 'text/plain':
                            if 'data' in part.get('body', {}):
                                import base64
                                body = base64.urlsafe_b64decode(
                                    part['body']['data']
                                ).decode('utf-8', errors='ignore')
                                break
                elif 'body' in message['payload'] and 'data' in message['payload']['body']:
                    import base64
                    body = base64.urlsafe_b64decode(
                        message['payload']['body']['data']
                    ).decode('utf-8', errors='ignore')
        except Exception as e:
            logger.error(f"Error extracting email body: {e}")
        
        return body
    
    def clean_email_body(self, body: str) -> str:
        """Clean email body by removing quotes, signatures, etc."""
        if not body:
            return ""
        
        lines = body.split('\n')
        cleaned_lines = []
        
        for line in lines:
            # Skip common quoted/reply lines
            if line.strip().startswith('>'):
                continue
            # Skip signature indicators
            if line.strip() == '--' or line.strip() == 'Sent from my':
                break
            cleaned_lines.append(line)
        
        cleaned_body = '\n'.join(cleaned_lines).strip()
        
        # Remove extra whitespace
        cleaned_body = re.sub(r'\n\s*\n', '\n\n', cleaned_body)
        
        return cleaned_body
    
    def get_sender_domain(self, email_address: str) -> str:
        """Extract domain from email address"""
        try:
            # Extract email from format "Name <email@domain.com>"
            match = re.search(r'[\w\.-]+@([\w\.-]+)', email_address)
            if match:
                return match.group(1)
        except:
            pass
        return ""
    
    def categorize_sender_type(self, email_address: str) -> str:
        """Categorize sender type (personal, business, system, etc.)"""
        domain = self.get_sender_domain(email_address)
        
        # Check for common system/bot emails
        system_domains = ['google.com', 'microsoft.com', 'apple.com', 
                         'amazonaws.com', 'sendgrid.net', 'mailgun.org']
        
        if domain in system_domains:
            return "system"
        
        # Check for personal emails (gmail, yahoo, outlook, etc.)
        personal_domains = ['gmail.com', 'yahoo.com', 'hotmail.com', 
                           'outlook.com', 'aol.com', 'protonmail.com']
        
        if domain in personal_domains:
            return "personal"
        
        # Check for business emails (custom domains not in personal list)
        if '.' in domain and len(domain.split('.')) >= 2:
            return "business"
        
        return "unknown"
    
    def calculate_urgency_score(self, subject: str, body: str) -> float:
        """Calculate urgency score based on content"""
        urgency_score = 0.0
        
        urgent_keywords = [
            'urgent', 'asap', 'immediately', 'critical', 
            'important', 'action required', 'deadline', 
            'emergency', 'respond soon', 'time sensitive'
        ]
        
        text_to_check = (subject + ' ' + body).lower()
        
        for keyword in urgent_keywords:
            if keyword in text_to_check:
                urgency_score += 0.2
        
        # Check for exclamation marks
        exclamation_count = text_to_check.count('!')
        urgency_score += min(exclamation_count * 0.05, 0.3)
        
        # Check for all caps words
        words = subject.split()
        caps_count = sum(1 for word in words if word.isupper() and len(word) > 2)
        urgency_score += min(caps_count * 0.1, 0.2)
        
        return min(urgency_score, 1.0)