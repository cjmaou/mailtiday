# Prompt Evolution Documentation

## Problem: Trade Confirmations Being Processed as Receipts

### Old Prompt (Generic & Permissive)
- Simply listed categories and keywords
- No clear priority order
- Didn't emphasize that trade confirmations are NOT receipts
- LLM could easily misinterpret stock trades as bank transactions
- Result: Many false receipts (National Bank, Microsoft, Meta, etc.)

### New Prompt (Rule-Based with Priority)

#### Key Improvements

1. **Rule-Based Priority Order**

RULE 1: TRADE CONFIRMATIONS → marketing/read, amount=0
RULE 2: ORDER CONFIRMATIONS → marketing/read, amount=0
RULE 3: BANK TRANSACTIONS → bank_transaction/generate
RULE 4: DEFAULT → marketing/read
text


2. **Specific Trade Confirmation Keywords**
- "National Bank Direct Brokerage"
- "trade confirmation", "executed"
- "bought", "sold", "share", "stock"
- "direct brokerage", "position", "quantity"
- "Status change of a transaction", "Buy", "Sell"

3. **Explicit Examples**

    "National Bank Direct Brokerage trade confirmation" → marketing/read, amount=0

    "Your RBC card was charged $7.71 at BLAIRS" → bank_transaction/generate

    "Amazon order confirmation" → marketing/read, amount=0

text


4. **Clear Amount Handling**
- Trade confirmations: amount = 0
- Bank transactions: amount = actual dollar value

## Results

| Email Type | Old Result | New Result |
|------------|-----------|------------|
| National Bank Direct Brokerage | bank_transaction/generate | marketing/read |
| Microsoft stock trade | bank_transaction/generate | marketing/read |
| Meta stock trade | bank_transaction/generate | marketing/read |
| Amazon order | bank_transaction/generate | marketing/read |
| RBC purchase | bank_transaction/generate | bank_transaction/generate |

## Files Affected

- `agents/gmail/prompts-license.env` - Source prompts (NOT in git)
- `agents/gmail/prompts.enc` - Encrypted prompts (generated)
- `scripts/rebuild_prompts_enc.py` - Rebuild script

## How to Update Prompts

1. Edit `agents/gmail/prompts-license.env`
2. Run `python scripts/rebuild_prompts_enc.py`
3. Clear cache: `rm -f agents/gmail/structured_patterns.enc`
4. Restart agent

## Current Status

- ✅ Trade confirmations correctly classified as marketing/read
- ✅ Only real bank transactions generate receipts
- ⚠️ Pattern learning not yet saving to cache (needs fix)
