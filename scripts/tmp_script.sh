# Check what methods exist in PatternCache
head -n 20 "$0"
#!/bin/bash
# scripts/rename_for_clarity.sh
# Rename files for better clarity in the architecture

cd /home/john/myrepo

echo "========================================"
echo "🔄 RENAMING FOR ARCHITECTURE CLARITY"
echo "========================================"

# ─── MASTER ORCHESTRATOR ──────────────────────────────────────────────────

echo ""
echo "📁 Renaming master_agent.py → master_orchestrator.py"
mv ai_agent/master_agent.py ai_agent/master_orchestrator.py

# ─── GMAIL ORCHESTRATOR ──────────────────────────────────────────────────

echo ""
echo "📁 Renaming gmail/agent.py → gmail/gmail_orchestrator.py"
mv ai_agent/gmail/agent.py ai_agent/gmail/gmail_orchestrator.py

# ─── GMAIL API ───────────────────────────────────────────────────────────

echo ""
echo "📁 Renaming gmail/gmail_agent.py → gmail/gmail_api.py"
mv ai_agent/gmail/gmail_agent.py ai_agent/gmail/gmail_api.py

# ─── UPDATE IMPORTS ──────────────────────────────────────────────────────

echo ""
echo "📝 Updating imports in all files..."

# Update master_orchestrator.py import
sed -i 's/from gmail.agent import/from gmail.gmail_orchestrator import/g' ai_agent/master_orchestrator.py
sed -i 's/from gmail.gmail_agent import/from gmail.gmail_api import/g' ai_agent/master_orchestrator.py
sed -i 's/import gmail_agent/import gmail_api/g' ai_agent/master_orchestrator.py

# Update gmail/__init__.py
sed -i 's/from .agent import/from .gmail_orchestrator import/g' ai_agent/gmail/__init__.py
sed -i 's/from .gmail_agent import/from .gmail_api import/g' ai_agent/gmail/__init__.py

# Update gmail/graph.py (if it imports gmail_agent)
sed -i 's/from .gmail_agent import/from .gmail_api import/g' ai_agent/gmail/graph.py

# Update gmail/gmail_orchestrator.py (was agent.py)
sed -i 's/from .gmail_agent import/from .gmail_api import/g' ai_agent/gmail/gmail_orchestrator.py

# Update main.py
sed -i 's/from master_agent import/from master_orchestrator import/g' ai_agent/main.py
sed -i 's/MasterAgent/MasterOrchestrator/g' ai_agent/main.py

# Update any other files that import MasterAgent
find ai_agent -name "*.py" -exec sed -i 's/from master_agent import/from master_orchestrator import/g' {} \;
find ai_agent -name "*.py" -exec sed -i 's/MasterAgent/MasterOrchestrator/g' {} \;

# Update gmail imports from other files
find ai_agent -name "*.py" -exec sed -i 's/from gmail.gmail_agent import/from gmail.gmail_api import/g' {} \;
find ai_agent -name "*.py" -exec sed -i 's/import gmail_agent/import gmail_api/g' {} \;

echo ""
echo "✅ All renames complete!"
echo ""
echo "📁 New structure:"
echo "  ai_agent/"
echo "  ├── master_orchestrator.py     # Top-level orchestrator"
echo "  ├── expenses_agent.py"
echo "  ├── notes_agent.py"
echo "  └── gmail/"
echo "      ├── gmail_orchestrator.py  # Gmail orchestrator (was agent.py)"
echo "      ├── gmail_api.py           # Gmail API (was gmail_agent.py)"
echo "      └── ..."