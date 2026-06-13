#!/bin/bash
# ============================================================
# Script: cleanup_project.sh
# Purpose: Delete obsolete files (safe to remove)
# ============================================================

head -n 5 "$0"

cd /home/john/myrepo/ai_agent

echo ""
echo "=== Deleting obsolete files ==="

# Delete old parser files (not imported)
rm -fv agents/credit_card_rbc_parser.py
rm -fv agents/credit_card_capitalone_parser.py
rm -fv agents/credit_card_amex_parser.py
rm -fv agents/credit_card_rogers_parser.py
rm -fv agents/credit_card_tracker.py
rm -fv agents/deduplicator.py
rm -fv agents/receipt_generator.py

# Delete debug scripts
rm -fv scripts/debug_*.py
rm -fv scripts/fix_*.py
rm -fv scripts/test_*.py
rm -fv scripts/update_*.py
rm -fv scripts/tmp-script.sh
rm -fv scripts/pdf-read.sh
rm -fv scripts/show_*.py
rm -fv scripts/template_header.py
rm -fv scripts/verify_project.py
rm -fv scripts/view_prompt.py

# Delete old build scripts
rm -fv scripts/build_*.py
rm -fv scripts/convert_env_to_yaml.py
rm -fv scripts/create_examples_enc.py
rm -fv scripts/gen-recoverykey.sh
rm -fv scripts/secure_examples.sh

# Delete backup files
rm -fv agents/*.backup

# Delete test/example files
rm -fv tests/*.txt
rm -fv tests/*.sh
rm -fv env.example
rm -fv pytest.ini
rm -fv readme-agent.txt
rm -fv xgmail_token.py
rm -fv xparser_test.sh
rm -fv generate_sample.py

echo ""
echo "=== Cleanup complete ==="
echo ""
echo "Verifying agent still works..."
python -c "from agents.credit_card_agent import CreditCardAgent; print('✅ Agent imports OK')" 2>&1
