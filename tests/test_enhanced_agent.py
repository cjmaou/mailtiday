from __future__ import annotations
# ai_agent/tests/test_enhanced_agent.py
#!/usr/bin/env python
"""Test script for EnhancedMasterOrchestrator"""

import os
import sys
from pathlib import Path

# Add parent directory to path to import from ai_agent
sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
# new — change to this everywhere
from gmail.settings import get_settings
settings = get_settings()
from master_orchestrator import MasterOrchestrator



def test_enhanced_agent():
    """Test the enhanced agent functionality"""
    print("=" * 60)
    print("Testing Enhanced Master Agent")
    print("=" * 60)
    
    # Load environment - look for .env in parent directory
    env_path = Path(__file__).parent.parent / '.env'
    load_dotenv(env_path)
    
    # Initialize settings
    settings = Settings()
    
    # Initialize enhanced master agent
    print("\n1. Initializing Enhanced Master Agent...")
    # Rest of the code remains the same
    master_agent = MasterOrchestrator(settings)
    
    # Get status
    print("\n2. Checking agent status...")
    status = master_agent.get_status()
    for key, value in status.items():
        print(f"   {key}: {value}")
    
    # Test commands
    test_commands = [
        "process_notes",
        "process_receipts", 
        "status",
        "process_notes --verbose"
    ]
    
    print("\n3. Testing commands...")
    for cmd in test_commands:
        print(f"\n--- Executing: {cmd} ---")
        result = master_agent.execute(cmd)
        print(f"Success: {result['success']}")
        
        if result.get('result'):
            # Truncate long results for readability
            result_str = str(result['result'])
            if len(result_str) > 200:
                result_str = result_str[:200] + "..."
            print(f"Result: {result_str}")
        if result.get('error'):
            print(f"Error: {result['error']}")
    
    # Show history
    print("\n4. Processing history:")
    history = master_agent.get_history(limit=3)
    for entry in history:
        print(f"   - {entry.get('timestamp', 'N/A')}: {entry.get('command', 'N/A')} ({entry.get('status', 'N/A')})")
    
    print("\n" + "=" * 60)
    print("Test completed successfully!")
    print("=" * 60)
    return True

if __name__ == "__main__":
    success = test_enhanced_agent()
    sys.exit(0 if success else 1)