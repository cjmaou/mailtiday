from __future__ import annotations
# scripts/manage_processed_tracker.py
"""
Manage the processed email tracker.

Usage:
    python manage_processed_tracker.py --status      # Show stats
    python manage_processed_tracker.py --clear       # Clear all tracked emails
    python manage_processed_tracker.py --cleanup     # Clean up old entries
    python manage_processed_tracker.py --check <id>  # Check if an email is processed
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from gmail.processed_tracker import get_processed_tracker


def main():
    import argparse
    
    parser = argparse.ArgumentParser(description="Manage processed email tracker")
    parser.add_argument("--status", action="store_true", help="Show tracker statistics")
    parser.add_argument("--clear", action="store_true", help="Clear all tracked emails")
    parser.add_argument("--cleanup", action="store_true", help="Clean up old entries")
    parser.add_argument("--check", help="Check if an email ID is processed")
    
    args = parser.parse_args()
    
    tracker = get_processed_tracker()
    
    if args.status:
        stats = tracker.get_stats()
        print("\n📋 PROCESSED EMAIL TRACKER STATUS")
        print("=" * 40)
        print(f"Total Processed: {stats['total_processed']}")
        print(f"Retention Days: {stats['retention_days']}")
        print(f"Oldest: {stats['oldest']}")
        print(f"Newest: {stats['newest']}")
        print(f"File: {tracker.tracker_file}")
        return
    
    if args.clear:
        confirm = input("⚠️  Clear all tracked emails? (y/N): ")
        if confirm.lower() == 'y':
            tracker.clear()
            print("✅ Cleared all tracked emails")
        else:
            print("❌ Cancelled")
        return
    
    if args.cleanup:
        removed = tracker.cleanup()
        print(f"✅ Cleaned up {removed} old entries")
        return
    
    if args.check:
        is_processed = tracker.is_processed(args.check)
        print(f"Email {args.check}: {'✅ Processed' if is_processed else '❌ Not processed'}")
        return
    
    parser.print_help()


if __name__ == "__main__":
    main()