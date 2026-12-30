MailTiday - Developer Notes
==========================
Product introduction: ../README.md
Current licensing overview: LICENSING.md
Native builds and customer setup: RELEASES.md

The notes below include historical commands and paths. Internal gmail_agent
names are retained for compatibility. Generated expense records are estimates,
not merchant-issued receipts or verified accounting records.

---------------------------------------------------------------------------------------
1 STEP: credential setup as a first-class part of the product
---------------------------------------------------------------------------------------
$ python -m utils.secrets_vault setup

2 STEP: start main.py
$ python mani.py
---------------------------------------------------------------------------------------
the gmail_agent will not call gmail cloud directly, in stead, it use smtp the standard protocol to download your emails.the enduser owns all the data in your laptop.

---------------------------------------------------------------------------------------
TASK: rotate encryption key, and dump ai prompt
---------------------------------------------------------------------------------------
python scripts/rotatekeyring.py  --apply
ENCRYPTION_KEY is saved in keyring vault for each user

$ .venv/bin/python scripts/rotatekeyring.py --dump prompt_template.enc
---------------------------------------------------------------------------------------
TASK: update category then rebuild resource bundle 
---------------------------------------------------------------------------------------
Category-maintenance contract: edit secret/categories.yaml, not Python code.
Category names, descriptions, default actions, requires_action, receipt eligibility,
aliases, normalization keyword rules and classification_guidance belong to YAML.
The loader/compiler are generic infrastructure, not places for category exceptions.
Telegram loads the same policy; loading errors are reported instead of using a
hardcoded category list. Removing/renaming a category also requires updating its
YAML aliases, mappings and overrides; invalid references are rejected.

For normal additions, removals, renames or prompt/rule tuning, do not modify
gmail/category_config.py, gmail/category_normalizer.py, scripts/build_prompts.py,
gmail/classify.py or telegram_agent.py. A genuinely new execution capability
(new action or receipt format) is a separate software feature, not category tuning.
Rebuild all plaintext resources:
$ .venv/bin/python scripts/build_prompts.py --config secret/categories.yaml
Restart the agent after rebuilding. Existing learned user rules still take
precedence; use YAML force_read/force_keep overrides or correct those rules when
an action change must override previously learned behavior.

Verify deployed plaintext resources through the configured llama.cpp library:
$ .venv/bin/python -m testcase.check_two_stage_local --jobs-only --deployed
This rejects stale categories, classification prompt, bank templates and lookup
before inference.
Bank template usage (current plaintext implementation):
- Edit bank_templates and bank_template_lookup in secret/categories.yaml.
  Rebuild the generated resources with:
  $ .venv/bin/python scripts/build_prompts.py --config secret/categories.yaml
- config/100.json through config/700.json are generated receipt-extraction
  templates; config/lookup.json maps sender domains to template IDs. They are
  not part of the first-pass classification prompt. A template is used only
  when the sender domain matches, it is enabled, and the classified category
  is eligible for that template. Otherwise receipt extraction uses the
  generic extraction policy.
- TD (100, td.com) is the only enabled and mapped bank template in the
  current source. Other templates remain disabled; unknown banks, including
  RBC, use generic extraction. No template guarantees unseen-email accuracy.
- Experimental catalog profiles are selected with --catalog-profile and take
  effect after restart. Legacy retains TD routing. All regional profiles
  currently use generic extraction for all banks: no regional bank membership
  has been verified. See CR-20261221-02-regional-catalogs.md.
  Do not silently enable unverified banks.
- Restart the agent to reload cached resources. Signed release resources must
  be rebuilt, signed and installed as a complete bundle; do not edit an
  installed signed resource in place. See RELEASES.md.
Without --deployed, the checker tests authoring sources only. Neither mode accesses
mailboxes or saves learned rules. Restart the agent to clear its cached prompts,
then run /reprocess_24h; the checker does not restart the running agent.

IHG promotional offers and Herr Professor newsletters: MARKETING / READ.
DBS/POSB scam-prevention advice: ACCOUNT_SECURITY / KEEP, not all DBS mail.
$ .venv/bin/python -m testcase.check_two_stage_local --senders-only

Unconfirmed automatic patterns no longer bypass the LLM. Auto-promoted sender-wide
rules are inactive suggestions; only explicit user rules match. The government
domain safeguard and read policy remain. This is rule confirmation, not mandatory
approval of every individual read action.

Configuration-only contract tests (new READ, KEEP and GENERATE categories pass
through resource generation, prompt composition, classification and the Telegram picker):
$ .venv/bin/python -m pytest tests/test_prompt_single_source.py tests/test_category_policy.py tests/test_telegram_category_picker.py -q

Release exclusions: tests/, testcase/, scripts/, secret/, doc/ and docs/ are not
customer distribution folders. The public README and INSTALL.md are included.
The builder rejects prohibited directories (even empty ones), source/secrets/models,
and missing/empty executables, and prints actual file counts after each build.
$ .venv/bin/python scripts/build_release.py --dry-run
$ .venv/bin/python scripts/build_release.py --audit-dir build/nuitka/release_main.dist
Use a fresh output directory for an actual native build. Current local distributions
are incomplete placeholders, not releasable artifacts.
Python 3.9 is not supported by the current stack. Installed pandas and
pydantic-settings require 3.11; Telegram requires 3.10.
Release builds remain Python 3.12 and bundle Python, so customers need no interpreter.

---------------------------------------------------------------------------------------
$ python -m utils.secrets_vault show
Please enter password for encrypted keyring: 
🔐 Vault contents (file EncryptedKeyring):

  GMAIL_EMAIL = ny********************************om
  GMAIL_APP_PASSWORD = ox***********************************dj
  TELEGRAM_BOT_TOKEN = 87******************************************wE
  TELEGRAM_USER_ID = 87******36
  ENCRYPTION_KEY = II****************************************w=
---------------------------------------------------------------------------------------
Generate license with free upgrade 24 months

$ python3 scripts/license_tool.py init
Passphrase to protect the private key (Enter for none): 
✅ Private key : /home/john/.gmail_agent_license/private_key.pem   (back this up; never ship it)
✅ Public key  : /home/john/myrepo/gmail_agent/utils/license_pubkey.py   (ships with the app)

$ python scripts/license_tool.py issue --email nych.mao@gmail.com --months 24
✅ L-1A7A8645 for nych.mao@gmail.com, updates until 2028-10-26
   File  : /home/john/myrepo/gmail_agent/license_L-1A7A8645.lic
   Ledger: /home/john/.gmail_agent_license/issued.csv



summary: prompts are compiled from secret/categories.yaml and the prompt template
by scripts/build_prompts.py. Its plaintext outputs include categories.yaml,
classification_prompt.txt, the numbered bank templates and lookup.json.
step 1: update secret/categories.yaml
## scripts/, not script/
step 2: python scripts/init_config.py 
step 3. python main.py



###history command
### jumphost linux
for i in {1..5}; do history -d $(history 1 | awk '{print $1}'); done && history

### macbook, not working
###for i in {1..2}; do history -d -1; done && history -w && history
$ for num in $(history | grep -E "git push|git pull" | awk '{print $1}' | sort -nr); do history -d  $num; done && history
$ for num in $(history | grep -E "checkout|^[[:space:]]*[0-9]+[[:space:]]+ls" | awk '{print $1}' | sort -nr); do history -d  $num; done &&history
# Install missing Google packages
pip install --upgrade google-api-python-client google-auth-httplib2 google-auth-oauthlib
# Find and delete all local __pycache__ folders

find . -type f \( -name "*.pyc" -o -name "*:Zone.Identifier" \) -delete && find . -type d -name "__pycache__" -delete

#########################################################vault
$ python -m utils.secrets_vault show
Please enter password for encrypted keyring:
🔐 Vault contents (file EncryptedKeyring):

  GMAIL_EMAIL = ny**************om
  GMAIL_APP_PASSWORD = ox***************xu
  TELEGRAM_BOT_TOKEN = 87******************************************wE
  TELEGRAM_USER_ID = 87******36
  ENCRYPTION_KEY = 8f****************************************A=
  PROMPT_ENCRYPTION_KEY = 8f****************************************A=

(Values masked. Re-run with --reveal to see full values - only on your own screen, never paste them elsewhere.)


#########################################################git
git merge --abort
git rebase --abort

git commit --amend --no-edit
git push origin main --force-with-lease

#########################################################update prompts


#########################################################
~/.gmail_agent/
├── cache/
│   ├── patterns.json          # Learned patterns
│   ├── sender_cache.json      # Sender importance
│   └── processed_emails.json  # Processed emails
├── templates/
│   ├── learning_data.json     # Learning data
│   ├── td_com_20260704.enc    # TD Bank template
│   └── rbc_com_20260704.enc   # RBC template
├── backups/
│   ├── patterns.json_20260704_120000.backup
│   └── td_com_20260704.enc_20260704_120000.backup
├── state/
│   └── agent_state.json       # Agent state (crash recovery)
├── credentials/               # Gmail credentials
└── tokens/                    # Gmail tokens

git remote add origin <URL>
git push -u origin main
# 1. Link the remote repo as usual
git remote add origin <URL>

# 2. Pull the remote files, forcing Git to allow unrelated histories
git pull origin main --allow-unrelated-histories

# Install as Windows service
python main.py service install

# Uninstall Windows service
python main.py service uninstall

# Start Windows service
python main.py service start

# Stop Windows service
python main.py service stop

# Check Windows service status
python main.py service status

####################vault
python -c "import keyring; keyring.set_password('gmail_agent', '__init_lock__', 'lock')"
Please set a password for your new keyring: 














#########################################################

tree -I "scripts|input|output|tests|logs|docs|__init*"

## Amending a commit creates a brand new commit ID in your local history, while the remote server still holds your original, unamended commit.
git add  . && git commit --amend --no-edit 
###
git push origin main --force-with-lease
## or for shared with otherwise
git pull origin main --rebase

###bash top 5 lines
head -n 5 "$0" 

### copy my file from wsl to host windows
$ cpwin readme-agent.txt 
############################
/home/john/myrepo/ai_agent/.credentials/hyaubry_secret.json
/home/john/myrepo/ai_agent/.credentials/nych_secret.json
/home/john/myrepo/ai_agent/.credentials/cjm_secret.json


terminal.integrated.stickyScroll.enabled
pip install pytest
pip install apscheduler

###############gmail api key
1. loging Google Cloud console: https://console.cloud.google.com/
2. select APIs& Services
3. select Credentials
4. oauth client
5. download json file
6. add test user in the client, otherwise throw 403 error

### to get cjm_token.json
$ python xgmail_token.py 
### add more gmail account
update gmail_account_manager.py

###
python scripts/rebuild_prompts_enc.py
CLASSIFICATION_PROMPT length: 1614
EXTRACTION_RETRY_PROMPT length: 386
✅ Updated /home/john/myrepo/ai_agent/agents/gmail/prompts.enc (3064 bytes)
rm -f /home/john/myrepo/ai_agent/agents/gmail/structured_patterns.enc
###
# MailTiday Documentation

## Contents

- [PROMPT_EVOLUTION.md](PROMPT_EVOLUTION.md) - Evolution of the classification prompts
- [ARCHITECTURE.md](ARCHITECTURE.md) - System architecture (to be added)
- [TROUBLESHOOTING.md](TROUBLESHOOTING.md) - Common issues and fixes (to be added)

## Key Learnings

### Trade Confirmations vs Bank Transactions

The system now correctly distinguishes between:
- **Trade confirmations** (stocks, investments) → marketing/read, no receipt
- **Bank transactions** (actual purchases) → bank_transaction/generate, receipt created

### Prompt Structure

Effective prompts need:
1. Clear priority order (RULE 1, 2, 3...)
2. Specific keywords for each category
3. Concrete examples
4. Explicit default behavior

### Files Not in Git (Keep Local)

- `prompts-license.env` - Your full prompts (IP)
- `config.env` - Configuration with encryption key
- `*.enc` files - Machine-specific encrypted caches



### print first 3 lines
import sys
# Print script identification
print("\n" + "=" * 60)
with open(__file__) as f:
    print(''.join(f.readlines()[:4]), end='')
print("=" * 60 + "\n")


#########################################################
2026-06-12 21:41:49,676 - agents.encrypted_token_manager - INFO - Token manager initialized: /home/john/.ai_agent/tokens
2026-06-12 21:41:49,678 - __main__ - INFO -   Gmail [nych]: ✓  authenticated
2026-06-12 21:41:49,678 - __main__ - INFO -   Gmail [hyaubry]: ⚠️  needs first-time auth
2026-06-12 21:41:49,678 - __main__ - INFO -   Gmail [cjm]: ⚠️  needs first-time auth
2026-06-12 21:41:49,678 - utils.scheduler - INFO - Scheduler loop started

#########################################################encrypted IP
File	                            Used For	        Purpose
agents/gmail/prompts.enc	        Gmail Agent	        Classifying emails (bank_transaction, marketing, etc.) and extracting transaction details
agents/bank_prompt.enc	            Credit Card Agent	Parsing PDF bank statements (Amex, RBC, Capital One, Rogers)
agents/credit_card_patterns.enc	    Credit Card Agent	Regex patterns for PDF parsing (fallback/backup)
agents/classification_patterns.enc	Gmail Agent	        Trade confirmation detection patterns

=======
#######
Email Receipt (Gmail)
    ↓
agents/gmail/prompts.enc  ← Used here
    ↓
Extract vendor, amount, date
    ↓
Generate receipt file

Credit Card PDF Statement
    ↓
agents/bank_prompt.enc  ← Used here
    ↓
Extract transactions from PDF
    ↓
Save to CSV
#########################################################
python scripts/show_prompts.py --add \
    --name "Security Alerts" \
    --patterns "security alert,suspicious activity,login attempt,password change,2fa code" \
    --description "Security-related notifications" \
    --action mark_read \
    --priority 5

python scripts/show_prompts.py --add \
    --name "Account Notifications" \
    --patterns "account notification,service alert,maintenance notice,payment reminder" \
    --description "Account service notifications" \
    --action mark_read \
    --priority 5

python scripts/show_prompts.py --add \
    --name "System Updates" \
    --patterns "software update,system upgrade,new version,feature update" \
    --description "Software system updates" \
    --action mark_read \
    --priority 5
python scripts/show_prompts.py --edit \
    --id Google_Security_Alerts \
    --patterns "Google Account,sign-in to your Google Account,Windows device,secure your account,new sign-in,Google security,Google alert,Google sign-in,Google login" \
    --description "Google account security notifications - mark as read" \
    --action mark_read \
    --priority 3

###utility
cleanup email tracker to run rule again
vi  ~/.gmail_agent/cache/tracker_email.json 

######################################### 2026-1101
Inbox-only rule (no local tracker; GMAIL_AGENT_SKIP_TRACKED is a deprecated no-op):
- Every run processes all UNSEEN mail in INBOX. Marking an email NEW again makes the agent redo it.
- The agent never keeps its own record of handled emails; ~/.gmail_agent/cache/tracker_email.json is unused and can be deleted.
- Past decisions are only logged in review_queue.json for /review and /recent.
########################################## 2026-1102
python3 scripts/rotatekeyring.py --list-enc
python3 scripts/rotatekeyring.py --dump bank 

########################################## 2026-1103

########################################## 2026-1128
curl -L -O https://huggingface.co/bartowski/Qwen2.5-7B-Instruct-GGUF/resolve/main/Qwen2.5-7B-Instruct-Q4_K_M.gguf

$ python3 release_main.py --device-id

$ python3 scripts/license_tool.py issue-trial \
  --email somebody@gmail.com \
  --device-id DEV-E212A0D7290758CBD8D7

# The license covers eligible 1.x builds perpetually, with 12 months of updates.
$ python3 scripts/license_tool.py issue \
  --email customer@example.com \
  --months 12 \
  --major-versions 1 \
  --out license-customer.lic



i update config.env to set os independant agent data dir and llm path, you update script to  reflect it.
add or update  release build script for windowns, ubuntu, and macbook  to be able to install the zip file and setup user's environment to verify if llm has been download and install correctly

############################2026-1216
GMAIL_AI_DEBUG_TRACE=1 .venv/bin/python3 main.py

### in free project
.venv/bin/python scripts/license_tool.py issue-free  --email nych.mao@gmail.com  --out free.lic

### Regenerate
From the app repository:
.venv/bin/python scripts/build_prompts.py --config secret/categories.yaml

###  Sign a release bundle
.venv/bin/python scripts/build_resource_bundle.py \
  --edition free \
  --version 2026.12.16.1 \
  --key-dir /path/to/existing/signing-key-directory \
  --output dist/resources-2026.12.16.1.bundle

############## references
$ ls -le /etc/mailtiday-pro/keys/private_key.pem
-rw-------+ 1 root  wheel  302 Dec 23 21:14 /etc/mailtiday-pro/keys/private_key.pem
 0: user:maoc allow read
###