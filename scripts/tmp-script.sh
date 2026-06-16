head -n 5 scripts/tmp-script.sh
python -c "from credit_cards import CreditCardAgent, CreditCardSummary, get_bank_handler"
python -c "from master_agent import MasterAgent"
grep -r "from agents\.credit_card\|from agents\.bank_\|from agents\.marketing\|from agents\.secure_bank\|from agents\.structured_bank" . --include="*.py"