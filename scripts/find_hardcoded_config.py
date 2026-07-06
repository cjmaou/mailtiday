# scripts/find_hardcoded_config.py
"""
Find hardcoded configuration values in the codebase.
Usage: python scripts/find_hardcoded_config.py
"""

import os
import re
import sys
from pathlib import Path
from typing import List, Dict, Tuple, Set
from collections import defaultdict
from dotenv import load_dotenv

# Color codes for output
class Colors:
    RED = '\033[91m'
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'
    BOLD = '\033[1m'
    RESET = '\033[0m'


class HardcodedConfigFinder:
    """Find hardcoded configuration values in Python files."""
    
    # Patterns to detect hardcoded config
    # NOTE: for any pattern with 2+ capture groups, findall() returns a tuple
    # and scan_file() must pull out the VALUE group, not the keyword group.
    PATTERNS = {
        # bare domain/host in quotes, OR the host portion of a quoted URL (with optional path/query after it)
        'string': re.compile(
            r'["\'](?:https?://)?([a-zA-Z0-9.-]+\.(?:com|org|net|io|ai|local|gmail|bank|tech|github))(?::\d+)?(?:/[^"\']*)?["\']',
            re.IGNORECASE,
        ),
        # absolute (~/ or /) OR relative (word/word) paths, at least one separator, not a bare word
        'path': re.compile(r'["\'](~?/[\w/.-]+|[\w.-]+/[\w/.-]+)["\']'),
        # port as `:8080` in a string, OR `port = 8080` / `PORT=8080` as an assignment
        # (single capture group so findall() returns the value directly, not a tuple)
        'port': re.compile(r'(?::|\bport\s*=\s*)(\d{4,5})["\']?', re.IGNORECASE),
        'email': re.compile(r'["\']([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})["\']'),
        'password': re.compile(r'(?:password|passwd|token|key|secret|credential)\s*=\s*["\']([^"\']+)["\']', re.IGNORECASE),
        'model': re.compile(r'(?:model|MODEL)\s*=\s*["\']([^"\']+)["\']', re.IGNORECASE),
        'timeout': re.compile(r'(?:timeout|delay|retry|interval)\s*=\s*(\d+)', re.IGNORECASE),
        'domain': re.compile(r'["\']([a-zA-Z0-9-]+\.[a-zA-Z]{2,})["\']'),
    }
    
    def __init__(self, project_root: Path):
        self.project_root = project_root
        self.findings: Dict[str, List[Dict]] = defaultdict(list)
        self.summary: Dict[str, int] = defaultdict(int)
        self.env_keys: Set[str] = set()
        self.env_values: Dict[str, str] = {}
        
        # Load .env file
        self._load_env()
    
    def _load_env(self):
        """Load .env file and extract all keys and values."""
        env_path = self.project_root / ".env"
        if env_path.exists():
            load_dotenv(env_path)
            # Read all keys from .env
            with open(env_path, 'r') as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith('#'):
                        if '=' in line:
                            key, value = line.split('=', 1)
                            key = key.strip()
                            value = value.strip()
                            self.env_keys.add(key)
                            self.env_values[key] = value
            print(f"✅ Loaded .env with {len(self.env_keys)} keys")
        else:
            print(f"⚠️  .env not found at {env_path}")
    
    def _get_env_key(self, value: str) -> Tuple[str, bool]:
        """
        Find the matching .env key for a given value.
        Returns: (env_key, is_match) where is_match indicates exact match
        """
        # Exact match on value
        for key, val in self.env_values.items():
            if val == value:
                return key, True
        
        # Partial match on key name
        value_upper = value.upper().replace('.', '_').replace('-', '_').replace('@', '_')
        
        for key in self.env_keys:
            # Check if key contains the value (case insensitive)
            if value_upper in key.upper() or key.upper() in value_upper:
                return key, True
            
            # Check if key is similar
            if any(part in key.upper() for part in value_upper.split('_')):
                return key, True
        
        # Check common mappings
        common_mappings = {
            # Email
            'gmail.com': 'GMAIL_EMAIL',
            'imap.gmail.com': 'GMAIL_IMAP_SERVER',
            
            # LLM
            'localhost': 'LLM_HOST',
            '11434': 'LLM_PORT',
            'qwen2.5': 'LLM_MODEL',
            'llama': 'LLM_MODEL',
            
            # Logging
            'INFO': 'LOG_LEVEL',
            'DEBUG': 'LOG_LEVEL',
            'WARNING': 'LOG_LEVEL',
            'ERROR': 'LOG_LEVEL',
            
            # Learning
            'true': 'GMAIL_SELF_LEARN',
            'false': 'GMAIL_SELF_LEARN',
            '1000': 'GMAIL_MAX_LEARN_PATTERNS',
            
            # Paths
            '~/.gmail_agent': 'GMAIL_AGENT_DATA_DIR',
            '.gmail_agent': 'GMAIL_AGENT_DATA_DIR',
            
            # Scheduled times
            '08:00': 'SCHEDULE_GMAIL_TIME',
            '09:00': 'SCHEDULE_EXPENSES_TIME',
            '10:00': 'SCHEDULE_NOTES_TIME',
            '11:00': 'SCHEDULE_CREDIT_CARDS_TIME',
        }
        
        for common_value, env_key in common_mappings.items():
            if common_value.lower() == value.lower():
                if env_key in self.env_keys:
                    return env_key, True
        
        return None, False
    
    def scan_file(self, file_path: Path):
        """Scan a single Python file for hardcoded config."""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
                lines = content.splitlines()
        except Exception:
            return
        
        # Skip if it's settings.py or similar (where config is loaded)
        if file_path.name in ['settings.py', 'config.py', '__init__.py']:
            return
        
        for i, line in enumerate(lines, 1):
            # Skip comments
            if line.strip().startswith('#'):
                continue
            
            # Skip import lines
            if line.startswith('import ') or line.startswith('from '):
                continue
            
            # Skip lines with environment variable access
            if 'os.getenv' in line or 'os.environ' in line:
                continue
            
            # Skip if it's a config definition
            if 'Field(' in line and 'default=' in line:
                continue
            
            # Skip if it's in test file
            if 'test_' in file_path.name:
                continue
            
            # Check for hardcoded values
            for pattern_name, pattern in self.PATTERNS.items():
                matches = pattern.findall(line)
                for match in matches:
                    if isinstance(match, tuple):
                        match = match[0] if match else ''
                    
                    # Skip if it's a number in a calculation
                    if pattern_name == 'port' and match.isdigit():
                        if int(match) < 1024 or int(match) > 65535:
                            continue
                    
                    # Numeric config (port/timeout) is meaningful even at 1-2 digits
                    # (e.g. retry=5, timeout=30); the >2 length floor was silently
                    # dropping these. Keep a minimal floor only for free-text values.
                    min_len = 1 if pattern_name in ('port', 'timeout') else 3
                    if match and len(str(match)) >= min_len:
                        self._add_finding(file_path, i, line, match, pattern_name)
        
        # Check for file paths
        if 'Path(' in content:
            path_matches = re.findall(r'Path\s*\(["\']([^"\']+)["\']\)', content)
            for match in path_matches:
                if match and not match.startswith('settings.') and not match.startswith('Path('):
                    self._add_finding(file_path, 1, f'Path("{match}")', match, 'path')
    
    def _add_finding(self, file_path: Path, line_num: int, line: str, value: str, pattern_type: str):
        """Add a finding to the results."""
        # Try to find matching .env key
        env_key, is_match = self._get_env_key(value)
        
        if is_match and env_key:
            # Already in .env - report as INFO
            finding_type = '✅ USES .ENV'
            suggestion = f"Already uses {env_key} (value matches)"
        else:
            finding_type = '❌ HARDCODED'
            
            if env_key and env_key in self.env_keys:
                # Key exists but value doesn't match
                suggestion = f"Add {env_key}={value} to .env (current value: {self.env_values.get(env_key, '')})"
            elif env_key:
                # Key doesn't exist in .env
                suggestion = f"Add {env_key}={value} to .env"
            else:
                # Unknown key
                suggestion = f"Add new key: {value.upper().replace('.', '_').replace('-', '_').replace('@', '_')}={value} to .env"
        
        finding = {
            'file': str(file_path.relative_to(self.project_root)),
            'line': line_num,
            'code': line.strip()[:80],
            'value': value[:50],
            'pattern': pattern_type,
            'env_key': env_key,
            'is_match': is_match,
            'suggestion': suggestion,
            'type': finding_type
        }
        self.findings[pattern_type].append(finding)
        self.summary[pattern_type] += 1
    
    def scan_directory(self, directory: Path):
        """Scan all Python files in a directory."""
        for py_file in directory.rglob('*.py'):
            # Skip virtual environment
            if '.venv' in str(py_file) or '__pycache__' in str(py_file):
                continue
            self.scan_file(py_file)
    
    def print_report(self):
        """Print a formatted report."""
        print("\n" + "=" * 80)
        print(f"{Colors.BOLD}🔍 HARDCODED CONFIGURATION FINDINGS{Colors.RESET}")
        print("=" * 80)
        
        if not self.findings:
            print(f"\n{Colors.GREEN}✅ No hardcoded config found!{Colors.RESET}")
            return
        
        # Summary
        print(f"\n{Colors.YELLOW}📊 SUMMARY:{Colors.RESET}")
        print("-" * 40)
        total = 0
        for pattern_type, count in sorted(self.summary.items()):
            print(f"  {pattern_type:15s}: {count:3d} occurrences")
            total += count
        print(f"  {'TOTAL':15s}: {total:3d} occurrences")
        
        # Count findings by type (hardcoded vs using .env)
        hardcoded_count = 0
        env_count = 0
        for findings in self.findings.values():
            for f in findings:
                if f['is_match']:
                    env_count += 1
                else:
                    hardcoded_count += 1
        
        print(f"\n  {Colors.GREEN}✅ Already using .env: {env_count}{Colors.RESET}")
        print(f"  {Colors.RED}❌ Hardcoded (needs fix): {hardcoded_count}{Colors.RESET}")
        
        # Detailed findings by type
        for pattern_type, findings in sorted(self.findings.items()):
            print(f"\n{Colors.CYAN}{'─' * 80}{Colors.RESET}")
            print(f"{Colors.BOLD}📁 {pattern_type.upper()} {Colors.RESET}")
            print(f"{'─' * 80}")
            
            # Separate into hardcoded and using .env
            hardcoded = [f for f in findings if not f['is_match']]
            env_used = [f for f in findings if f['is_match']]
            
            if hardcoded:
                print(f"\n{Colors.RED}❌ NEEDS FIX:{Colors.RESET}")
                for finding in hardcoded[:20]:
                    env_key = finding.get('env_key', '')
                    env_display = f"{Colors.GREEN}→ .env: {env_key}{Colors.RESET}" if env_key else f"{Colors.YELLOW}→ No .env key found{Colors.RESET}"
                    
                    print(f"\n  📄 {finding['file']}:{finding['line']}")
                    print(f"     {Colors.RED}❌ {finding['value']}{Colors.RESET}")
                    print(f"     {env_display}")
                    print(f"     💡 {finding['suggestion']}")
                    print(f"     📝 {finding['code'][:60]}..." if len(finding['code']) > 60 else f"     📝 {finding['code']}")
                
                if len(hardcoded) > 20:
                    print(f"\n  ... and {len(hardcoded) - 20} more")
            
            if env_used:
                print(f"\n{Colors.GREEN}✅ ALREADY USING .ENV:{Colors.RESET}")
                for finding in env_used[:5]:
                    print(f"\n  📄 {finding['file']}:{finding['line']}")
                    print(f"     {Colors.GREEN}✅ {finding['value']} → .env:{finding['env_key']}{Colors.RESET}")
        
        print("\n" + "=" * 80)
        print(f"{Colors.BOLD}📋 RECOMMENDATIONS{Colors.RESET}")
        print("=" * 80)
        
        # Group by env key suggestions
        missing_keys = {}
        for findings in self.findings.values():
            for f in findings:
                if not f['is_match'] and f.get('env_key'):
                    if f['env_key'] not in self.env_keys:
                        missing_keys[f['env_key']] = missing_keys.get(f['env_key'], 0) + 1
        
        if missing_keys:
            print(f"\n{Colors.YELLOW}Add these to .env if not already present:{Colors.RESET}")
            for key, count in sorted(missing_keys.items(), key=lambda x: x[1], reverse=True)[:10]:
                print(f"  • {key} (used {count} times)")
        
        # Suggest new keys
        new_keys = {}
        for findings in self.findings.values():
            for f in findings:
                if not f['is_match'] and not f.get('env_key'):
                    suggestion = f['suggestion']
                    if 'Add new key:' in suggestion:
                        key = suggestion.split('Add new key: ')[1].split(' to .env')[0]
                        new_keys[key] = new_keys.get(key, 0) + 1
        
        if new_keys:
            print(f"\n{Colors.YELLOW}Suggested new .env keys:{Colors.RESET}")
            for key, count in sorted(new_keys.items(), key=lambda x: x[1], reverse=True)[:10]:
                print(f"  • {key} (used {count} times)")


def main():
    """Main entry point."""
    project_root = Path(__file__).resolve().parent.parent
    
    print(f"\n📂 Scanning project: {project_root}")
    print(f"   Looking for hardcoded configuration values...\n")
    
    finder = HardcodedConfigFinder(project_root)
    finder.scan_directory(project_root)
    finder.print_report()


if __name__ == "__main__":
    main()