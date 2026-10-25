from __future__ import annotations
# ai_agent/agents/gmail/download.py
"""Download attachments from vendor receipt emails."""
import logging
from pathlib import Path
from typing import Dict

from .state import GmailState
from .helpers import download_attachments, mark_email_read

logger = logging.getLogger(__name__)


def create_download_node(gmail_agent, settings):
    """Create node that downloads attachments from vendor receipts."""
    
    receipts_dir = Path(settings.receipts_dir)
    receipts_dir.mkdir(parents=True, exist_ok=True)
    
    def download_receipts(state: GmailState) -> Dict:
        logger.info("gmail.download › downloading attachments")
        paths = []
        
        for item in state.get("classified", []):
            if item.get("action") != "download":
                continue
            if not item.get("has_attachment"):
                continue
            
            downloaded = download_attachments(gmail_agent.service, item["msg"], receipts_dir)
            paths.extend(downloaded)
            # Pass msg + item so the safety check at the choke point can run
            # (it fails closed when given no message context).
            mark_email_read(gmail_agent.service, item["id"], msg=item.get("msg"), item=item)
        
        logger.info(f"Downloaded {len(paths)} attachments")
        return {"receipt_paths": paths}
    
    return download_receipts