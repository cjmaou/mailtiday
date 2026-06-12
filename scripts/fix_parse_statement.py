#!/usr/bin/env python3
# ============================================================
# Script: fix_parse_statement.py
# Purpose: Update _parse_statement to use raw text for LLM
# ============================================================

import sys
print("\n" + "=" * 60)
with open(__file__) as f:
    print(''.join(f.readlines()[:4]), end='')
print("=" * 60 + "\n")

sys.path.insert(0, '/home/john/myrepo/ai_agent')
from pathlib import Path

agent_file = Path('/home/john/myrepo/ai_agent/agents/credit_card_agent.py')
content = agent_file.read_text()

old_method = '''    def _parse_statement(self, pdf_path: Path) -> List[Transaction]:
        """Parse PDF using chain of responsibility (self-learning)"""
        content = self._extract_pdf_text(pdf_path)
        
        if not content:
            logger.warning(f"No text extracted from {pdf_path.name}")
            return []
        
        # Process through chain (cache → regex → LLM)
        results = self.chain.process_pdf(content, pdf_path.name)'''

new_method = '''    def _parse_statement(self, pdf_path: Path) -> List[Transaction]:
        """Parse PDF using chain of responsibility (self-learning)"""
        # Get cleaned text for regex (preserves structure)
        content = self._extract_pdf_text(pdf_path)
        # Get raw text for LLM (no cleaning)
        raw_content = self._extract_pdf_text_raw(pdf_path)
        
        if not content and not raw_content:
            logger.warning(f"No text extracted from {pdf_path.name}")
            return []
        
        # Use raw content for LLM processing (preserves merchant names)
        llm_content = raw_content if raw_content else content
        
        # Process through chain (cache → regex → LLM)
        results = self.chain.process_pdf(llm_content, pdf_path.name)'''

if old_method in content:
    content = content.replace(old_method, new_method)
    agent_file.write_text(content)
    print("✅ Updated _parse_statement to use raw text for LLM")
else:
    print("Method not found - checking current version")
    # Show current method for debugging
    import re
    match = re.search(r'(    def _parse_statement.*?)(?=\n    def [a-z_]+|\Z)', content, re.DOTALL)
    if match:
        print("Current method excerpt:")
        print(match.group(1)[:500])
