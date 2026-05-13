# ai_agent/agents/expenses_agent.py - Fixed to only process on success

import os
import csv
import json
from pathlib import Path
from typing import Dict, List, Optional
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
        
        # Create directories
        self.receipts_dir.mkdir(parents=True, exist_ok=True)
        self.expenses_csv.parent.mkdir(parents=True, exist_ok=True)
        
        # Initialize CSV if not exists
        self._init_csv()
        
        # Track processed files to avoid reprocessing
        self.processed_files = self._get_processed_files()
        
        logger.info(f"ExpensesAgent initialized. Already processed: {len(self.processed_files)} files")
    
    def _init_csv(self):
        """Initialize expenses CSV if it doesn't exist"""
        if not self.expenses_csv.exists():
            with open(self.expenses_csv, 'w', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow([
                    'date', 'vendor', 'total', 'tax', 'category', 
                    'receipt_file', 'processed_date', 'status', 'notes'
                ])
    
    def process_receipts(self) -> Dict:
        """Process all receipts in the folder - only successful extractions are saved"""
        try:
            receipts = self._get_unprocessed_receipts()
            
            if not receipts:
                return {
                    "status": "no_receipts", 
                    "message": "No new receipts found",
                    "processed_count": 0,
                    "successful": 0,
                    "failed": 0
                }
            
            logger.info(f"Found {len(receipts)} new receipts to process")
            
            successful = []
            failed = []
            
            for receipt in receipts:
                try:
                    logger.info(f"Processing receipt: {receipt.name}")
                    
                    # Extract data from receipt
                    extracted_data = self._extract_receipt_data(receipt)
                    
                    # Check if extraction was successful (not default values)
                    if self._is_valid_extraction(extracted_data):
                        # Save to CSV with success status
                        self._save_to_csv(extracted_data, status="success")
                        successful.append(extracted_data)
                        logger.info(f"✅ Successfully processed receipt: {receipt.name}")
                        
                        # Move processed receipt to processed folder
                        self._mark_as_processed(receipt, success=True)
                    else:
                        # Extraction failed, don't save and don't mark as processed
                        failed.append({
                            "file": receipt.name,
                            "error": "Extraction returned invalid/default data (LLM unavailable or bad receipt)"
                        })
                        logger.warning(f"❌ Invalid extraction for {receipt.name} - will retry later")
                        # DO NOT mark as processed - file stays for retry
                        
                except Exception as e:
                    logger.error(f"Error processing {receipt.name}: {e}")
                    failed.append({
                        "file": receipt.name,
                        "error": str(e)
                    })
                    # DO NOT mark as processed - will retry later
            
            result = {
                "status": "success",
                "processed_count": len(successful) + len(failed),
                "successful": len(successful),
                "failed": len(failed),
                "successful_receipts": [s['receipt_file'] for s in successful],
                "failed_receipts": failed,
                "total_amount": sum(e['total'] for e in successful),
                "message": f"Processed {len(successful)} successfully, {len(failed)} failed and will be retried"
            }
            
            # Log summary
            logger.info(f"Processing complete: {result['successful']} successful, {result['failed']} failed")
            
            return result
            
        except Exception as e:
            logger.error(f"Error processing receipts: {e}")
            return {
                "status": "error",
                "message": str(e),
                "processed_count": 0,
                "successful": 0,
                "failed": 0
            }
    
    # Update the _is_valid_extraction method
    def _is_valid_extraction(self, data: Dict) -> bool:
        """Check if extraction returned valid data (not just defaults)"""
        
        # Consider extraction valid if:
        # 1. Total is greater than 0, OR
        # 2. Vendor is not "Unknown", OR
        # 3. Tax is greater than 0
        
        total = data.get('total', 0)
        vendor = data.get('vendor', '')
        tax = data.get('tax', 0)
        
        # Convert to float if string
        if isinstance(total, str):
            try:
                total = float(total.replace('$', '').replace(',', ''))
            except:
                total = 0
        
        if isinstance(tax, str):
            try:
                tax = float(tax.replace('$', '').replace(',', ''))
            except:
                tax = 0
        
        # Validate
        if total > 0:
            return True
        
        if vendor and vendor != 'Unknown' and len(vendor) > 2:
            return True
        
        if tax > 0:
            return True
        
        # Check if we have at least some data
        if data.get('date') and data['date'] != datetime.now().strftime("%Y-%m-%d"):
            return True
        
        return False
    
    def _get_unprocessed_receipts(self) -> List[Path]:
        """Get all receipt files that haven't been successfully processed"""
        all_files = []
        
        # Get list of successfully processed files from CSV
        processed_successfully = self._get_successfully_processed_files()
        
        # Supported file extensions
        extensions = ['*.jpg', '*.jpeg', '*.png', '*.pdf', '*.txt']
        
        for ext in extensions:
            all_files.extend(self.receipts_dir.glob(ext))
        
        # Also look for files without extensions
        all_files.extend([f for f in self.receipts_dir.iterdir() 
                         if f.is_file() and '.' not in f.name])
        
        # Filter out successfully processed files
        unprocessed = []
        for f in all_files:
            if f.name not in processed_successfully:
                unprocessed.append(f)
            else:
                logger.debug(f"Skipping already processed file: {f.name}")
        
        return unprocessed
    
    def _get_successfully_processed_files(self) -> set:
        """Get list of successfully processed receipt files from CSV"""
        if not self.expenses_csv.exists():
            return set()
        
        processed = set()
        try:
            with open(self.expenses_csv, 'r', encoding='utf-8') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    # Only consider entries with status='success'
                    if row.get('status') == 'success':
                        if 'receipt_file' in row:
                            processed.add(row['receipt_file'])
        except Exception as e:
            logger.error(f"Error reading processed files: {e}")
        
        return processed
    
    def _get_processed_files(self) -> set:
        """Alias for backward compatibility"""
        return self._get_successfully_processed_files()
    
    def _mark_as_processed(self, receipt_path: Path, success: bool = True):
        """Mark a receipt as processed by moving to processed folder"""
        if success:
            # Create processed folder if it doesn't exist
            processed_dir = self.receipts_dir / "processed"
            processed_dir.mkdir(exist_ok=True)
            
            # Move file to processed folder
            dest_path = processed_dir / receipt_path.name
            try:
                receipt_path.rename(dest_path)
                logger.info(f"Moved processed receipt to: {dest_path}")
            except Exception as e:
                logger.error(f"Error moving processed file: {e}")
    

    def _extract_receipt_data(self, receipt_path: Path) -> Dict:
        """Extract data from receipt using LLM - optimized for speed"""
        
        # Read receipt content
        content = self._read_receipt_content(receipt_path)
        
        if not content or len(content.strip()) == 0:
            logger.warning(f"Empty receipt content: {receipt_path.name}")
            return self._get_default_extraction(receipt_path, "Empty file")
        
        if not self.llm_client:
            logger.warning(f"No LLM client available for {receipt_path.name}")
            return self._get_default_extraction(receipt_path, "LLM unavailable")
        
        # Truncate content to reasonable size for faster processing
        if len(content) > 1000:
            content = content[:1000] + "..."
            logger.debug(f"Truncated receipt content to 1000 chars")
        
        # Simplified prompt for faster response
        prompt = f"""Extract from this receipt. Return ONLY JSON.

    Receipt:
    {content}

    Return: {{"vendor": "store name", "total": 0.00, "tax": 0.00, "category": "food/grocery/transport/shopping/other", "date": "YYYY-MM-DD"}}
    Use null if unknown.
    """
        
        try:
            response = self.llm_client.generate(prompt)
            logger.info(f"LLM response for {receipt_path.name} (length: {len(response)})")
            
            # Check if LLM returned an error
            if not response or 'error' in response.lower():
                logger.warning(f"LLM returned error for {receipt_path.name}")
                return self._get_default_extraction(receipt_path, "LLM error response")
            
            # Try to parse JSON from response
            data = self._parse_llm_response(response)
            
            # Check if we got any useful data
            if not data:
                logger.warning(f"No data extracted from {receipt_path.name}")
                return self._get_default_extraction(receipt_path, "No data extracted")
            
            # Try to extract numbers from strings if needed
            total = data.get('total')
            if isinstance(total, str):
                # Remove $ and commas, convert to float
                total = total.replace('$', '').replace(',', '').strip()
                try:
                    total = float(total)
                except:
                    total = 0.0
            
            tax = data.get('tax')
            if isinstance(tax, str):
                tax = tax.replace('$', '').replace(',', '').strip()
                try:
                    tax = float(tax)
                except:
                    tax = 0.0
            
            # Return ONLY the CSV fields - NO extra metadata
            result = {
                "date": data.get('date') or datetime.now().strftime("%Y-%m-%d"),
                "vendor": data.get('vendor') or "Unknown",
                "total": float(total) if total and total > 0 else float(data.get('total', 0)),
                "tax": float(tax) if tax else float(data.get('tax', 0)),
                "category": data.get('category') or "other",
                "receipt_file": receipt_path.name,
                "processed_date": datetime.now().isoformat(),
                "notes": "Auto-processed by AI agent"
            }
            
            # Log extracted values
            logger.info(f"✅ Extracted from {receipt_path.name}: Vendor={result['vendor']}, Total=${result['total']}, Tax=${result['tax']}, Category={result['category']}")
            
            return result
            
        except Exception as e:
            logger.error(f"LLM extraction error for {receipt_path.name}: {e}")
            return self._get_default_extraction(receipt_path, f"LLM error: {str(e)}")





    
    def _parse_llm_response(self, response: str) -> Dict:
        """Parse LLM response to extract JSON"""
        try:
            # Try to find JSON in the response
            import re
            json_match = re.search(r'\{[^{}]*\}', response, re.DOTALL)
            if json_match:
                json_str = json_match.group()
                return json.loads(json_str)
            else:
                logger.warning(f"No JSON found in LLM response: {response[:100]}")
                return {}
        except json.JSONDecodeError as e:
            logger.error(f"JSON parsing error: {e}")
            return {}
    
    def _get_default_extraction(self, receipt_path: Path, reason: str = None) -> Dict:
        """Get default values when extraction fails - returns dict with CSV fields only"""
        return {
            "date": datetime.now().strftime("%Y-%m-%d"),
            "vendor": "Unknown",
            "total": 0.0,
            "tax": 0.0,
            "category": "other",
            "receipt_file": receipt_path.name,
            "processed_date": datetime.now().isoformat(),
            "notes": f"Extraction failed: {reason}" if reason else "Auto-processed with defaults"
        }
    
    def _read_receipt_content(self, receipt_path: Path) -> str:
        """Read receipt file content"""
        try:
            if receipt_path.suffix.lower() in ['.txt']:
                with open(receipt_path, 'r', encoding='utf-8') as f:
                    return f.read()
            elif receipt_path.suffix.lower() in ['.pdf']:
                # Add PDF extraction here if needed
                return "PDF content - OCR would be implemented"
            elif receipt_path.suffix.lower() in ['.jpg', '.jpeg', '.png']:
                # Image files would need OCR
                return "Image receipt - OCR would process this"
            else:
                # Try to read as text anyway
                with open(receipt_path, 'r', encoding='utf-8', errors='ignore') as f:
                    return f.read()
        except Exception as e:
            logger.error(f"Error reading receipt content: {e}")
            return ""
    

    # ai_agent/agents/expenses_agent.py - Fix the _save_to_csv method
    def _save_to_csv(self, data: Dict, status: str = "success"):
        """Save extracted data to CSV - with proper escaping"""
        # Only save if status is success
        if status != "success":
            logger.warning(f"Not saving to CSV for {data.get('receipt_file')} - status: {status}")
            return
        
        # Define the exact fields we want in CSV in correct order
        csv_fields = ['date', 'vendor', 'total', 'tax', 'category', 
                    'receipt_file', 'processed_date', 'status', 'notes']
        
        # Create a clean dictionary with only CSV fields
        clean_data = {}
        for field in csv_fields:
            if field in data:
                # Convert any special characters or commas in notes
                value = data[field]
                if field == 'notes' and isinstance(value, str):
                    # Remove any commas from notes to prevent CSV issues
                    value = value.replace(',', ';')
                clean_data[field] = value
            else:
                # Add default values for missing fields
                if field == 'status':
                    clean_data[field] = status
                elif field == 'notes':
                    clean_data[field] = "Auto-processed by AI agent"
                elif field == 'processed_date':
                    clean_data[field] = datetime.now().isoformat()
                else:
                    clean_data[field] = ""
        
        # Determine if file exists and is valid
        file_exists = self.expenses_csv.exists()
        file_valid = True
        
        if file_exists:
            # Check if the existing CSV has the correct headers
            try:
                with open(self.expenses_csv, 'r', encoding='utf-8') as f:
                    first_line = f.readline().strip()
                    if not first_line.startswith('date,vendor,total'):
                        logger.warning("Existing CSV has incorrect format, recreating")
                        file_valid = False
            except:
                file_valid = False
        
        try:
            # If file is invalid, recreate it
            if not file_valid:
                logger.info("Recreating CSV file with correct headers")
                file_exists = False
            
            # Write to CSV
            with open(self.expenses_csv, 'a', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=csv_fields, quoting=csv.QUOTE_MINIMAL)
                
                if not file_exists:
                    writer.writeheader()
                
                writer.writerow(clean_data)
            
            logger.info(f"✅ Saved to CSV: {data['receipt_file']} (Vendor: {data.get('vendor')}, Total: ${data.get('total', 0):.2f})")
            
        except Exception as e:
            logger.error(f"Error saving to CSV: {e}")
    
    # ai_agent/agents/expenses_agent.py - Replace get_expense_summary with this robust version

    def get_expense_summary(self, period: str = "month") -> Dict:
        """Get expense summary statistics with robust CSV handling"""
        import csv
        
        if not self.expenses_csv.exists():
            return {"status": "no_data", "message": "No expense data available. Process some receipts first with /process_receipts"}
        
        try:
            # Read CSV manually to handle inconsistencies
            expenses = []
            with open(self.expenses_csv, 'r', encoding='utf-8') as f:
                # Read header first
                header_line = f.readline().strip()
                expected_fields = ['date', 'vendor', 'total', 'tax', 'category', 'receipt_file', 'processed_date', 'status', 'notes']
                
                # Use DictReader which handles varying field counts better
                f.seek(0)  # Go back to beginning
                reader = csv.DictReader(f)
                
                # If reader has no fieldnames, use expected fields
                if not reader.fieldnames:
                    reader.fieldnames = expected_fields
                
                for row_num, row in enumerate(reader, 2):
                    try:
                        # Only process rows with valid data
                        if not row.get('date') or not row.get('total'):
                            continue
                        
                        # Skip if no vendor or total is invalid
                        try:
                            total = float(row.get('total', 0))
                            if total <= 0:
                                continue
                        except:
                            continue
                        
                        # Check status
                        status = row.get('status', '').lower()
                        if status and status != 'success':
                            continue
                        
                        # Add to expenses list
                        expenses.append({
                            'date': row.get('date'),
                            'vendor': row.get('vendor', 'Unknown'),
                            'total': total,
                            'tax': float(row.get('tax', 0)) if row.get('tax') else 0,
                            'category': row.get('category', 'other'),
                            'receipt_file': row.get('receipt_file', 'unknown')
                        })
                    except Exception as e:
                        logger.warning(f"Skipping row {row_num}: {e}")
                        continue
            
            if not expenses:
                # Show what's in the CSV for debugging
                with open(self.expenses_csv, 'r', encoding='utf-8') as f:
                    content = f.read()
                    logger.info(f"CSV content:\n{content}")
                return {"status": "no_data", "message": "No valid expense entries found. Please process receipts with /process_receipts"}
            
            # Convert to DataFrame for analysis
            import pandas as pd
            df = pd.DataFrame(expenses)
            df['date'] = pd.to_datetime(df['date'])
            
            # Filter by period (last 30 days)
            cutoff_date = pd.Timestamp.now() - pd.DateOffset(days=30)
            df = df[df['date'] >= cutoff_date]
            
            if df.empty:
                return {"status": "no_data", "message": f"No expenses in the last 30 days. Total expenses in DB: {len(expenses)}"}
            
            # Calculate summary
            summary = {
                "status": "success",
                "total_expenses": float(df['total'].sum()),
                "average_expense": float(df['total'].mean()),
                "transaction_count": len(df),
                "by_category": df.groupby('category')['total'].sum().to_dict(),
                "by_vendor": df.groupby('vendor')['total'].sum().head(10).to_dict(),
                "period": "last 30 days"
            }
            
            logger.info(f"✅ Summary generated: {summary['transaction_count']} transactions, total ${summary['total_expenses']:.2f}")
            return summary
            
        except Exception as e:
            logger.error(f"Error generating expense summary: {e}", exc_info=True)
            return {"status": "error", "message": f"Error reading expenses: {str(e)}"}

# Export the class
__all__ = ['ExpensesAgent']