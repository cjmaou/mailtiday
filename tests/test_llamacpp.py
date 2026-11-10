#!/usr/bin/env python
from __future__ import annotations
"""Test the Gmail Agent with local LLM."""

import json
import logging
import sys
from gmail.settings import get_settings
from llm.local_llama_client import LocalLLamaClient

# Set up logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)-8s | %(name)s | %(message)s'
)
logger = logging.getLogger(__name__)

def test_llm_classification():
    """Test if LLM can classify emails."""
    logger.info("🤖 Testing LLM classification...")
    
    settings = get_settings()
    llm = LocalLLamaClient(settings)
    
    if not llm.is_available():
        logger.error("❌ LLM not available")
        return False
    
    # Sample email content
    test_email = """From: amazon@amazon.com
Subject: Your Amazon order #12345
Body: Thank you for your purchase of $47.99 at Amazon. Your order has been shipped.
"""
    
    prompt = f"""Classify this email and return ONLY JSON with these fields: category (FINANCE_EXPENSE/FINANCE_ALERT/MARKETING/OTHER), action (GENERATE/READ/KEEP), amount (number), vendor (string)

Email:
{test_email}

JSON:"""
    
    try:
        response = llm.generate(prompt)
        logger.info(f"📤 LLM Response:\n{response}")
        
        # Try to parse JSON
        try:
            # Find JSON in response
            import re
            json_match = re.search(r'\{.*\}', response, re.DOTALL)
            if json_match:
                data = json.loads(json_match.group())
                logger.info(f"✅ Parsed JSON: {json.dumps(data, indent=2)}")
                
                # Verify fields
                if 'category' in data:
                    logger.info(f"   Category: {data.get('category')}")
                if 'amount' in data:
                    logger.info(f"   Amount: ${data.get('amount', 0)}")
                if 'vendor' in data:
                    logger.info(f"   Vendor: {data.get('vendor')}")
                if 'action' in data:
                    logger.info(f"   Action: {data.get('action')}")
                
                return True
            else:
                logger.warning("⚠️ No JSON found in response")
                return False
        except json.JSONDecodeError as e:
            logger.error(f"❌ Failed to parse JSON: {e}")
            return False
            
    except Exception as e:
        logger.error(f"❌ LLM test failed: {e}")
        return False

def test_imap_connection():
    """Test IMAP connection."""
    logger.info("📡 Testing IMAP connection...")
    
    try:
        from gmail.imap_client import get_imap_client
        client = get_imap_client()
        
        if not client:
            logger.error("❌ Failed to get IMAP client")
            return False
        
        if not client.connect():
            logger.error("❌ Failed to connect to IMAP")
            return False
        
        count = client.fetch_unread_count()
        logger.info(f"✅ IMAP connected. Unread emails: {count}")
        
        # Fetch one email to test
        emails = client.fetch_all_unread()
        if emails:
            logger.info(f"📧 Sample: {emails[0].get('subject', 'No subject')[:50]}...")
        
        return True
        
    except Exception as e:
        logger.error(f"❌ IMAP test failed: {e}")
        return False

def test_processing():
    """Test full processing pipeline."""
    logger.info("📇 Testing email processing...")
    
    try:
        from gmail.account_manager import GmailAccountManager
        from gmail.imap_client import get_imap_client
        
        settings = get_settings()
        llm = LocalLLamaClient(settings)
        
        if not llm.is_available():
            logger.error("❌ LLM not available")
            return False
        
        # Initialize manager
        manager = GmailAccountManager(settings, llm)
        
        # Process up to 2 emails
        result = manager.process_pending_emails(limit=2)
        logger.info(f"✅ Processing result: {json.dumps(result, indent=2)}")
        
        # Check for generated receipts
        from pathlib import Path
        receipts_dir = settings.receipts_dir
        if receipts_dir and receipts_dir.exists():
            receipts = list(receipts_dir.glob("*.json"))
            if receipts:
                logger.info(f"🧾 Generated {len(receipts)} receipt(s)")
                for r in receipts:
                    logger.info(f"   - {r.name}")
            else:
                logger.info("📭 No receipts generated")
        
        return True
        
    except Exception as e:
        logger.error(f"❌ Processing test failed: {e}")
        import traceback
        traceback.print_exc()
        return False

def main():
    print("=" * 60)
    print("🧪 GMAIL AGENT TEST SUITE")
    print("=" * 60)
    
    tests = [
        ("LLM Classification", test_llm_classification),
        ("IMAP Connection", test_imap_connection),
        ("Email Processing", test_processing),
    ]
    
    results = []
    for name, test_func in tests:
        print(f"\n📌 Testing: {name}")
        print("-" * 40)
        try:
            success = test_func()
            results.append((name, success))
            print(f"✅ {name}: {'PASSED' if success else 'FAILED'}")
        except Exception as e:
            print(f"❌ {name}: ERROR - {e}")
            results.append((name, False))
    
    print("\n" + "=" * 60)
    print("📊 TEST RESULTS")
    print("=" * 60)
    for name, success in results:
        status = "✅ PASSED" if success else "❌ FAILED"
        print(f"{status} - {name}")
    
    if all(success for _, success in results):
        print("\n🎉 All tests passed! The agent is ready.")
        return 0
    else:
        print("\n⚠️ Some tests failed. Check the logs above.")
        return 1

if __name__ == "__main__":
    sys.exit(main())