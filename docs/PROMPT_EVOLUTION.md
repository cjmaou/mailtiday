# Prompt Evolution Documentation

## Library loan notices and time-sensitive policy correspondence

Successful automatic library renewals with new due dates use the YAML-defined
LIBRARY_ACCOUNT / KEEP category. Failed renewals, overdue items and recalls requiring
prompt action use URGENT_ACTION_REQUIRED / KEEP. Borrowing notices are not promotions.
Time-sensitive requests to contact an insurer about an existing policy also use
URGENT_ACTION_REQUIRED, even without payment details or a cancellation threat.
No sender-specific Python rule was added. Rebuild prompt_template, categories and
fallback, restart, and open a fresh Telegram picker to see LIBRARY_ACCOUNT.
Verified sanitized versions of both supplied emails through the real classifier
with local Qwen 2.5 1.5B at the configured 16384-token context, without user rules.
Both produced the expected category, KEEP action and empty transaction fields.
Failed-renewal, Co-op promotion and insurance cancellation controls also passed.

## Job-board matches versus direct employment correspondence

JOB_SEARCH / READ covers automated platform alerts and personalized recommended
matches, including suggestions that say "strong match" or include salary, benefits
and apply links. JOB / KEEP remains for direct offers, interviews and correspondence
from people/recruiters/employers. Classification is based on the email's stated
nature, not a hardcoded sender/domain.

## Local completion boundaries

The local llama.cpp client no longer stops on Markdown fences: some model
responses begin with a fenced JSON block, which previously caused a whitespace-only
completion and unnecessary sampling retries. The classifier already unwraps
fenced JSON. Explicit caller-provided stop sequences remain supported.
ChatML assistant-role newlines are preserved, including during JSON-prefill retry.
An empty response with `finish_reason=stop` alone does not establish context overflow;
check the configured context and leave room for output when sizing longer prompts.
The client's context default is 8192 tokens when the environment setting is absent
or invalid. Explicit valid settings are preserved; the project configuration and
configuration template currently specify 16384 tokens.

## Insurance cancellation and renewal notices

An existing-policy past-due notice threatening cancellation/coverage lapse was
misclassified as a retail promotion. The YAML descriptions and prompt now give
required account/policy actions precedence over advertising:

- Cancellation/lapse warnings requesting immediate contact, or renewals requiring
  action to maintain coverage: URGENT_ACTION_REQUIRED / KEEP.
- Ordinary unpaid premiums and renewal bills: FINANCE_BILL_DUE / KEEP.
- Optional new-policy sales or quote-discount offers without an existing-policy
  obligation: MARKETING / READ.

Automated/Do Not Reply wording is not evidence of advertising. No insurer address
or category-action exception was added to Python. Rebuild categories, prompt_template
and fallback with the existing deployment key, then restart the agent.
The compiled category catalog omits repeated action labels and separators to
reduce context pressure; runtime actions still come exclusively from YAML.
Verified through the real classifier with local Qwen 2.5 1.5B, a 4096-token
context and no learned rules: the supplied cancellation notice, ordinary premium
bill, actionable renewal, new-policy sales offer and Co-op promotion all produced
the expected category/action and cleared transaction fields. The longest test
input used 4022 prompt tokens, so longer bodies can still exceed this context.
This is a five-message regression check, not a guarantee for all policy notices.

## Marketing action policy

MARKETING always uses READ, irrespective of topic, sender or confidence.
`secret/categories.yaml` lists it under `force_read`. Runtime enforcement overrides
older MARKETING/KEEP rules and category configurations, and the read choke point
permits classified MARKETING. Non-marketing protections remain unchanged.
This behavior is now entirely configured: removing MARKETING from `force_read`
restores the normal guards. Python has no MARKETING-specific action exception.
This supersedes the earlier prescription-promotion KEEP behavior described below.
An important message misclassified as MARKETING will also be marked read.

## November 2026: prescription promotions and copied transaction examples

The Calgary Co-op promotion "Earn 3% on your prescriptions" was returned as
FINANCE_TRANSACTION with an invented amount, merchant, transaction date and card suffix.
The explanation and amount matched a worked transaction example in the prompt. That
example also supplied an amount not present in its sample input and labeled a bank
account message as a merchant receipt. It has been removed.

Current changes:

- Classify commercial intent before extracting fields. Prescription discounts,
  loyalty rewards and membership patronage are MARKETING, not personal healthcare
  notices or completed payments.
- Require explicit merchant/payment-platform purchase evidence, an actual total and
  an identifiable merchant before choosing FINANCE_TRANSACTION.
- For all other categories, return numeric `amount=0.0`, `vendor=""`, `date=""` and
  `card_last4="0000"`. Reasons must describe the current email, not prompt examples.
- Preserve personal medical notices, bank activity alerts, statements, investment
  trades and shipping updates as their respective categories.
- PromptManager appends the evidence policy to every fallback prompt, including
  older encrypted copies. This is an intentional runtime guard so a code update
  protects machines whose encrypted prompt has not yet been rebuilt.
- The compiled prompt retains category descriptions/exclusions but omits their
  worked examples, which remain available in the category YAML. Older compiled
  example sections are also removed at runtime. The shorter prompt reduces
  example-copying and context-window pressure on small local models.

Sources are `secret/prompt_template.txt` and `secret/categories.yaml`. With the
machine's existing vault unlocked, rebuild only the affected encrypted files:

```sh
python scripts/encrypt_category.py --config secret/categories.yaml \
  --only prompt_template --only categories --only fallback
```

Restart the agent on each machine after updating. Do not generate a new encryption
key or copy another machine's encrypted files unless their keys are known to match.
The runtime guard needs only the code update and restart; rebuilding also removes
the misleading example from the encrypted prompt itself.

An existing user-rule hit bypasses the LLM. To assess the prompt, test the composed
fallback prompt directly rather than treating a MARKETING user-rule hit as proof.
The tests in `tests/test_prompt_single_source.py` compile/decrypt the real sources
with a temporary key and check both rebuilt and older/default fallback paths.

Validation: local Qwen 2.5 1.5B, using the real classifier with an empty rule store
and a 4096-token context, returned MARKETING for the reported Co-op email with
amount=0.0 and empty merchant/date fields. The composed prompt used 3411 tokens
(the original source used 5783 with the same email). The prescription safety
policy still kept the email unread. Prompt changes do not guarantee every model
response: broader checks still found a personal refill notice misclassified and
bank-alert extraction fields returned despite the instructions. Existing code
and safety checks remain necessary; those responses must not be treated as
proof of a completed purchase.

## Historical notes (superseded category names and tooling below)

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
