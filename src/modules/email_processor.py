import pickle
import os
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from .base_module import BaseModule
from src.core.config import config

class EmailProcessor(BaseModule):
    SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]
    
    def name(self) -> str:
        return "Email Processor"
    
    def _get_gmail_service(self):
        """Authenticate and get Gmail service"""
        creds = None
        if os.path.exists(config.gmail_token_file):
            with open(config.gmail_token_file, "rb") as token:
                creds = pickle.load(token)
        
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                flow = InstalledAppFlow.from_client_secrets_file(
                    config.gmail_creds_file, self.SCOPES)
                creds = flow.run_local_server(port=0)
            
            with open(config.gmail_token_file, "wb") as token:
                pickle.dump(creds, token)
        
        return build("gmail", "v1", credentials=creds)
    
    def _is_important_email(self, subject: str, snippet: str) -> bool:
        """Use LLM to determine if email is important"""
        prompt = f"""Analyze if this email is important. Return ONLY "important" or "not_important".

Subject: {subject}
Preview: {snippet}

Examples of important: work deadlines, bills, personal messages from known contacts, security alerts
Examples of not important: newsletters, promotions, automated notifications, social media updates

Decision:"""
        
        response = self.llm.generate(prompt).strip().lower()
        return "important" in response and "not_important" not in response
    
    def process(self) -> dict:
        """Process unread emails and mark non-important as read"""
        try:
            service = self._get_gmail_service()
            results = service.users().messages().list(
                userId="me", 
                labelIds=["INBOX"], 
                q="is:unread"
            ).execute()
            
            messages = results.get("messages", [])
            processed = 0
            marked_read = 0
            
            for msg in messages:
                msg_data = service.users().messages().get(
                    userId="me", 
                    id=msg["id"], 
                    format="metadata",
                    metadataHeaders=["Subject"]
                ).execute()
                
                subject = next((h["value"] for h in msg_data.get("payload", {}).get("headers", []) 
                               if h["name"] == "Subject"), "No Subject")
                snippet = msg_data.get("snippet", "")
                
                if config.mark_non_important and not self._is_important_email(subject, snippet):
                    # Mark as read
                    service.users().messages().modify(
                        userId="me", 
                        id=msg["id"], 
                        body={"removeLabelIds": ["UNREAD"]}
                    ).execute()
                    marked_read += 1
                
                processed += 1
            
            return {"success": True, "processed": processed, "marked_read": marked_read}
        
        except Exception as e:
            return {"success": False, "error": str(e)}

