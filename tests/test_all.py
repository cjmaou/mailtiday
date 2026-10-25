from __future__ import annotations
# ai_agent/tests/test_all.py
#!/usr/bin/env python
"""Run all tests for the AI Agent"""

import sys
import unittest
from pathlib import Path

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

# Import test modules
from tests.test_enhanced_agent import test_enhanced_agent
from tests.test_utils import TestUtils

def run_all_tests():
    """Run all test suites"""
    print("=" * 70)
    print("RUNNING AI AGENT TEST SUITE")
    print("=" * 70)
    
    results = {}
    
    # Run enhanced agent test
    print("\n[TEST 1] Enhanced Master Agent")
    try:
        results['enhanced_agent'] = test_enhanced_agent()
    except Exception as e:
        print(f"❌ Enhanced agent test failed: {e}")
        results['enhanced_agent'] = False
    
    # Run unit tests
    print("\n[TEST 2] Unit Tests")
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromTestCase(TestUtils)
    runner = unittest.TextTestRunner(verbosity=2)
    unit_result = runner.run(suite)
    results['unit_tests'] = unit_result.wasSuccessful()
    
    # Summary
    print("\n" + "=" * 70)
    print("TEST SUMMARY")
    print("=" * 70)
    for test_name, passed in results.items():
        status = "✅ PASSED" if passed else "❌ FAILED"
        print(f"{test_name}: {status}")
    
    all_passed = all(results.values())
    print(f"\nOverall: {'✅ ALL TESTS PASSED' if all_passed else '❌ SOME TESTS FAILED'}")
    
    return all_passed

if __name__ == "__main__":
    success = run_all_tests()
    sys.exit(0 if success else 1)