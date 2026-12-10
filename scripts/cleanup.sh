#!/bin/bash

set -euo pipefail

project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
if [[ ! -f "$project_root/main.py" || ! -d "$project_root/gmail" ]]; then
    printf 'Refusing cleanup: not a MailTiday application repository: %s\n' "$project_root" >&2
    exit 1
fi

printf 'Cleaning generated caches and temporary files across repository: %s\n' "$project_root"

# Do not traverse environments, dependencies, or repository/editor configuration.
find "$project_root" -mindepth 1 \
    \( -type d \( -name ".git" -o -name ".hg" -o -name ".svn" \
        -o -name ".venv" -o -name "venv" -o -name "env" \
        -o -name "node_modules" -o -name ".vscode" -o -name ".github" \) -prune \) -o \
    \( -type d \( -name "__pycache__" -o -name ".pytest_cache" \
        -o -name ".mypy_cache" -o -name ".ruff_cache" -o -name ".tox" \
        -o -name ".cache" -o -name "*.egg-info" \) \
        -prune -exec bash -c 'find "$@" -depth -delete' bash {} + \) -o \
    \( -type f \( -name "*.pyc" -o -name "*.pyo" \
        -o -name "*.tmp" -o -name "*.temp" -o -name "*~" \
        -o -name ".coverage" -o -name ".coverage.*" \
        -o -name "*:Zone.Identifier" \) -exec rm -- {} + \)

find "$project_root" -mindepth 1 -maxdepth 1 -type d \
    \( -name "build" -o -name "dist" -o -name "tmp" -o -name "temp" -o -name "htmlcov" \) \
    -exec bash -c 'find "$@" -depth -delete' bash {} +

echo "Cleanup complete."
