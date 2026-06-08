#!/usr/bin/env python3
"""
Generate env.sample from .env file by replacing sensitive values with mock data.
Keeps folder names, file names, URLs, and structure intact.
"""

import re
import sys
from pathlib import Path
from typing import Dict, List, Tuple

def is_sensitive_key(key: str) -> bool:
    """Determine if a key contains sensitive information."""
    sensitive_patterns = [
        r'(?i)secret',
        r'(?i)password',
        r'(?i)passwd',
        r'(?i)token',
        r'(?i)key$',
        r'(?i)api[_-]?key',
        r'(?i)auth',
        r'(?i)credential',
        r'(?i)private',
        r'(?i)client[_-]?secret',
        r'(?i)access[_-]?token',
        r'(?i)refresh[_-]?token',
        r'(?i)bearer',
    ]
    
    for pattern in sensitive_patterns:
        if re.search(pattern, key):
            return True
    return False

def generate_mock_value(key: str, original_value: str) -> str:
    """Generate appropriate mock value based on key name and original value."""
    
    # Handle file paths - keep the structure
    if original_value and ('/' in original_value or '\\' in original_value):
        return original_value  # Keep file paths as-is
    
    # Handle URLs
    if original_value and re.match(r'^https?://', original_value):
        return original_value  # Keep URLs as-is
    
    # Handle email addresses
    if original_value and '@' in original_value:
        return 'user@example.com'
    
    # Handle common patterns
    if 'key' in key.lower():
        return 'your-api-key-here'
    if 'secret' in key.lower():
        return 'your-secret-here'
    if 'token' in key.lower():
        return 'your-token-here'
    if 'password' in key.lower():
        return 'your-password-here'
    
    # Default mock values by type
    if original_value and original_value.isdigit():
        return '12345'
    elif original_value and original_value.lower() in ('true', 'false'):
        return original_value.lower()
    else:
        return 'your-value-here'

def parse_env_file(file_path: Path) -> List[Tuple[str, str, str]]:
    """
    Parse .env file and return list of (key, value, comment) tuples.
    Preserves comments and blank lines.
    """
    lines = []
    
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            for line in f:
                stripped = line.strip()
                
                # Preserve comments and blank lines
                if not stripped or stripped.startswith('#'):
                    lines.append(('comment', line, None))
                    continue
                
                # Parse key=value
                if '=' in stripped:
                    # Split only on first '='
                    key, value = stripped.split('=', 1)
                    key = key.strip()
                    value = value.strip()
                    
                    # Remove quotes if present
                    if (value.startswith('"') and value.endswith('"')) or \
                       (value.startswith("'") and value.endswith("'")):
                        value = value[1:-1]
                    
                    lines.append(('var', key, value, line))
                else:
                    # Invalid line, preserve as is
                    lines.append(('raw', line, None))
                    
    except FileNotFoundError:
        print(f"❌ Error: {file_path} not found!")
        sys.exit(1)
    except Exception as e:
        print(f"❌ Error reading {file_path}: {e}")
        sys.exit(1)
    
    return lines

def generate_sample_env(env_path: Path, sample_path: Path, overwrite: bool = False):
    """Generate env.sample from .env file."""
    
    if not env_path.exists():
        print(f"❌ Error: {env_path} not found!")
        return False
    
    if sample_path.exists() and not overwrite:
        response = input(f"{sample_path} already exists. Overwrite? (y/N): ")
        if response.lower() != 'y':
            print("❌ Operation cancelled.")
            return False
    
    # Read and parse .env file
    with open(env_path, 'r', encoding='utf-8') as f:
        lines = f.readlines()
    
    # Process each line
    sample_lines = []
    modified_count = 0
    
    for line in lines:
        stripped = line.strip()
        
        # Preserve comments and blank lines
        if not stripped or stripped.startswith('#'):
            sample_lines.append(line)
            continue
        
        # Process environment variable lines
        if '=' in stripped:
            key, value = stripped.split('=', 1)
            key = key.strip()
            value = value.strip()
            
            # Remove quotes for processing
            original_value = value
            if (value.startswith('"') and value.endswith('"')) or \
               (value.startswith("'") and value.endswith("'")):
                value = value[1:-1]
            
            # Check if this is sensitive
            if is_sensitive_key(key):
                # Generate mock value
                mock_value = generate_mock_value(key, value)
                if mock_value != value:
                    modified_count += 1
                
                # Preserve quotes if original had them
                if original_value.startswith('"') and original_value.endswith('"'):
                    new_line = f'{key}="{mock_value}"\n'
                elif original_value.startswith("'") and original_value.endswith("'"):
                    new_line = f"{key}='{mock_value}'\n"
                else:
                    new_line = f'{key}={mock_value}\n'
                
                sample_lines.append(new_line)
            else:
                # Non-sensitive, keep as-is
                sample_lines.append(line)
        else:
            # Invalid line, preserve as is
            sample_lines.append(line)
    
    # Write sample file
    try:
        with open(sample_path, 'w', encoding='utf-8') as f:
            f.writelines(sample_lines)
        
        print(f"✅ Successfully created {sample_path}")
        print(f"   - Processed {len(lines)} lines")
        print(f"   - Replaced {modified_count} sensitive values with mock data")
        return True
    except Exception as e:
        print(f"❌ Error writing {sample_path}: {e}")
        return False

def main():
    """Main function to generate env.sample."""
    import argparse
    
    parser = argparse.ArgumentParser(
        description='Generate env.sample from .env file with mock values for secrets'
    )
    parser.add_argument(
        '--env',
        default='.env',
        help='Path to .env file (default: .env)'
    )
    parser.add_argument(
        '--output',
        default='.env.sample',
        help='Output path for sample file (default: .env.sample)'
    )
    parser.add_argument(
        '--overwrite',
        action='store_true',
        help='Overwrite existing output file'
    )
    
    args = parser.parse_args()
    
    env_path = Path(args.env)
    sample_path = Path(args.output)
    
    print(f"📝 Generating sample environment file...")
    print(f"   Source: {env_path}")
    print(f"   Target: {sample_path}")
    print()
    
    success = generate_sample_env(env_path, sample_path, args.overwrite)
    
    if success:
        print(f"\n📋 Example output preview:")
        print("-" * 50)
        with open(sample_path, 'r', encoding='utf-8') as f:
            preview_lines = f.readlines()[:20]  # Show first 20 lines
            for line in preview_lines:
                print(line.rstrip())
        print("-" * 50)
    else:
        sys.exit(1)

if __name__ == "__main__":
    main()