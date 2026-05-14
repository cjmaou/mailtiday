# ai_agent/agents/expenses_agent.py - Complete clean version

import os
import csv
import json
import re
import shutil
from pathlib import Path
from typing import Dict, List, Optional, Any
import logging
from datetime import datetime

logger = logging.getLogger(__name__)

class ExpensesAgent:
    """Agent for processing receipts and categorizing expenses"""
    
    def __init__(self, settings, llm_client):
        self.settings = settings
        self.llm_client = llm_client
        self.receipts_dir = Path(settings.receipts_dir)
        self.expenses_csv = Path(settings.expenses_csv)
        self.processed_dir = self.receipts_dir / 'processed'
        self.failed_dir = self.receipts_dir / 'failed'
        
        # Create directories
        self.receipts_dir.mkdir(parents=True, exist_ok=True)
        self.processed_dir.mkdir(exist_ok=True)
        self.failed_dir.mkdir(exist_ok=True)
        self.expenses_csv.parent.mkdir(parents=True, exist_ok=True)
        
        # Initialize CSV if not exists
        self._init_csv()
        
        logger.info(f"ExpensesAgent initialized. Receipts dir: {self.receipts_dir}")
        logger.info(f"CSV path: {self.expenses_csv}")
    
    def _init_csv(self):
        """Initialize expenses CSV if it doesn't exist"""
        if not self.expenses_csv.exists():
            with open(self.expenses_csv, 'w', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow([
                    'date', 'vendor', 'total', 'tax', 'category', 
                    'receipt_file', 'processed_date', 'status', 'notes'
                ])
            logger.info(f"Created new expenses CSV at: {self.expenses_csv}")
    
    def process_receipts(self) -> Dict[str, Any]:
        """Process all receipts in the folder - MAIN METHOD"""
        logger.info("=" * 40)
        logger.info("PROCESS_RECEIPTS CALLED")
        logger.info("=" * 40)
        
        try:
            receipts = self._get_receipt_files()
            
            if not receipts:
                logger.info("No receipts found")
                return {
                    "status": "no_receipts",
                    "message": "No receipts found in directory",
                    "successful": 0,
                    "failed": 0,
                    "total_amount": 0.0
                }
            
            logger.info(f"Found {len(receipts)} receipts to process")
            
            successful = []
            failed = []
            
            for receipt in receipts:
                try:
                    logger.info(f"Processing: {receipt.name}")
                    
                    extracted = self._extract_with_llm(receipt)
                    
                    if extracted and extracted.get('total', 0) > 0:
                        self._save_to_csv(extracted, status="success")
                        successful.append(extracted)
                        self._move_to_processed(receipt, success=True)
                        logger.info(f"✅ Successfully processed: {receipt.name}")
                    else:
                        failed.append({"file": receipt.name, "error": "Invalid extraction"})
                        self._move_to_processed(receipt, success=False)
                        logger.warning(f"❌ Failed to process: {receipt.name}")
                        
                except Exception as e:
                    logger.error(f"Error processing {receipt.name}: {e}")
                    failed.append({"file": receipt.name, "error": str(e)})
                    self._move_to_processed(receipt, success=False)
            
            result = {
                "status": "success",
                "successful": len(successful),
                "failed": len(failed),
                "total_amount": sum(e.get('total', 0) for e in successful),
                "successful_receipts": [s.get('receipt_file') for s in successful],
                "failed_receipts": failed,
                "message": f"Processed {len(successful)} successfully, {len(failed)} failed"
            }
            
            logger.info(f"Processing complete: {result}")
            return result
            
        except Exception as e:
            logger.error(f"process_receipts error: {e}", exc_info=True)
            return {
                "status": "error",
                "message": str(e),
                "successful": 0,
                "failed": 0,
                "total_amount": 0.0
            }
    
    def _get_receipt_files(self) -> List[Path]:
        """Get all receipt files that haven't been processed"""
        all_files = []
        extensions = ['*.txt', '*.pdf', '*.jpg', '*.jpeg', '*.png']
        
        for ext in extensions:
            all_files.extend(self.receipts_dir.glob(ext))
        
        processed_names = set()
        if self.processed_dir.exists():
            processed_names.update([f.name for f in self.processed_dir.glob("*")])
        if self.failed_dir.exists():
            processed_names.update([f.name for f in self.failed_dir.glob("*")])
        
        unprocessed = [f for f in all_files if f.name not in processed_names]
        return unprocessed
    
    def _extract_with_llm(self, receipt_path: Path) -> Optional[Dict[str, Any]]:
        """Extract receipt data using LLM with better error handling"""
        try:
            content = self._read_file_content(receipt_path)
            
            if not content or len(content.strip()) == 0:
                logger.warning(f"Empty or unreadable file: {receipt_path.name}")
                content = f"Receipt file: {receipt_path.stem}"
            
            if len(content) > 1500:
                content = content[:1500] + "..."
            
            prompt = f"""Extract receipt information from this text. Return ONLY valid JSON.

Receipt text:
{content}

Return a JSON object with these exact fields:
{{
    "vendor": "name of store or business",
    "total": 0.00,
    "tax": 0.00,
    "category": "food",
    "date": "YYYY-MM-DD"
}}

IMPORTANT:
- Look for "TOTAL", "Total:", "Amount Due:"
- total should be the final amount including tax
- If you find a total like $29.24, extract 29.24
- category: food, grocery, transport, shopping, entertainment, other

ONLY return the JSON, no other text.
"""
            
            response = self.llm_client.generate(prompt)
            logger.info(f"LLM response for {receipt_path.name}: {response[:200]}")
            
            # Parse JSON
            json_match = re.search(r'\{[^{}]*\}', response, re.DOTALL)
            if json_match:
                try:
                    data = json.loads(json_match.group())
                except json.JSONDecodeError:
                    json_str = json_match.group().replace("'", '"')
                    try:
                        data = json.loads(json_str)
                    except:
                        data = {}
            else:
                data = {}
            
            # Extract vendor
            vendor = data.get('vendor')
            if not vendor or vendor == 'null':
                vendor = receipt_path.stem.replace('_', ' ').replace('-', ' ').title()
                if len(vendor) > 30:
                    vendor = "Unknown"
            
            # Extract total
            total = None
            try:
                total_val = data.get('total')
                if total_val is not None and total_val != 'null':
                    total = float(total_val)
            except (ValueError, TypeError):
                total = None
            
            # If total not found, search in content
            if total is None or total == 0:
                total_patterns = [
                    r'TOTAL\s*[:$]\s*(\d+\.\d{2})',
                    r'Total\s*[:$]\s*(\d+\.\d{2})',
                    r'Amount Due\s*[:$]\s*(\d+\.\d{2})',
                ]
                for pattern in total_patterns:
                    match = re.search(pattern, content, re.IGNORECASE)
                    if match:
                        total = float(match.group(1))
                        logger.info(f"Found total in content: ${total}")
                        break
            
            if total is None or total == 0:
                logger.warning(f"Could not extract total for {receipt_path.name}")
                return None
            
            # Extract tax
            tax = 0.0
            try:
                tax_val = data.get('tax')
                if tax_val is not None and tax_val != 'null':
                    tax = float(tax_val)
            except (ValueError, TypeError):
                pass
            
            # Extract category
            category = data.get('category', 'other')
            valid_categories = ['food', 'grocery', 'transport', 'shopping', 'entertainment', 'other']
            if category not in valid_categories:
                category = 'other'
            
            # Extract date
            receipt_date = data.get('date')
            if not receipt_date or receipt_date == 'null':
                receipt_date = datetime.now().strftime("%Y-%m-%d")
            
            result = {
                "receipt_file": receipt_path.name,
                "processed_date": datetime.now().isoformat(),
                "date": receipt_date,
                "vendor": vendor,
                "total": total,
                "tax": tax,
                "category": category,
                "notes": f"Auto-processed from {receipt_path.suffix}"
            }
            
            logger.info(f"✅ Extracted: Vendor={result['vendor']}, Total=${result['total']:.2f}, Tax=${result['tax']:.2f}")
            
            if total > 0:
                return result
            else:
                return None
                
        except Exception as e:
            logger.error(f"Extraction error for {receipt_path.name}: {e}")
            return None
    
    def _read_file_content(self, file_path: Path) -> str:
        """Read content from various file types"""
        try:
            suffix = file_path.suffix.lower()
            
            if suffix == '.txt':
                with open(file_path, 'r', encoding='utf-8') as f:
                    return f.read()
                    
            elif suffix == '.pdf':
                try:
                    import PyPDF2
                    text = ""
                    with open(file_path, 'rb') as f:
                        reader = PyPDF2.PdfReader(f)
                        for page in reader.pages:
                            page_text = page.extract_text()
                            if page_text:
                                text += page_text + "\n"
                    if text.strip():
                        logger.info(f"Extracted {len(text)} chars from PDF")
                        return text
                    else:
                        return f"PDF file: {file_path.stem}"
                except ImportError:
                    return f"PDF file: {file_path.name} (PyPDF2 not installed)"
                except Exception as e:
                    logger.error(f"PDF extraction error: {e}")
                    return f"PDF file: {file_path.stem}"
                    
            else:
                with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                    return f.read()
                    
        except Exception as e:
            logger.error(f"Error reading {file_path}: {e}")
            return f"File: {file_path.name}"
    
    def _save_to_csv(self, data: Dict, status: str = "success"):
        """Save extracted data to CSV"""
        csv_fields = ['date', 'vendor', 'total', 'tax', 'category', 
                     'receipt_file', 'processed_date', 'status', 'notes']
        
        clean_data = {}
        for field in csv_fields:
            if field in data:
                clean_data[field] = data[field]
            else:
                if field == 'status':
                    clean_data[field] = status
                elif field == 'notes':
                    clean_data[field] = "Auto-processed"
                else:
                    clean_data[field] = ""
        
        file_exists = self.expenses_csv.exists()
        
        with open(self.expenses_csv, 'a', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=csv_fields)
            if not file_exists:
                writer.writeheader()
            writer.writerow(clean_data)
        
        logger.info(f"Saved to CSV: {data.get('receipt_file')}")
    
    def _move_to_processed(self, receipt_path: Path, success: bool = True):
        """Move receipt to processed or failed folder"""
        try:
            if success:
                dest_dir = self.processed_dir
            else:
                dest_dir = self.failed_dir
            
            dest_path = dest_dir / receipt_path.name
            shutil.move(str(receipt_path), str(dest_path))
            logger.info(f"Moved {receipt_path.name} to {dest_dir.name}/")
            
        except Exception as e:
            logger.error(f"Error moving {receipt_path.name}: {e}")
    
    def get_expense_summary(self) -> Dict[str, Any]:
        """Get expense summary from CSV"""
        import pandas as pd
        
        if not self.expenses_csv.exists():
            return {"status": "no_data", "message": "No expense data available"}
        
        try:
            df = pd.read_csv(self.expenses_csv)
            
            if 'status' in df.columns:
                df = df[df['status'] == 'success']
            
            if df.empty:
                return {"status": "no_data", "message": "No successful expenses"}
            
            df['total'] = pd.to_numeric(df['total'], errors='coerce')
            df = df[df['total'] > 0]
            
            if df.empty:
                return {"status": "no_data", "message": "No expenses with total > 0"}
            
            summary = {
                "status": "success",
                "total_expenses": float(df['total'].sum()),
                "average_expense": float(df['total'].mean()),
                "transaction_count": len(df),
                "by_category": df.groupby('category')['total'].sum().to_dict(),
                "by_vendor": df.groupby('vendor')['total'].sum().head(10).to_dict()
            }
            
            return summary
            
        except Exception as e:
            logger.error(f"Summary error: {e}")
            return {"status": "error", "message": str(e)}

__all__ = ['ExpensesAgent']