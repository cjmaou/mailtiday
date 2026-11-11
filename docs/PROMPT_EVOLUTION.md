# Prompt Evolution Documentation

## Configuration-only category maintenance

Normal category updates change `secret/categories.yaml` and its rebuilt encrypted
outputs, not Python. This includes category names/descriptions, existing actions,
receipt eligibility/types already supported by the generator, aliases, ordered
`category_keyword_rules`, and optional `classification_guidance`.
All normalization catalogs and aliases are YAML-backed; removing a name from YAML
does not leave it active in a Python fallback. Telegram reports configuration
failures instead of inventing a stale picker catalog.

The additions to CategoryConfig and the encryption script introduced generic YAML
field support once. No further code changes are needed to edit those fields.
New execution actions or receipt formats remain separate implementation features.
Category overrides, aliases and legacy mappings must reference existing categories.

Regression tests add arbitrary READ, KEEP and GENERATE categories solely through
temporary YAML, rebuild with an ephemeral key, load categories.enc, and verify
normalization, composed prompts, classifier action/call counts and Telegram buttons.
They also verify removed categories stay removed and malformed policy is rejected:

```bash
.venv/bin/python -m pytest tests/test_prompt_single_source.py tests/test_category_policy.py tests/test_telegram_category_picker.py -q
```

## Two-stage classification and receipt extraction

The first LLM call always uses the general category prompt and returns only
`category`, `confidence`, and `reason`. Bank extraction templates are never used
to decide a category. If the normalized category is in YAML
`overrides.generate_categories`, a second call extracts only `amount`, `vendor`,
`date`, and `card_last4`, using applicable bank guidance or generic receipt
guidance. The second call cannot change the category, confidence, or action.
Non-receipt categories make no extraction call and retain empty receipt fields.
Explicit user rules still take precedence. Automatic extraction patterns no longer
bypass the LLM; automatically promoted sender-wide rules remain inactive suggestions.
The deterministic government-domain safeguard and downstream read policy remain.
Extraction failures are logged and keep the message unread for review; they do
not produce a receipt. Receipt schema and monthly cost calculations are unchanged.

Rebuild `prompt_template`, `categories`, and `fallback` with the existing key,
then restart the agent. Regression tests:

```bash
.venv/bin/python -m pytest tests/test_two_stage_classification.py tests/test_prompt_single_source.py tests/test_bank_templates.py tests/test_classify_user_rules.py -q
```

To regenerate the two readable RBC prompt examples from source, without changing
production encrypted files:

```bash
.venv/bin/python testcase/generate_prompt_examples.py
```

For an opt-in live check using the agent's `LocalLLamaClient` directly through
`llama-cpp-python` (no HTTP server, mailbox access or learning-cache writes):

```bash
.venv/bin/python -m testcase.check_two_stage_local
```

The check loads the configured GGUF model and `LLAMA_*` settings from `config.env`.
It compiles authoring sources into temporary encrypted files, not production
configuration, and fails explicitly if the library model cannot be loaded.

The RBC regression was reproduced with the real library client: the model described
a completed payment but chose FINANCE_BILL. The prompt now uses one set of YAML
definitions instead of repeating competing rules throughout the template.
Classification now selects the category before generating its explanation.
FINANCE_EXPENSE covers completed payments
regardless of merchant industry; FINANCE_BILL requires an outstanding payment.
Cancellation/coverage-loss notices take priority over ordinary bills.

Verified with the configured Qwen 2.5 1.5B Q4_K_M GGUF at 16384 context:
RBC produces FINANCE_EXPENSE / GENERATE, amount 1200.0, merchant
ALLSTATE INS OF CANADA, date 2026-11-09 and card suffix 0332 rather than account
suffix 0698. Library renewal, ordinary unpaid premium, Co-op prescription
promotion and insurance cancellation controls also return the expected categories
and actions, with no extraction calls. This checks these fixtures, not all mail.

## Finance category taxonomy

The finance categories now separate variable expenses, contractual bills, account
alerts, income, and investments. FINANCE_EXPENSE includes explicit card-purchase
alerts from issuers when the email identifies a completed purchase, amount and
merchant; generic alerts remain FINANCE_ALERT. Only FINANCE_EXPENSE is in the YAML
receipt-generation list. Existing receipt generation and monthly summaries are
unchanged; FINANCE_BILL is retained for review and does not generate a receipt.
FINANCE_STATEMENT and FINANCE_TAX remain dedicated categories. Legacy category names
are mapped via YAML so existing learned rules continue to classify into the new
taxonomy. Telegram's review picker reads the category config dynamically.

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

The supplied Indeed match was reproduced as JOB with the configured llama.cpp
library client: it called the suggested vacancy a "job offer". YAML now makes
the evidence explicit: a platform advertising another company's vacancy with
apply/view links is job discovery; actual employer/recruiter contact, application
responses and interview invitations are hiring correspondence. A real interview
relayed by Indeed remains JOB. WORK_NOTIFICATION requires an existing workplace.

Optional top-level `classification_guidance` text in the YAML is compiled once
after the category catalog. It provides classification-only contrast examples,
without receipt values or Python sender overrides. Output selects `category`
before explaining it in `reason`, avoiding the observed tendency to explain a
generic opportunity as an offer before selecting its category. Requests for a
reply or interview availability alone do not establish urgency.

Test cases are in [job_classification_cases.json](../testcase/job_classification_cases.json).
Run the five job-only live checks, including the quoted Indeed sender and supplied
longer body, with:

```bash
.venv/bin/python -m testcase.check_two_stage_local --jobs-only
```

The source checker now uses the raw compiled fallback, so runtime evidence guidance
is appended exactly once, as in production. Previously it reconstructed an already
composed prompt and appended that guidance twice; those earlier live results were
not runtime-equivalent. All five job fixtures pass with the corrected checker.
The full command also checks RBC receipt fields, previous non-job controls and the
five promotion/security sender controls. All fifteen fixtures passed with the
corrected checker through the configured Qwen 2.5 1.5B Q4_K_M library client at
16384 context, including exact RBC receipt fields.

### Verify the deployed policy, not just authoring sources

The default checker tests authoring sources, not the running agent's encrypted
configuration. On November 10, the encrypted files on this machine had modification
times of 15:32, before the job-policy source updates at 16:32-16:53. This suggests
stale deployment, but timestamps do not prove decrypted contents or what an already
running process has cached. Vault access was unavailable in the non-interactive
verification session, so deployed contents could not be verified there.

From a local terminal with access to the existing vault, rebuild and verify:

```bash
.venv/bin/python scripts/encrypt_category.py --config secret/categories.yaml --only prompt_template --only categories --only fallback --only bank_templates --only lookup
.venv/bin/python -m testcase.check_two_stage_local --jobs-only --deployed
```

The deployed check decrypts all eleven production resources with the existing key,
compares category YAML and bank-template/lookup JSON semantically and
template/fallback text exactly with current sources, and fails before inference
if any are stale. It then tests the encrypted
configuration through the library client and reports a fallback SHA256 fingerprint.
It does not replace production files, access mailboxes or write learned rules.
Unlock the vault locally; do not share its password or encryption key.

Restart the agent after rebuilding, then run `/check_email` again: its in-memory
prompt/category caches do not reload automatically. A successful deployed check
tests a fresh process, not the already-running agent. Learned user rules still
take precedence over the LLM; an older JOB rule must be corrected separately if
logs show a user-rule hit. A log saying "Using fallback prompt" identifies the LLM
path instead; a subsequent "Learned" entry records the result, not its cause.

## Sender-reviewed extraction profiles and confirmation boundaries

Keep `100.enc` through `700.enc` as backward-compatible extraction resources, not
category prompts. Only the second LLM call can select one, after YAML has identified
a receipt-eligible category. Classification always uses the general fallback.
The encrypted files' Fernet structure passes tests; production plaintext still
requires local vault access to verify. Rebuilding is required to activate changes.

The template format is now authored in YAML `bank_templates` with `schema_version`,
`name`, `enabled`, `targets` and `guardrail`. Exact sender-domain routing comes from
`bank_template_lookup`; disabled/unknown profile references are rejected.
Profiles cannot request category/action output. Generic receipt policy remains
authoritative, and numeric example receipts were removed from bank prompts to
avoid copying invented amounts/dates/card digits. Impossible single-email checks
for duplicate charges, fraud or unusual historical patterns were removed.

Local processed-domain history contains TD (`td.com`, 74 recorded observations),
including ACH debit and statement subjects; it does not contain the other six
configured bank domains. Only TD remains enabled/mapped; the other six files are
retained but disabled until representative samples are reviewed. These counts are
learner observations, not audited unique messages or correct labels. An ACH subject
does not itself prove a consumer purchase. RBC's observed `alerts.rbc.com` purchase
messages continue through generic extraction, which passes the supplied receipt
fixture. Investment and statement senders remain content-classified, not purchases.
No sender/domain pattern alone guarantees accuracy.

IHG (`mc.ihg.com`) discounts/bonus-points offers and
`manuel@herrprofessor.com` German lesson/course newsletters are MARKETING / READ.
The supplied DBS/POSB shopping-scam advisory is ACCOUNT_SECURITY / KEEP. Actual
IHG reservations remain TRAVEL_BOOKING / KEEP; DBS statement notices remain
FINANCE_STATEMENT / READ. Subjects are observed/user-provided; representative
bodies and negative controls are explicitly labeled in
[sender_classification_cases.json](../testcase/sender_classification_cases.json).
No blanket sender rule was added. Run the focused live check:

```bash
.venv/bin/python -m testcase.check_two_stage_local --senders-only
```

For ordinary unconfirmed mail, repeatedly using the LLM is safer than trusting
unreviewed model-derived cache patterns. It costs more latency/CPU and does not
guarantee correct guesses. An explicit user rule can bypass inference within its
confirmed scope; automatically inferred sender-wide suggestions cannot match or
set category defaults. Existing suggestions remain visible but inactive, so no
user data is deleted. A broad sender rule must be explicitly taught; mixed-purpose
senders should use subject/content-scoped rules. Learning records remain observations,
not authority. This change does not require confirming every individual mailbox
read action; the existing YAML/read policy still decides actions.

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
