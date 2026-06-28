#!/bin/bash
# scripts/cleanup_scripts.sh
# Run this to clean up deprecated scripts

echo "🧹 Cleaning up deprecated scripts..."
echo "========================================"

# Directory to move deprecated scripts
DEPRECATED_DIR="scripts/deprecated"
mkdir -p "$DEPRECATED_DIR"

# List of scripts to delete (replaced by new versions)
DELETE_SCRIPTS=(
    "rebuild_prompts_enc.py"
    "reencrypt_prompts.py"
    "update_prompts.py"
    "show_protected_content.py"
    "view_enc_content.py"
    "tmp-script.sh"
    "generate_sample.py"
    "check_imports.sh"
    "test_gmail_alert.sh"
)

# List of scripts to move to deprecated (old versions)
MOVE_SCRIPTS=(
    "manage_classification_prompts.py"
    "classification_prompts_decrypted.json"
    "few_shot_examples.json"
    "system_prompt.json"
)

echo ""
echo "📦 Scripts to DELETE:"
for script in "${DELETE_SCRIPTS[@]}"; do
    if [ -f "scripts/$script" ]; then
        echo "  ❌ $script"
        rm "scripts/$script"
    fi
done

echo ""
echo "📦 Scripts to MOVE to deprecated/:"
for script in "${MOVE_SCRIPTS[@]}"; do
    if [ -f "scripts/$script" ]; then
        echo "  📦 $script → deprecated/"
        mv "scripts/$script" "$DEPRECATED_DIR/"
    fi
done

echo ""
echo "========================================"
echo "✅ Cleanup complete!"
echo ""
echo "📁 Current scripts/:"
ls -la scripts/ | grep -E "\.(py|sh)$" | awk '{print "  " $9}'