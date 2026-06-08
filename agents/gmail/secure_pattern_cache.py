# ai_agent/agents/gmail/secure_pattern_cache.py

"""Secure, self-learning pattern cache with encryption."""

import json
import hashlib
import base64
import logging
import zlib
import platform
import uuid
from pathlib import Path
from datetime import datetime
from typing import Dict, Optional, List
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC  # FIXED IMPORT

logger = logging.getLogger(__name__)


class SecurePatternCache:
    """Secure self-learning pattern cache with encryption."""
    
    def __init__(self, license_key: Optional[str] = None):
        self.cache_file = Path(__file__).parent / "pattern_cache.enc"
        self.license_key = license_key
        self.machine_id = self._get_machine_id()
        self.cipher = self._get_cipher()
        self.patterns = []
        self._stats = {"hits": 0, "misses": 0, "learned": 0}
        self._load()
    
    def _get_machine_id(self) -> str:
        """Get unique machine identifier."""
        identifiers = [
            platform.node(),
            str(uuid.getnode()),
            platform.machine(),
            platform.processor(),
        ]
        
        try:
            machine_id = Path("/etc/machine-id").read_text().strip()
            identifiers.append(machine_id)
        except:
            pass
        
        try:
            import subprocess
            result = subprocess.run(['vol', 'C:'], capture_output=True, text=True)
            identifiers.append(result.stdout)
        except:
            pass
        
        combined = "|".join(identifiers)
        return hashlib.sha256(combined.encode()).hexdigest()[:32]
    
    def _get_cipher(self) -> Fernet:
        """Get encryption cipher with machine binding."""
        salt = b'pattern_cache_salt_v2'
        
        # FIXED: Use PBKDF2HMAC
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=100000,
        )
        
        key = base64.urlsafe_b64encode(kdf.derive(self.machine_id.encode()))
        return Fernet(key)
    
    def _encrypt_data(self, data: Dict) -> bytes:
        """Encrypt pattern data before saving."""
        json_str = json.dumps(data, indent=2)
        compressed = zlib.compress(json_str.encode())
        encrypted = self.cipher.encrypt(compressed)
        return encrypted
    
    def _decrypt_data(self, encrypted: bytes) -> Dict:
        """Decrypt pattern data."""
        decrypted = self.cipher.decrypt(encrypted)
        decompressed = zlib.decompress(decrypted)
        return json.loads(decompressed.decode())
    
    def _load(self):
        """Load and decrypt patterns from cache file."""
        if not self.cache_file.exists():
            logger.info("No existing pattern cache, starting fresh")
            return
        
        try:
            encrypted = self.cache_file.read_bytes()
            data = self._decrypt_data(encrypted)
            
            # Verify machine binding
            if data.get("machine_id") != self.machine_id:
                logger.warning("Pattern cache from different machine - ignoring")
                return
            
            self.patterns = data.get("patterns", [])
            self._stats = data.get("stats", {"hits": 0, "misses": 0, "learned": 0})
            logger.info(f"📚 Loaded {len(self.patterns)} encrypted patterns")
            
        except Exception as e:
            logger.warning(f"Failed to load pattern cache: {e}")
            self.patterns = []
    
    def _save(self):
        """Encrypt and save patterns to cache file."""
        try:
            data = {
                "version": "2.0",
                "machine_id": self.machine_id,
                "updated": datetime.now().isoformat(),
                "patterns": self.patterns,
                "stats": self._stats
            }
            
            encrypted = self._encrypt_data(data)
            self.cache_file.write_bytes(encrypted)
            
            try:
                self.cache_file.chmod(0o600)
            except:
                pass
                
        except Exception as e:
            logger.warning(f"Failed to save pattern cache: {e}")
    
    def _create_key(self, body: str, subject: str) -> str:
        """Create a hash key from email content."""
        content = f"{subject}|{body[:500]}"
        return hashlib.md5(content.encode()).hexdigest()[:16]
    
    def _extract_indicators(self, body: str) -> List[str]:
        """Extract key indicators that identify this email format."""
        indicators = []
        label_patterns = [
            "Purchase Amount:",
            "Transaction Description:",
            "Merchant:",
            "towards",
            "Transaction Date:",
            "Card ending in",
            "************"
        ]
        
        for label in label_patterns:
            if label in body:
                indicators.append(label)
        
        return indicators
    
    def get(self, body: str, subject: str) -> Optional[Dict]:
        """Check if this email matches a cached pattern."""
        import re
        
        key = self._create_key(body, subject)
        
        for pattern in self.patterns:
            if pattern.get("key") == key:
                self._stats["hits"] += 1
                pattern["uses"] = pattern.get("uses", 0) + 1
                pattern["last_used"] = datetime.now().isoformat()
                self._save()
                logger.debug(f"📚 CACHE HIT: {pattern.get('result', {}).get('vendor')}")
                return pattern.get("result")
            
            indicators = pattern.get("indicators", [])
            if indicators and all(ind in body for ind in indicators):
                result = {}
                
                amount_pattern = pattern.get("amount_pattern")
                if amount_pattern:
                    match = re.search(amount_pattern, body, re.IGNORECASE)
                    if match:
                        try:
                            result["amount"] = float(match.group(1))
                        except:
                            pass
                
                vendor_pattern = pattern.get("vendor_pattern")
                if vendor_pattern:
                    match = re.search(vendor_pattern, body, re.IGNORECASE)
                    if match:
                        vendor = match.group(1).strip()
                        if vendor.startswith('WWW '):
                            vendor = vendor[4:]
                        result["vendor"] = vendor
                
                if result.get("amount", 0) > 0 and result.get("vendor"):
                    self._stats["hits"] += 1
                    pattern["uses"] = pattern.get("uses", 0) + 1
                    self._save()
                    logger.info(f"📚 CACHE HIT (regex): {result.get('vendor')} ${result.get('amount')}")
                    
                    stored = pattern.get("result", {})
                    stored.update(result)
                    return stored
        
        self._stats["misses"] += 1
        return None
    
    def learn(self, body: str, subject: str, extracted: Dict):
        """Learn a new pattern from successful extraction."""
        import re
        
        key = self._create_key(body, subject)
        
        for pattern in self.patterns:
            if pattern.get("key") == key:
                return
        
        indicators = self._extract_indicators(body)
        
        # Create regex patterns
        amount_pattern = r'\$\s*(\d+\.\d{2})'
        vendor_pattern = ""
        
        vendor = extracted.get("vendor", "")
        if vendor and vendor in body:
            idx = body.find(vendor)
            start = max(0, idx - 50)
            end = min(len(body), idx + len(vendor) + 30)
            context = body[start:end]
            
            if "Transaction Description:" in context:
                vendor_pattern = r'Transaction Description:\s*(.+?)(?:\n|$)'
            elif "Merchant:" in context:
                vendor_pattern = r'Merchant:\s*(.+?)(?:\n|$)'
            elif "towards" in context:
                vendor_pattern = r'towards\s+(.+?)(?:\.|\n|$)'
        
        new_pattern = {
            "key": key,
            "indicators": indicators,
            "amount_pattern": amount_pattern,
            "vendor_pattern": vendor_pattern,
            "date_pattern": r'(?:Transaction Date:|Date:)\s*(.+?)(?:\n|$)',
            "card_pattern": r'\*{8,}(\d{4})',
            "result": {
                "vendor": extracted.get("vendor", ""),
                "amount": extracted.get("amount", 0),
                "category": extracted.get("category", "bank_transaction"),
                "action": extracted.get("action", "generate"),
                "date": extracted.get("date", ""),
                "card_last4": extracted.get("card_last4", "0000")
            },
            "uses": 1,
            "created": datetime.now().isoformat(),
            "last_used": datetime.now().isoformat()
        }
        
        self.patterns.append(new_pattern)
        self._stats["learned"] += 1
        self._save()
        logger.info(f"📚 Learned new pattern: {extracted.get('vendor')} ${extracted.get('amount')}")
    
    def get_stats(self) -> Dict:
        """Get cache statistics."""
        total = self._stats["hits"] + self._stats["misses"]
        hit_rate = round(self._stats["hits"] / (total + 1) * 100, 1)
        
        return {
            "total_patterns": len(self.patterns),
            "hits": self._stats["hits"],
            "misses": self._stats["misses"],
            "learned": self._stats["learned"],
            "hit_rate": hit_rate
        }


# Global instance
_pattern_cache = None


def get_pattern_cache() -> SecurePatternCache:
    """Get the global secure pattern cache instance."""
    global _pattern_cache
    if _pattern_cache is None:
        _pattern_cache = SecurePatternCache()
    return _pattern_cache