# Check what methods exist in PatternCache
head -n 20 "$0"
#!/bin/bash
# scripts/fix_imports.sh
# Fix all remaining gmail_agent imports

cd /home/john/myrepo

echo "========================================"
echo "🔧 FIXING REMAINING IMPORTS"
echo "========================================"

# ─── Find all files with gmail_agent ──────────────────────────────────────

echo ""
echo "📁 Files with 'gmail_agent' references:"
grep -r "gmail_agent\|from gmail.gmail_agent\|import gmail_agent" ai_agent/ --include="*.py" 2>/dev/null | grep -v "gmail_api"

# ─── Fix all files ────────────────────────────────────────────────────────

echo ""
echo "🔧 Fixing imports..."

# Fix gmail/__init__.py
sed -i 's/from .gmail_agent import/from .gmail_api import/g' ai_agent/gmail/__init__.py

# Fix gmail/gmail_orchestrator.py (was agent.py)
sed -i 's/from .gmail_agent import/from .gmail_api import/g' ai_agent/gmail/gmail_orchestrator.py

# Fix gmail/graph.py
sed -i 's/from .gmail_agent import/from .gmail_api import/g' ai_agent/gmail/graph.py

# Fix gmail/account_manager.py
sed -i 's/from .gmail_agent import/from .gmail_api import/g' ai_agent/gmail/account_manager.py
sed -i 's/from .agent import/from .gmail_orchestrator import/g' ai_agent/gmail/account_manager.py

# Fix master_orchestrator.py
sed -i 's/from gmail.gmail_agent import/from gmail.gmail_api import/g' ai_agent/master_orchestrator.py
sed -i 's/from gmail.agent import/from gmail.gmail_orchestrator import/g' ai_agent/master_orchestrator.py

# Fix any other files
find ai_agent -name "*.py" -exec sed -i 's/from gmail.gmail_agent import/from gmail.gmail_api import/g' {} \;
find ai_agent -name "*.py" -exec sed -i 's/import gmail_agent/import gmail_api/g' {} \;
find ai_agent -name "*.py" -exec sed -i 's/from gmail.agent import/from gmail.gmail_orchestrator import/g' {} \;

# Fix class names in comments and strings
find ai_agent -name "*.py" -exec sed -i 's/GmailAgent/GmailAPI/g' {} \;
find ai_agent -name "*.py" -exec sed -i 's/UnifiedGmailAgent/GmailOrchestrator/g' {} \;

echo ""
echo "✅ All imports fixed!"

# ─── Verify ──────────────────────────────────────────────────────────────

echo ""
echo "🔍 Verifying no gmail_agent references remain:"
remaining=$(grep -r "gmail_agent\|from gmail.gmail_agent\|import gmail_agent" ai_agent/ --include="*.py" 2>/dev/null | grep -v "gmail_api" | wc -l)
if [ "$remaining" -eq 0 ]; then
    echo "✅ No remaining gmail_agent references found!"
else
    echo "⚠️  Still found $remaining references:"
    grep -r "gmail_agent\|from gmail.gmail_agent\|import gmail_agent" ai_agent/ --include="*.py" 2>/dev/null | grep -v "gmail_api"
fi

echo ""
echo "📁 Final imports:"
echo "  from gmail.gmail_orchestrator import GmailOrchestrator"
echo "  from gmail.gmail_api import GmailAPI"