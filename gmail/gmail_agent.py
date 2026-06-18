# ai_agent/gmail/gmail_agent.py
"""
Gmail agent - uses LLM with encrypted few-shot examples for classification.
"""

import os
import json
import base64
import logging
import pickle
from typing import List, Dict, Optional, Any
from pathlib import Path
from datetime import datetime
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

logger = logging.getLogger(__name__)


class GmailAgent:
    """Agent for processing Gmail emails using LLM classification."""
    
    SCOPES = ['https://www.googleapis.com/auth/gmail.modify']
    
    def __init__(self, settings, llm_client=None):
        self.settings = settings
        self._llm_client = llm_client
        self.service = None
        self._authenticate()
    
    def _authenticate(self):
        """Authenticate with Gmail API."""
        creds = None
        token_path = Path(self.settings.gmail_token)
        creds_path = Path(self.settings.gmail_credentials)
        
        if token_path.suffix == '.json' and not token_path.exists():
            legacy_pickle_path = token_path.with_suffix('.pickle')
            if legacy_pickle_path.exists():
                try:
                    logger.info(f"Migrating legacy session data from {legacy_pickle_path.name} to JSON format...")
                    with open(legacy_pickle_path, 'rb') as old_token:
                        creds = pickle.load(old_token)
                    if creds and creds.valid:
                        with open(token_path, 'w') as new_token:
                            new_token.write(creds.to_json())
                        legacy_pickle_path.unlink()
                        logger.info("Session state migrated to JSON safely.")
                except Exception as e:
                    logger.warning(f"Could not convert legacy pickle configuration: {e}")
                    creds = None
        
        if token_path.exists():
            try:
                creds = Credentials.from_authorized_user_file(str(token_path), self.SCOPES)
                logger.info("Gmail credentials loaded from token JSON")
            except Exception as e:
                logger.warning(f"Error loading token from JSON: {e}")
        
        if not creds or not creds.valid:
            try:
                if creds and creds.expired and creds.refresh_token:
                    creds.refresh(Request())
                    logger.info("Gmail credentials refreshed")
                else:
                    if not creds_path.exists():
                        logger.error(f"Credentials file not found: {creds_path}")
                        return
                    flow = InstalledAppFlow.from_client_secrets_file(str(creds_path), self.SCOPES)
                    creds = flow.run_local_server(port=8080)
                    logger.info("Gmail authentication completed")
                
                with open(token_path, 'w') as token:
                    token.write(creds.to_json())
                    logger.info("Saved fresh session context to token JSON")
            except Exception as e:
                logger.error(f"Authentication failed: {e}")
                return
        
        try:
            self.service = build('gmail', 'v1', credentials=creds)
            logger.info("Gmail service initialized successfully")
        except Exception as e:
            logger.error(f"Failed to build Gmail service: {e}")
    
    def fetch_unread(self, max_results: int = 50) -> List[Dict]:
        """Fetch unread messages."""
        if not self.service:
            return []
        try:
            results = self.service.users().messages().list(
                userId='me', labelIds=['INBOX'], q='is:unread', maxResults=max_results
            ).execute()
            messages = results.get('messages', [])
            
            full_messages = []
            for msg in messages:
                try:
                    full = self.service.users().messages().get(
                        userId='me', id=msg['id']
                    ).execute()
                    full_messages.append(full)
                except Exception as e:
                    logger.error(f"Error fetching message {msg['id']}: {e}")
            return full_messages
        except Exception as e:
            logger.error(f"Error fetching messages: {e}")
            return []
    
    def _extract_sender(self, msg: Dict) -> str:
        """Extract sender email from message."""
        for header in msg.get('payload', {}).get('headers', []):
            if header.get('name') == 'From':
                return header.get('value', '')
        return ''
    
    def _extract_subject(self, msg: Dict) -> str:
        """Extract subject from message."""
        for header in msg.get('payload', {}).get('headers', []):
            if header.get('name') == 'Subject':
                return header.get('value', 'No Subject')
        return 'No Subject'
    
    def _get_email_body(self, msg: Dict, max_length: int = 1500) -> str:
        """Extract email body from message."""
        body = ''
        try:
            if 'payload' in msg:
                if 'parts' in msg['payload']:
                    for part in msg['payload']['parts']:
                        if part.get('mimeType') == 'text/plain':
                            if 'data' in part.get('body', {}):
                                body = part['body']['data']
                                break
                elif 'body' in msg['payload'] and 'data' in msg['payload']['body']:
                    body = msg['payload']['body']['data']
            
            if body:
                body = base64.urlsafe_b64decode(body).decode('utf-8', errors='ignore')
        except Exception as e:
            logger.error(f"Error extracting email body: {e}")
            body = ''
        
        return body[:max_length]
    
    def _classify_with_llm(self, sender: str, subject: str, body: str) -> Dict:
        """Classify email using LLM with encrypted few-shot examples."""
        try:
            from .classify import _CLASSIFICATION_SYSTEM_PROMPT, _FEW_SHOT_EXAMPLES
            from .helpers import parse_json_response
            
            # Build examples text
            examples_text = ""
            for ex in _FEW_SHOT_EXAMPLES:
                email = ex.get("email", {})
                output = ex.get("output", {})
                examples_text += f"Email: From={email.get('from', '')} Subject=\"{email.get('subject', '')}\" Body=\"{email.get('body', '')[:120]}\"\n"
                examples_text += f"Output: {json.dumps(output)}\n\n"
            
            # Build prompt
            prompt = f"""{_CLASSIFICATION_SYSTEM_PROMPT}

Examples:
{examples_text}

Now classify this email:
From: {sender[:200]}
Subject: {subject[:200]}
Body: {body[:1500]}

Output:"""

            # Get LLM response
            if not self._llm_client:
                logger.warning("No LLM client available - using fallback")
                return {"action": "keep", "primary_category": "OTHER", "subcategory": "uncategorized", "requires_action": True}
            
            response = self._llm_client.generate(prompt)
            data = parse_json_response(response)
            
            # Extract classification
            requires_action = data.get("requires_action", True)
            primary_category = data.get("primary_category", "OTHER")
            subcategory = data.get("subcategory", "uncategorized")
            
            # Map to action
            always_read = ["SPAM_ABUSE", "SALES_MARKETING", "AUTOMATED", "SOCIAL_MEDIA"]
            finance_read = ["investments", "receipts", "subscriptions", "billing"]
            
            if primary_category in always_read:
                action = "read"
            elif primary_category == "FINANCE" and subcategory in finance_read:
                action = "read"
            else:
                action = "read" if not requires_action else "keep"
            
            logger.info(f"🤖 LLM: {primary_category}/{subcategory} -> action={action}")
            
            return {
                "action": action,
                "primary_category": primary_category,
                "subcategory": subcategory,
                "requires_action": requires_action,
                "reason": data.get("reason", "")
            }
            
        except Exception as e:
            logger.error(f"LLM classification error: {e}")
            # Safe fallback - keep unread
            return {
                "action": "keep",
                "primary_category": "OTHER",
                "subcategory": "uncategorized",
                "requires_action": True,
                "reason": f"error: {str(e)}"
            }
    
    def _classify_email(self, sender: str, subject: str, body: str) -> Dict:
        """Classify email using LLM (no hardcoded patterns)."""
        return self._classify_with_llm(sender, subject, body)
    
    def process_emails(self, max_results: int = 50) -> Dict[str, Any]:
        """Process emails using LLM classification."""
        if not self.service:
            return {"status": "error", "message": "Gmail not authenticated", "processed": 0, "marked_read": 0}
        
        raw_messages = self.fetch_unread(max_results)
        if not raw_messages:
            return {"status": "success", "message": "No unread emails found", "processed": 0, "marked_read": 0}
        
        marked_read = 0
        processed = 0
        
        for msg in raw_messages:
            processed += 1
            try:
                sender = self._extract_sender(msg)
                subject = self._extract_subject(msg)
                body = self._get_email_body(msg, 1500)
                
                result = self._classify_email(sender, subject, body)
                action = result.get("action", "keep")
                
                if action == "read":
                    try:
                        api_result = self.service.users().messages().modify(
                            userId="me", id=msg["id"], body={"removeLabelIds": ["UNREAD"]}
                        ).execute()
                        marked_read += 1
                        logger.info(f"📖 READ: {subject[:50]} ({result.get('primary_category', '')}/{result.get('subcategory', '')})")
                        logger.info(f"   API Response: {api_result.get('id', '')} - Labels: {api_result.get('labelIds', [])}")
                    except Exception as e:
                        logger.error(f"❌ Failed to mark as READ: {e}")
                        # Don't increment marked_read
                else:
                    logger.info(f"📌 KEPT: {subject[:50]} ({result.get('primary_category', '')}/{result.get('subcategory', '')})")
                    
            except Exception as e:
                logger.error(f"Error processing: {msg.get('id', '')}: {e}")
                continue
        
        return {
            "status": "success",
            "processed": processed,
            "marked_read": marked_read,
            "message": f"Processed {processed}, marked {marked_read} as read"
        }
    
    def get_unread_count(self) -> int:
        """Get count of unread emails."""
        if not self.service:
            return 0
        try:
            results = self.service.users().messages().list(
                userId='me', labelIds=['INBOX'], q='is:unread'
            ).execute()
            return len(results.get('messages', []))
        except Exception as e:
            logger.error(f"Error getting unread count: {e}")
            return 0


__all__ = ['GmailAgent']
