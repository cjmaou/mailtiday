#!/bin/bash

# Delete Python compiled files
find . -type f -name "*.pyc" -delete

# Delete Windows Zone.Identifier alternate stream files copied to Linux
find . -type f -name "*:Zone.Identifier" -delete

# Delete Python cache directories
find . -type d -name "__pycache__" -exec rm -rf {} +

# Delete pytest cache directories
find . -type d -name ".pytest_cache" -exec rm -rf {} +

# Delete backup files
find . -type f -name "*.bak_202*" -delete

# Delete backup files
find ~ -type f -name "*.enc*.backup" -delete

echo "Cleanup complete."