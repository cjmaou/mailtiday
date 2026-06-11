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
        self.credentials_path = credentials_path
        self.service = None
        self._authenticate()
    
    def _authenticate(self):
        """Authenticate with Gmail API using secure JSON token structure"""
        creds = None
        
        token_path = Path(self.settings.gmail_token)
        creds_path = Path(self.credentials_path) if self.credentials_path else Path(self.settings.gmail_credentials)
        
        # Backwards-compatibility fallback block:
        # If config is expecting a .json token but only a legacy .pickle token exists,
        # extract, safely migrate the state to .json format, and clean up the old pickle.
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
                        logger.info("Session state migrated to JSON safely. Removed legacy pickle file.")
                except Exception as e:
                    logger.warning(f"Could not convert legacy pickle configuration format: {e}")
                    creds = None

        # Standard Authentication Loop utilizing native JSON-based authorized user storage
        # Try encrypted token first
        creds = None
        encrypted_token = get_gmail_token(self.account_email)
        
        if encrypted_token:
            try:
                creds = Credentials.from_authorized_user_info(encrypted_token)
                logger.info(f"✅ Gmail credentials loaded from encrypted storage for {self.account_email}")
            except Exception as e:
                logger.warning(f"Error loading encrypted token: {e}")
        
        # Fallback to file token (for migration)
        if not creds and token_path.exists():
            try:
                creds = Credentials.from_authorized_user_file(str(token_path), self.SCOPES)
                logger.info("Gmail credentials loaded from token JSON (fallback)")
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
                logger.warning(f"Error loading token from JSON: {e}")
                creds = None
        
        # If no valid credentials, execute explicit OAuth interactive/refresh sequence
        if not creds or not creds.valid:
            try:
                if creds and creds.expired and creds.refresh_token:
                    creds.refresh(Request())
                    logger.info("Gmail credentials refreshed")
                else:
                    if not creds_path.exists():
                        logger.error(f"Credentials file not found: {creds_path}")
                        logger.info("Please download credentials.json from Google Cloud Console")
                        return
                    
                    flow = InstalledAppFlow.from_client_secrets_file(
                        str(creds_path), self.SCOPES)
                    # CHANGED: Use port 8080 instead of dynamic port 0
                    creds = flow.run_local_server(port=8080)
                    logger.info("Gmail authentication completed on port 8080")
                
                # 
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
                
                # Also save to file for backward compatibility (optional)
                with open(token_path, 'w') as token:
                    token.write(creds.to_json())
                    logger.info("Saved fallback token JSON")
                    
            except Exception as e:
                logger.error(f"Authentication failed: {e}")
                return
        
        try:
            self.service = build('gmail', 'v1', credentials=creds)
            logger.info("Gmail service initialized successfully")
        except Exception as e:
            logger.error(f"Failed to build Gmail service: {e}")
    
    def process_emails(self, max_results: int = 50) -> Dict[str, Any]:
        """Process and mark non-important emails as READ"""
        if not self.service:
            return {
                "status": "error",
                "message": "Gmail service not authenticated",
                "processed": 0,
                "marked_read": 0
            }
        
        try:
            # Get unread emails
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
                    
                    # Analyze importance using LLM
                    importance = self._analyze_importance(msg)
                    
                    if not importance.get('is_important', False):
                        # Mark as READ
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
        except Exception as e:
            logger.error(f"Error processing emails: {e}")
            return {
                "status": "error",
                "message": str(e),
                "processed": 0,
                "marked_read": 0
            }
    
    def _analyze_importance(self, message: Dict[str, Any]) -> Dict[str, Any]:
        """Use LLM to analyze email importance"""
        if not self.llm_client:
            return {"is_important": True, "reason": "LLM unavailable, marking as important"}
        
        try:
            # Extract email content
            headers = {}
            if 'payload' in message and 'headers' in message['payload']:
                for header in message['payload']['headers']:
                    headers[header['name']] = header['value']
            
            subject = headers.get('Subject', 'No Subject')
            sender = headers.get('From', 'Unknown Sender')
            
            # Get email body
            body = self._get_email_body(message)
            
            # Create prompt for LLM
            prompt = f"""Analyze if this email is important or not. 
            Important emails are from real people, work-related, urgent matters, or personal communications.
            Non-important emails are newsletters, promotions, automated notifications, social media updates.
            
            From: {sender}
            Subject: {subject}
            Body preview: {body[:500]}
            
            Respond with a JSON: {{"is_important": true/false, "reason": "brief explanation"}}
            """
            
            response = self.llm_client.generate(prompt)
            
            # Simple parsing
            if 'true' in response.lower() and 'is_important' in response.lower():
                return {"is_important": True, "reason": response[:200]}
            elif 'false' in response.lower() and 'is_important' in response.lower():
                return {"is_important": False, "reason": response[:200]}
            else:
                # Default to important if can't determine
                return {"is_important": True, "reason": "Could not determine, marking as important"}
                
        except Exception as e:
            logger.error(f"Error analyzing importance: {e}")
            return {"is_important": True, "reason": f"Error in analysis: {str(e)[:100]}"}
    
    def _get_email_body(self, message: Dict[str, Any]) -> str:
        """Extract email body from message"""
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
            
            # Decode base64
            if body:
                body = base64.urlsafe_b64decode(body).decode('utf-8', errors='ignore')
        except Exception as e:
            logger.error(f"Error extracting email body: {e}")
            body = ""
        
        return body[:1000]  # Limit body length
    
    def get_unread_count(self) -> int:
        """Get count of unread emails"""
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

# Export the class
__all__ = ['GmailAgent']