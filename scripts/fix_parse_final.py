#!/usr/bin/env python3
# ============================================================
# Script: fix_parse_final.py
# Purpose: Fix JSON parsing for quoted keys
# ============================================================

import re
import sys
# Print script identification
print("\n" + "=" * 60)
with open(__file__) as f:
    print(''.join(f.readlines()[:4]), end='')
print("=" * 60 + "\n")
sys.path.insert(0, '/home/john/myrepo/ai_agent')

# Read the file
with open('/home/john/myrepo/ai_agent/agents/credit_card_chain.py', 'r') as f:
    content = f.read()

# Find the _parse_llm_response method and replace it
old_method_pattern = r'(    def _parse_llm_response\(self, response: str, filename: str\) -> List\[TransactionResult\]:.*?)(?=\n    def _detect_bank)'

new_method = '''    def _parse_llm_response(self, response: str, filename: str) -> List[TransactionResult]:
        try:
            # Log response for debugging
            logger.debug(f"LLM response for {filename}: {response[:300]}")
            
            # Remove markdown code blocks
            clean = re.sub(r'```(?:json)?|```', '', response).strip()
            
            # Find JSON part
            start = clean.find('{')
            end = clean.rfind('}')
            if start != -1 and end != -1:
                clean = clean[start:end+1]
            
            # Remove trailing commas
            clean = re.sub(r',\s*}', '}', clean)
            clean = re.sub(r',\s*]', ']', clean)
            
            # Fix quoted keys like "transactions" -> transactions
            # This handles both "key" and 'key'
            clean = re.sub(r'"([a-zA-Z_]+)"\s*:', r'\1:', clean)
            clean = re.sub(r"'([a-zA-Z_]+)'\s*:", r'\1:', clean)
            
            # Also handle case where the entire response is wrapped in quotes
            if clean.startswith('"') and clean.endswith('"'):
                clean = clean[1:-1]
                clean = clean.replace('\\"', '"')
            
            data = json.loads(clean)
            
            # Handle different key formats
            transactions_data = data.get('transactions')
            if transactions_data is None:
                # Try case-insensitive
                for key in data.keys():
                    if key.lower() == 'transactions':
                        transactions_data = data[key]
                        break
            
            if not transactions_data:
                logger.warning(f"No transactions found in LLM response for {filename}")
                return []
            
            results = []
            for tx_data in transactions_data:
                amount = tx_data.get('amount', 0)
                if isinstance(amount, str):
                    amount = float(amount.replace('$', '').replace(',', '')) if amount else 0
                
                result = TransactionResult(
                    success=True,
                    bank=tx_data.get('bank', 'Unknown'),
                    date=tx_data.get('date', ''),
                    merchant=tx_data.get('merchant', ''),
                    amount=abs(float(amount)),
                    currency=tx_data.get('currency', 'CAD'),
                    is_credit=tx_data.get('is_credit', False),
                    original_description=tx_data.get('description', '')
                )
                results.append(result)
            
            return results
            
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse LLM response for {filename}: {e}")
            logger.error(f"Response was: {response[:500]}")
            return []
        except Exception as e:
            logger.error(f"Unexpected error: {e}")
            return []
'''

# Replace using regex
content = re.sub(old_method_pattern, new_method, content, flags=re.DOTALL)

with open('/home/john/myrepo/ai_agent/agents/credit_card_chain.py', 'w') as f:
    f.write(content)

print("✅ Fixed JSON parsing for quoted keys")
