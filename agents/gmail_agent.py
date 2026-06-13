# ai_agent/agents/gmail_agent.py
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
from .encrypted_token_manager import get_gmail_token, save_gmail_token

logger = logging.getLogger(__name__)

class GmailAgent:
    """Agent for processing Gmail emails"""
    
    SCOPES = ['https://www.googleapis.com/auth/gmail.modify']
    
    def __init__(self, settings, llm_client, account_email=None, credentials_path=None):
        self.settings = settings
        self.llm_client = llm_client
        self.account_email = account_email
        self.credentials_path = credentials_path
        self.service = None
        self._authenticate()
    
    def _authenticate(self):
        """Authenticate with Gmail API using secure JSON token structure"""
        creds = None
        
        # Use the passed credentials path or fallback to account email based path
        if self.credentials_path:
            creds_path = Path(self.credentials_path).expanduser()
        else:
            creds_path = Path(f"/home/john/.ai_agent/credentials/{self.account_email}_secret.json")
        
        # Token path based on account email
        token_path = Path(f"/home/john/.ai_agent/tokens/{self.account_email}.enc")
        
        # Try encrypted token first
        encrypted_token = get_gmail_token(self.account_email)
        
        if encrypted_token:
            try:
                creds = Credentials.from_authorized_user_info(encrypted_token)
                logger.info(f"✅ Gmail credentials loaded from encrypted storage for {self.account_email}")
            except Exception as e:
                logger.warning(f"Error loading encrypted token: {e}")
        
        # Fallback to legacy file token (for migration)
        legacy_token_path = Path(f"/home/john/.ai_agent/tokens/{self.account_email}.json")
        if not creds and legacy_token_path.exists():
            try:
                creds = Credentials.from_authorized_user_file(str(legacy_token_path), self.SCOPES)
                logger.info("Gmail credentials loaded from legacy token JSON (fallback)")
                # Migrate to encrypted storage
                if creds:
                    token_info = {
                        'token': creds.token,
                        'refresh_token': creds.refresh_token,
                        'token_uri': creds.token_uri,
                        'client_id': creds.client_id,
                        'client_secret': creds.client_secret,
                        'scopes': creds.scopes,
                    }
                    save_gmail_token(self.account_email, token_info)
                    logger.info(f"✅ Migrated token to encrypted storage for {self.account_email}")
            except Exception as e:
                logger.warning(f"Error loading legacy token: {e}")
        
        # If no valid credentials, execute explicit OAuth interactive/refresh sequence
        if not creds or not creds.valid:
            try:
                if creds and creds.expired and creds.refresh_token:
                    creds.refresh(Request())
                    logger.info("Gmail credentials refreshed")
                else:
                    if not creds_path.exists():
                        logger.error(f"❌ Credentials file not found: {creds_path}")
                        logger.error(f"   Please download OAuth client secret JSON from Google Cloud Console")
                        logger.error(f"   Save as: {creds_path}")
                        return
                    
                    flow = InstalledAppFlow.from_client_secrets_file(
                        str(creds_path), self.SCOPES)
                    creds = flow.run_local_server(port=8080)
                    logger.info("Gmail authentication completed on port 8080")
                
                # Save to encrypted storage
                token_info = {
                    'token': creds.token,
                    'refresh_token': creds.refresh_token,
                    'token_uri': creds.token_uri,
                    'client_id': creds.client_id,
                    'client_secret': creds.client_secret,
                    'scopes': creds.scopes,
                }
                save_gmail_token(self.account_email, token_info)
                logger.info(f"✅ Saved encrypted token for {self.account_email}")
                
            except Exception as e:
                logger.error(f"Authentication failed: {e}")
                return
        
        try:
            self.service = build('gmail', 'v1', credentials=creds)
            logger.info("Gmail service initialized successfully")
        except Exception as e:
            logger.error(f"Failed to build Gmail service: {e}")
    
    def process_emails(self, max_results: int = 50) -> Dict[str, Any]:
        # ... (keep existing process_emails method)
        if not self.service:
            return {
                "status": "error",
                "message": "Gmail service not authenticated",
                "processed": 0,
                "marked_read": 0
            }
        
        try:
            results = self.service.users().messages().list(
                userId='me', labelIds=['INBOX'], q='is:unread', maxResults=max_results
            ).execute()
            
            messages = results.get('messages', [])
            
            if not messages:
                return {
                    "status": "success",
                    "message": "No unread emails found",
                    "processed": 0,
                    "marked_read": 0
                }
            
            processed_count = 0
            non_important_count = 0
            
            for message in messages:
                try:
                    msg = self.service.users().messages().get(
                        userId='me', id=message['id']
                    ).execute()
                    
                    importance = self._analyze_importance(msg)
                    
                    if not importance.get('is_important', False):
                        self.service.users().messages().modify(
                            userId='me', id=message['id'],
                            body={'removeLabelIds': ['UNREAD']}
                        ).execute()
                        non_important_count += 1
                    
                    processed_count += 1
                    
                except HttpError as e:
                    logger.error(f"Error processing message {message['id']}: {e}")
                    continue
            
            return {
                "status": "success",
                "processed": processed_count,
                "marked_read": non_important_count,
                "message": f"Processed {processed_count} emails, marked {non_important_count} as read"
            }
            
        except HttpError as e:
            logger.error(f"Gmail API error: {e}")
            return {
                "status": "error",
                "message": str(e),
                "processed": 0,
                "marked_read": 0
            }
    
    def _analyze_importance(self, message: Dict[str, Any]) -> Dict[str, Any]:
        # ... (keep existing method)
        if not self.llm_client:
            return {"is_important": True, "reason": "LLM unavailable, marking as important"}
        
        try:
            headers = {}
            if 'payload' in message and 'headers' in message['payload']:
                for header in message['payload']['headers']:
                    headers[header['name']] = header['value']
            
            subject = headers.get('Subject', 'No Subject')
            sender = headers.get('From', 'Unknown Sender')
            body = self._get_email_body(message)
            
            prompt = f"""Analyze if this email is important or not. 
            Important emails are from real people, work-related, urgent matters, or personal communications.
            Non-important emails are newsletters, promotions, automated notifications, social media updates.
            
            From: {sender}
            Subject: {subject}
            Body preview: {body[:500]}
            
            Respond with a JSON: {{"is_important": true/false, "reason": "brief explanation"}}
            """
            
            response = self.llm_client.generate(prompt)
            
            if 'true' in response.lower() and 'is_important' in response.lower():
                return {"is_important": True, "reason": response[:200]}
            elif 'false' in response.lower() and 'is_important' in response.lower():
                return {"is_important": False, "reason": response[:200]}
            else:
                return {"is_important": True, "reason": "Could not determine, marking as important"}
                
        except Exception as e:
            logger.error(f"Error analyzing importance: {e}")
            return {"is_important": True, "reason": f"Error in analysis: {str(e)[:100]}"}
    
    def _get_email_body(self, message: Dict[str, Any]) -> str:
        # ... (keep existing method)
        body = ""
        try:
            if 'payload' in message:
                if 'parts' in message['payload']:
                    for part in message['payload']['parts']:
                        if part.get('mimeType') == 'text/plain':
                            if 'data' in part.get('body', {}):
                                body = part['body']['data']
                                break
                elif 'body' in message['payload'] and 'data' in message['payload']['body']:
                    body = message['payload']['body']['data']
            
            if body:
                body = base64.urlsafe_b64decode(body).decode('utf-8', errors='ignore')
        except Exception as e:
            logger.error(f"Error extracting email body: {e}")
            body = ""
        
        return body[:1000]
    
    def get_unread_count(self) -> int:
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
