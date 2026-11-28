#!/bin/bash

# Ensure the script runs relative to the project root (even if called from inside script/)
cd "$(dirname "$0")/.." || exit 1

echo "Cleaning up project root: $(pwd)"

# Delete Python compiled files
find . -type f -name "*.pyc" -delete

# Delete Windows Zone.Identifier alternate stream files copied to Linux
find . -type f -name "*:Zone.Identifier" -delete

# Delete Python cache and tool directories
find . -type d \( -name "__pycache__" -o -name ".pytest_cache" -o -name ".mypy_cache" -o -name ".ruff_cache" -o -name ".tox" -o -name ".cache" \) -exec rm -rf {} +

# Delete Python build and distribution artifacts
find . -type d \( -name "build" -o -name "dist" -o -name "*.egg-info" \) -exec rm -rf {} +

# Delete specified project root folders (.venv, .vscode, .github)
find . -type d \( -name ".venv" -o -name ".vscode" -o -name ".github" \) -exec rm -rf {} +

# Delete local project backup files (restricted to project folder only)
find . -type f \( -name "*.bak_202*" -o -name "*.enc*.backup" \) -delete

echo "Cleanup complete."
