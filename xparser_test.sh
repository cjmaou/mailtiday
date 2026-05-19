

python -c "
from pathlib import Path
import csv

# Check the CSV file
csv_file = Path('output/expenses/credit_details_2026_05.csv')
if csv_file.exists():
    banks = {}
    with open(csv_file, 'r') as f:
        reader = csv.DictReader(f)
        for row in reader:
            bank = row.get('bank', 'Unknown')
            amount = float(row.get('amount', 0))
            banks[bank] = banks.get(bank, 0) + amount
    print('Banks in CSV:', banks)
"