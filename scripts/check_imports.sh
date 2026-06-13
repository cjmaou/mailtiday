#!/bin/bash
# ============================================================
# Script: check_imports.sh
# Purpose: Check which old files are still imported
# ============================================================

head -n 5 "$0"

cd /home/john/myrepo/ai_agent

echo ""
echo "=== Checking credit_card_tracker imports ==="
grep -r "from agents.credit_card_tracker" --include="*.py" . 2>/dev/null || echo "No imports found"

echo ""
echo "=== Checking deduplicator imports ==="
grep -r "from agents.deduplicator" --include="*.py" . 2>/dev/null || echo "No imports found"

echo ""
echo "=== Checking receipt_generator imports ==="
grep -r "from agents.receipt_generator" --include="*.py" . 2>/dev/null || echo "No imports found"

echo ""
echo "=== Checking credit_card_parser imports ==="
grep -r "from .credit_card_.*_parser" --include="*.py" agents/credit_card_agent.py 2>/dev/null || echo "No imports found"

echo ""
echo "=== Done ==="
