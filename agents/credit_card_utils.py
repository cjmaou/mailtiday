# ai_agent/agents/credit_card_utils.py
import re
from datetime import datetime

def extract_merchant(description: str) -> str:
    """Extract merchant name from description"""
    merchant = re.sub(r'^(PURCHASE|PAYMENT|BILL\s+PAYMENT|TRANSFER)\s+', '', description, flags=re.IGNORECASE)
    merchant = re.sub(r'\d{8,}', '', merchant)
    merchant = merchant.strip().upper()
    return merchant[:40] if merchant else "Unknown"

def categorize_transaction(merchant: str, description: str) -> str:
    """Categorize transaction using keywords"""
    text = (merchant + ' ' + description).lower()
    categories = {
        'grocery': ['grocery', 'sobeys', 'loblaws', 'metro', 'walmart', 'costco', 'no frills', 'superstore'],
        'dining': ['restaurant', 'starbucks', 'mcdonald', 'pizza', 'tim hortons', 'uber eats', 'skip'],
        'shopping': ['amazon', 'walmart', 'best buy', 'canadian tire', 'ikea', 'target', 'costco'],
        'transport': ['uber', 'taxi', 'gas', 'petro', 'shell', 'esso', 'transit', 'lyft'],
        'entertainment': ['netflix', 'spotify', 'disney', 'apple', 'cinema', 'cineplex'],
        'utilities': ['hydro', 'enbridge', 'bell', 'rogers', 'telus', 'fido', 'koodo'],
        'health': ['pharmacy', 'drug', 'doctor', 'dental', 'shoppers', 'rexall'],
        'travel': ['airline', 'hotel', 'airbnb', 'expedia', 'booking', 'flight'],
        'subscription': ['subscription', 'membership', 'premium', 'annual'],
    }
    for cat, keywords in categories.items():
        if any(k in text for k in keywords):
            return cat
    return 'other'

def normalise_date(date_str: str) -> str:
    """Convert various date formats to YYYY-MM-DD"""
    formats = [
        ('%Y-%m-%d', True), ('%m/%d/%Y', True), ('%m/%d/%y', True),
        ('%d/%m/%Y', True), ('%d/%m/%y', True), ('%b %d, %Y', True),
        ('%b %d', False), ('%B %d, %Y', True), ('%B %d', False),
    ]
    for fmt, has_year in formats:
        try:
            dt = datetime.strptime(date_str.strip(), fmt)
            if not has_year:
                dt = dt.replace(year=datetime.now().year)
            return dt.strftime('%Y-%m-%d')
        except ValueError:
            continue
    return datetime.now().strftime("%Y-%m-%d")

def convert_month_date(date_str: str, is_capital_one: bool = False) -> str:
    """Convert date format like 'APR 14' or 'Apr 18' to YYYY-MM-DD"""
    month_map = {
        'JAN': 1, 'FEB': 2, 'MAR': 3, 'APR': 4, 'MAY': 5, 'JUN': 6,
        'JUL': 7, 'AUG': 8, 'SEP': 9, 'OCT': 10, 'NOV': 11, 'DEC': 12
    }
    
    date_str = date_str.strip().upper()
    parts = date_str.split()
    
    if len(parts) >= 2:
        month_str = parts[0][:3]
        try:
            day = int(parts[1])
            month = month_map.get(month_str, 1)
            year = datetime.now().year
            # Adjust year if needed
            if month == 1 and datetime.now().month == 12:
                year = datetime.now().year + 1
            return f"{year}-{month:02d}-{day:02d}"
        except (ValueError, IndexError):
            pass
    
    return datetime.now().strftime("%Y-%m-%d")