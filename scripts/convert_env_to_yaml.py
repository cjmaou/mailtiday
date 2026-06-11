# scripts/convert_env_to_yaml.py

#!/usr/bin/env python3
"""
Convert .env.yaml from key=value format to real YAML format.
Backup will be saved as .env.yaml.old
"""

import re
import sys
from pathlib import Path

def convert_env_to_yaml(env_path):
    """Convert key=value format to YAML format."""
    
    if not env_path.exists():
        print(f"❌ File not found: {env_path}")
        return False
    
    # Read original content
    content = env_path.read_text()
    
    # Backup original
    backup_path = env_path.with_suffix('.yaml.old')
    backup_path.write_text(content)
    print(f"✅ Backup saved to: {backup_path}")
    
    # Parse key=value lines
    yaml_lines = []
    yaml_lines.append("# Converted from key=value format")
    yaml_lines.append("")
    
    for line in content.split('\n'):
        line = line.strip()
        
        # Skip empty lines
        if not line:
            yaml_lines.append("")
            continue
        
        # Skip comments (keep them)
        if line.startswith('#'):
            yaml_lines.append(line)
            continue
        
        # Convert key=value to key: value
        if '=' in line:
            # Split into key and value
            parts = line.split('=', 1)
            key = parts[0].strip()
            value = parts[1].strip()
            
            # Remove quotes if present (YAML handles strings differently)
            if value.startswith('"') and value.endswith('"'):
                value = value[1:-1]
            elif value.startswith("'") and value.endswith("'"):
                value = value[1:-1]
            
            # Handle special values (numbers, booleans, lists)
            if value.lower() == 'true':
                value = 'true'
            elif value.lower() == 'false':
                value = 'false'
            elif value.isdigit():
                value = int(value)
            elif value.startswith('[') and value.endswith(']'):
                # Keep as is (list format)
                pass
            else:
                # Quote strings that contain special characters
                if any(c in value for c in [':', '#', ' ', '{', '}', '[', ']', ',', '&', '*', '?', '|', '-', '<', '>', '=', '!', '%', '@', '`']):
                    value = f'"{value}"'
            
            yaml_lines.append(f"{key}: {value}")
        else:
            # Keep non-key=value lines as-is
            yaml_lines.append(line)
    
    # Write converted YAML
    env_path.write_text('\n'.join(yaml_lines))
    print(f"✅ Converted file saved to: {env_path}")
    
    return True


def main():
    # Find the .env.yaml file
    script_dir = Path(__file__).parent
    project_root = script_dir.parent
    env_path = project_root / ".env.yaml"
    
    if not env_path.exists():
        print(f"❌ .env.yaml not found at: {env_path}")
        print("   Looking in current directory...")
        env_path = Path(".env.yaml")
        if not env_path.exists():
            print("   Still not found. Please specify the path:")
            print("   python convert_env_to_yaml.py /path/to/.env.yaml")
            sys.exit(1)
    
    print(f"📁 Converting: {env_path}")
    print()
    
    # Show original content preview
    print("Original content (first 10 lines):")
    print("-" * 40)
    for i, line in enumerate(env_path.read_text().split('\n')[:10]):
        if line.strip():
            print(f"  {line}")
    print("-" * 40)
    print()
    
    # Convert
    success = convert_env_to_yaml(env_path)
    
    if success:
        print()
        print("Converted content preview:")
        print("-" * 40)
        for i, line in enumerate(env_path.read_text().split('\n')[:10]):
            if line.strip():
                print(f"  {line}")
        print("-" * 40)
        print()
        print("✅ Conversion complete! Your .env.yaml is now in real YAML format.")
        print("   Old version saved as .env.yaml.old")
    else:
        print("❌ Conversion failed")


if __name__ == "__main__":
    main()