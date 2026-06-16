head -n 5 scripts/tmp-script.sh

# 5. Smoke test
python -c "from expenses import ExpensesAgent"
python -c "from notes import NotesAgent"
python -c "from master_agent import MasterAgent"
grep -r "from agents\.expenses\|from agents\.notes" . --include="*.py"