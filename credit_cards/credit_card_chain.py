# ai_agent/agents/credit_card_chain.py

import re
import json
import logging
from abc import ABC, abstractmethod
from typing import Dict, Optional, List, Any
from dataclasses import dataclass, asdict
from pathlib import Path

from .structured_bank_cache import get_structured_bank_cache
from .bank_pattern_loader import get_bank_pattern_loader

logger = logging.getLogger(__name__)


@dataclass
class TransactionResult:
    """Extracted transaction result."""
    success: bool = False
    bank: str = ""
    date: str = ""
    merchant: str = ""
    amount: float = 0.0
    currency: str = "CAD"
    is_credit: bool = False
    original_description: str = ""
    errors: List[str] = None
    
    def __post_init__(self):
        if self.errors is None:
            self.errors = []
    
    def to_dict(self) -> Dict:
        return asdict(self)


class PDFHandler(ABC):
    """Abstract handler for PDF processing."""
    
    def __init__(self):
        self._next_handler = None
    
    def set_next(self, handler):
        self._next_handler = handler
        return handler
    
    def handle(self, pdf_data: Dict) -> Optional[List[TransactionResult]]:
        result = self._process(pdf_data)
        if result is not None:
            return result
        if self._next_handler:
            return self._next_handler.handle(pdf_data)
        return None
    
    @abstractmethod
    def _process(self, pdf_data: Dict) -> Optional[List[TransactionResult]]:
        pass


class StructuredBankCacheHandler(PDFHandler):
    """Check structured cache first (fast path)."""
    
    def __init__(self):
        super().__init__()
        self.cache = get_structured_bank_cache()
    
    def _process(self, pdf_data: Dict) -> Optional[List[TransactionResult]]:
        content = pdf_data.get("content", "")
        filename = pdf_data.get("filename", "")
        
        pattern = self.cache.get_pattern(content, filename)
        
        if pattern and pattern.get("transactions"):
            logger.info(f"📚 CACHE HIT: {filename}")
            results = []
            for tx in pattern["transactions"]:
                result = TransactionResult(
                    success=True,
                    bank=pattern.get("bank", "Unknown"),
                    date=tx.get("date", ""),
                    merchant=tx.get("merchant", ""),
                    amount=tx.get("amount", 0),
                    currency=tx.get("currency", "CAD"),
                    is_credit=tx.get("is_credit", False),
                    original_description=tx.get("original_description", "")
                )
                results.append(result)
            return results
        
        return None


class RegexBankParserHandler(PDFHandler):
    """Parse using bank-specific regex patterns."""
    
    def __init__(self):
        super().__init__()
        self.pattern_loader = get_bank_pattern_loader()
    
    def _process(self, pdf_data: Dict) -> Optional[List[TransactionResult]]:
        content = pdf_data.get("content", "")
        filename = pdf_data.get("filename", "")
        
        bank = self._detect_bank(content, filename)
        if not bank:
            return None
        
        patterns = self.pattern_loader.get_patterns(bank)
        if not patterns:
            return None
        
        results = self._extract_with_regex(content, patterns, bank)
        
        if results:
            logger.info(f"🔧 REGEX MATCH: {bank} - {len(results)} transactions from {filename}")
            return results
        
        return None
    
    def _detect_bank(self, content: str, filename: str) -> str:
        content_lower = content.lower()
        
        if 'rbc' in content_lower or 'royal bank' in content_lower:
            return 'rbc'
        if 'capital one' in content_lower or 'capitalone' in content_lower:
            return 'capital_one'
        if 'american express' in content_lower or 'amex' in content_lower:
            return 'amex'
        if 'rogers' in content_lower or 'rogers bank' in content_lower:
            return 'rogers'
        
        return None
    
    def _extract_with_regex(self, content: str, patterns: Dict, bank: str) -> List[TransactionResult]:
        results = []
        transaction_patterns = patterns.get("patterns", [])
        
        for pattern_str in transaction_patterns:
            try:
                pattern = re.compile(pattern_str, re.IGNORECASE | re.MULTILINE | re.DOTALL)
                matches = pattern.findall(content)
                
                for match in matches:
                    result = self._parse_match(match, patterns, bank)
                    if result and result.amount > 0:
                        results.append(result)
                
                if results:
                    break
                    
            except re.error as e:
                logger.warning(f"Invalid regex pattern for {bank}: {e}")
                continue
        
        return results
    
    def _parse_match(self, match, patterns: Dict, bank: str) -> Optional[TransactionResult]:
        try:
            if bank == 'rbc':
                if len(match) >= 4:
                    date = self._convert_date(match[0])
                    merchant = self._clean_merchant(match[2])
                    amount = float(match[3].replace(',', ''))
                    
                    return TransactionResult(
                        success=True, bank="RBC", date=date, merchant=merchant,
                        amount=abs(amount), currency="CAD", is_credit=amount < 0,
                        original_description=" ".join(match)
                    )
            
            elif bank == 'capital_one':
                if len(match) >= 4:
                    merchant = self._clean_merchant(match[2])
                    amount = float(match[3].replace(',', ''))
                    
                    return TransactionResult(
                        success=True, bank="Capital One", merchant=merchant,
                        amount=abs(amount), currency="USD", is_credit=amount < 0,
                        original_description=" ".join(match)
                    )
            
            elif bank == 'amex':
                if len(match) >= 3:
                    date = self._normalize_date(match[0])
                    merchant = self._clean_merchant(match[1])
                    amount = float(match[2].replace(',', ''))
                    
                    return TransactionResult(
                        success=True, bank="American Express", date=date, merchant=merchant,
                        amount=abs(amount), currency="CAD", is_credit=amount < 0,
                        original_description=" ".join(match)
                    )
            
            elif bank == 'rogers':
                if len(match) >= 3:
                    merchant = self._clean_merchant(match[1])
                    amount = float(match[2].replace(',', ''))
                    
                    return TransactionResult(
                        success=True, bank="Rogers Bank", date=match[0], merchant=merchant,
                        amount=abs(amount), currency="CAD", is_credit=amount < 0,
                        original_description=" ".join(match)
                    )
            
        except Exception as e:
            logger.debug(f"Parse error for {bank}: {e}")
        
        return None
    
    def _convert_date(self, date_str: str) -> str:
        from datetime import datetime
        
        month_map = {'JAN':1,'FEB':2,'MAR':3,'APR':4,'MAY':5,'JUN':6,'JUL':7,'AUG':8,'SEP':9,'OCT':10,'NOV':11,'DEC':12}
        parts = date_str.strip().split()
        if len(parts) >= 2:
            month = month_map.get(parts[0][:3].upper(), 1)
            try:
                day = int(parts[1])
                year = datetime.now().year
                if month == 1 and datetime.now().month == 12:
                    year += 1
                return f"{year}-{month:02d}-{day:02d}"
            except ValueError:
                pass
        return datetime.now().strftime("%Y-%m-%d")
    
    def _normalize_date(self, date_str: str) -> str:
        from datetime import datetime
        for fmt in ['%m/%d/%Y', '%Y-%m-%d', '%d/%m/%Y']:
            try:
                return datetime.strptime(date_str.strip(), fmt).strftime('%Y-%m-%d')
            except ValueError:
                continue
        return datetime.now().strftime("%Y-%m-%d")
    
    def _clean_merchant(self, text: str) -> str:
        if not text:
            return "Unknown"
        text = re.sub(r'^(PURCHASE|PAYMENT|BILL\s+PAYMENT|TRANSFER)\s+', '', text, flags=re.IGNORECASE)
        text = re.sub(r'\d{8,}', '', text)
        text = re.sub(r'[^\w\s]', ' ', text)
        text = ' '.join(text.split())
        return text[:40] if text else "Unknown"


class LLMBankParserHandler(PDFHandler):
    """Use LLM as fallback - LEARNS pattern for future."""
    
    def __init__(self, llm_client, structured_cache):
        super().__init__()
        self.llm_client = llm_client
        self.structured_cache = structured_cache
    
    def _process(self, pdf_data: Dict) -> Optional[List[TransactionResult]]:
        content = pdf_data.get("content", "")
        filename = pdf_data.get("filename", "")
        
        logger.info(f"🤖 LLM parsing {filename} - will learn pattern")
        
        from .secure_bank_loader import get_bank_prompt
        prompt_template = get_bank_prompt("extraction")
        
        content_preview = content[:8000] if len(content) > 8000 else content
        prompt = prompt_template.format(filename=filename, content=content_preview)
        
        try:
            response = self.llm_client.generate(prompt)
            transactions = self._parse_llm_response(response, filename)
            
            if transactions:
                bank = self._detect_bank(content, filename)
                
                # LEARN pattern for future
                self.structured_cache.learn_pattern(
                    content=content,
                    filename=filename,
                    transactions=transactions,
                    bank=bank
                )
                logger.info(f"📚 LEARNED pattern for {bank} from {filename}")
            
            return transactions
            
        except Exception as e:
            logger.error(f"LLM parsing failed for {filename}: {e}")
            return None
    
    def _parse_llm_response(self, response: str, filename: str) -> List[TransactionResult]:
        try:
            # Log response for debugging
            logger.debug(f"LLM response for {filename}: {response[:300]}")
            
            # Remove markdown code blocks
            clean = re.sub(r'```(?:json)?|```', '', response).strip()
            
            # Find the JSON part (between first { and last })
            start = clean.find('{')
            end = clean.rfind('}')
            if start != -1 and end != -1:
                clean = clean[start:end+1]
            
            # Fix common JSON issues
            # Remove trailing commas
            clean = re.sub(r',\s*}', '}', clean)
            clean = re.sub(r',\s*]', ']', clean)
            
            data = json.loads(clean)
            
            # Handle different key formats
            transactions_data = data.get('transactions')
            if transactions_data is None:
                # Try with quoted key
                for key in data.keys():
                    if 'transaction' in key.lower():
                        transactions_data = data[key]
                        break
            
            if not transactions_data:
                logger.warning(f"No transactions found in LLM response for {filename}")
                return []
            
            transactions = []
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
                transactions.append(result)
            
            return transactions
            
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse LLM response for {filename}: {e}")
            logger.error(f"Response was: {response[:500]}")
            return []
        except Exception as e:
            logger.error(f"Unexpected error parsing LLM response for {filename}: {e}")
            return []
    
    def _detect_bank(self, content: str, filename: str) -> str:
        content_lower = content.lower()
        if 'rbc' in content_lower or 'royal bank' in content_lower:
            return 'rbc'
        if 'capital one' in content_lower or 'capitalone' in content_lower:
            return 'capital_one'
        if 'american express' in content_lower or 'amex' in content_lower:
            return 'amex'
        if 'rogers' in content_lower:
            return 'rogers'
        return 'unknown'


class CreditCardChain:
    """Main chain builder for credit card PDF processing."""
    
    def __init__(self, llm_client=None):
        self.llm_client = llm_client
        self.structured_cache = get_structured_bank_cache()
        self._chain = self._build_chain()
    
    def _build_chain(self):
        cache_handler = StructuredBankCacheHandler()
        regex_handler = RegexBankParserHandler()
        llm_handler = LLMBankParserHandler(self.llm_client, self.structured_cache)
        
        cache_handler.set_next(regex_handler)
        regex_handler.set_next(llm_handler)
        
        return cache_handler
    
    def process_pdf(self, content: str, filename: str) -> List[TransactionResult]:
        pdf_data = {"content": content, "filename": filename}
        results = self._chain.handle(pdf_data)
        
        if results is None:
            logger.warning(f"No transactions extracted from {filename}")
            return []
        
        return results


def create_credit_card_chain(llm_client):
    return CreditCardChain(llm_client)