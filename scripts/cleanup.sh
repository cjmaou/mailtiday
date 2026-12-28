#!/bin/bash

set -euo pipefail

project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
required_files=(
    "main.py"
    "__init__.py"
)
required_directories=(
    "gmail"
)
required_package_markers=(
    "gmail/__init__.py"
    "learning/__init__.py"
    "providers/__init__.py"
    "providers/imap/__init__.py"
    "providers/outlook/__init__.py"
    "service/__init__.py"
    "tests/__init__.py"
    "utils/__init__.py"
)

for relative_path in "${required_files[@]}" "${required_package_markers[@]}"; do
    if [[ ! -f "$project_root/$relative_path" ]]; then
        printf 'Refusing cleanup: required file missing: %s\n' "$relative_path" >&2
        exit 1
    fi
done

for relative_path in "${required_directories[@]}"; do
    if [[ ! -d "$project_root/$relative_path" ]]; then
        printf 'Refusing cleanup: required directory missing: %s\n' "$relative_path" >&2
        exit 1
    fi
done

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
    \( -name "build"  -o -name "tmp" -o -name "temp" -o -name "htmlcov" \) \
    -exec bash -c 'find "$@" -depth -delete' bash {} +

echo "Cleanup complete."
