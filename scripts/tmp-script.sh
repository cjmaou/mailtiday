cd /home/john/myrepo/ai_agent/agents

# Create a completely clean gmail_agent.py
cat > gmail_agent.py << 'EOF'
# ai_agent/agents/gmail_agent.py
import os
import json
import base64
import logging
import pickle
from typing import Dict, Optional, Any
from pathlib import Path
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from .encrypted_token_manager import get_gmail_token, save_gmail_token

logger = logging.getLogger(__name__)

class GmailAgent:
    SCOPES = ['https://www.googleapis.com/auth/gmail.modify']
    
    def __init__(self, settings, llm_client, account_email=None, credentials_path=None):
        self.settings = settings
        self.llm_client = llm_client
        self.account_email = account_email
        self.credentials_path = credentials_path
        self.service = None
        self._authenticate()
    
    def _authenticate(self):
        creds = None
        
        # Use the passed credentials path directly - NO MODIFICATION
        if self.credentials_path and self.credentials_path != 'None':
            creds_path = Path(self.credentials_path)
            logger.info(f"Using credentials: {creds_path}")
        else:
            creds_path = Path(f"/home/john/.ai_agent/credentials/{self.account_email}_secret.json")
            logger.info(f"Using default credentials: {creds_path}")
        
        # Token path based on account email
        token_path = Path(f"/home/john/.ai_agent/tokens/{self.account_email}.enc")
        
        # Try encrypted token first
        encrypted_token = get_gmail_token(self.account_email)
        if encrypted_token:
            try:
                creds = Credentials.from_authorized_user_info(encrypted_token)
                logger.info(f"✅ Loaded encrypted token for {self.account_email}")
            except Exception as e:
                logger.warning(f"Error loading encrypted token: {e}")
        
        # If no valid credentials, authenticate
        if not creds or not creds.valid:
            try:
                if creds and creds.expired and creds.refresh_token:
                    creds.refresh(Request())
                    logger.info("Token refreshed")
                else:
                    if not creds_path.exists():
                        logger.error(f"❌ Credentials file not found: {creds_path}")
                        logger.error(f"   Please download OAuth client secret JSON from Google Cloud Console")
                        return
                    
                    flow = InstalledAppFlow.from_client_secrets_file(str(creds_path), self.SCOPES)
                    creds = flow.run_local_server(port=8080)
                    logger.info("Authentication completed")
                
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
            logger.info("Gmail service initialized")
        except Exception as e:
            logger.error(f"Failed to build Gmail service: {e}")

__all__ = ['GmailAgent']
EOF