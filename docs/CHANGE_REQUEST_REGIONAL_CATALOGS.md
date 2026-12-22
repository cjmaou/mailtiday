# Change Request: Core, Canada and US Category Catalogs

Status: **experimental static profile selection implemented; not release
validated**. Legacy remains the default. Regional bank membership has not
been verified, so all regional profiles currently use generic extraction.

## Goal and recommendation

Split category authoring into a shared core and optional Canada and US
regional catalogs. Reduce the classification prompt sent to the local AI,
without losing important classifications, changing mailbox actions, or
breaking existing learning and review history.

**Recommendation:** keep one shared category taxonomy and action/safety policy
in the core. Put genuinely regional classification guidance and examples in
Canada and US overlays. Compile the selected core-plus-region prompt before
inference; splitting YAML files alone will not make the model input smaller.
Measure the actual token reduction and classification quality before making
the new prompt the default.

## Current behavior

- [`secret/categories.yaml`](../secret/categories.yaml) is the authoring
  source for category descriptions, guidance, actions and overrides, aliases,
  keyword rules, bank templates and sender lookup. It mixes regional examples
  with general classification rules.
- [`scripts/build_prompts.py`](../scripts/build_prompts.py) validates and copies
  the policy to `config/categories.yaml` and compiles descriptions plus
  `classification_guidance` into `config/classification_prompt.txt` using
  the prompt template. [`gmail/prompt_manager.py`](../gmail/prompt_manager.py)
  loads that prompt and adds classification evidence rules at runtime.
  [`gmail/classify.py`](../gmail/classify.py) assembles the actual model input.
- Current files measure **19,597 bytes** for the compiled classification prompt
  and **34,625 bytes** for the authoring YAML. These are file sizes, not token
  counts or complete model-input sizes; actual inputs include additional
  instructions and message content. No savings or accuracy improvement has
  yet been measured.
- The policy is also consumed by code: [`gmail/category_config.py`](../gmail/category_config.py)
  validates categories and overrides; classification, safety, normalization,
  receipts, review and learning depend on those category IDs and actions.
  Bank extraction templates and lookup are separate from the classification
  prompt even though they are authored in the same YAML. For example,
  [`config/100.json`](../config/100.json) is the TD Bank extraction template;
  [`config/lookup.json`](../config/lookup.json) maps `td.com` to it.
  These templates are selected for eligible receipt extraction, not included
  in every classification prompt.
- Packaged deployments authenticate a fixed resource inventory in
  [`utils/resource_bundle.py`](../utils/resource_bundle.py). Any new shipped
  resources require a deliberate signed-bundle and release migration.

## Proposed design

### Authoring

The proposed final authoring layout is three clearly named source files, for example
`secret/categories/core.yaml`, `secret/categories/canada.yaml` and
`secret/categories/us.yaml`. Exact paths can be finalized during implementation.
The current implementation retains the full legacy YAML and uses separate
core/Canada/US selectors to derive profiles without changing the legacy prompt.
Physically separating the core source remains follow-up work.

- **Core:** the complete stable set of category IDs, descriptions needed to
  distinguish them, aliases, actions, safety overrides, general keyword
  rules and universal guidance. Keep a general government category and
  security, health, identity, tax and financial protections available in every
  profile. Keep general receipt extraction rules and their safety policy
  available in every profile.
- **Canada / US:** region-specific classification examples and supplemental
  guidance where they provide measurable value. Move a specific example out of core
  only after confirming that the general decision rule remains in core. Do not
  assume a sender or a domain alone proves an email's category or safety.
  Organize bank-template membership by these same user-selected regions.
- Treat the current full policy as the baseline. Inventory and account for
  every category, policy, keyword, alias, guidance example and bank entry
  before moving it. Reject duplicate/conflicting definitions and dangling
  references; document deterministic ordering. Regional files cannot silently
  override actions, safety rules, aliases or another region's guidance.

This first phase **does not remove categories based on country**. The mailbox
may contain cross-border and international mail even when the owner selects
one region. A future proposal may evaluate regional category subsets, but
only with explicit fallback, migration and safety evidence.

### Selection and compilation

The user accepted static, user-selected regional guidance on 2026-12-21.
Do not dynamically select a region for each message or infer it from email
content. Dynamic selection may be evaluated separately after measuring
accuracy and token savings.

- Offer explicit profile-level selection: **core only**, **core + Canada**,
  **core + US**, or **core + Canada + US**. Recommend a new-user core-only
  default with clear optional region selection; do not infer location from
  email address, provider, IP, language or a message. The two-region option
  supports cross-border users and provides a comparison to the current
  combined policy. Per-account selection is out of scope initially.
- Existing installations keep their current full prompt and behavior on
  upgrade until the user explicitly selects a new profile. Preserve their
  settings, rules, learned data and review history. Profile changes apply to
  future scans only; do not automatically reprocess or modify old messages.
- Generate and validate the actual prompt for each supported selection in a
  deterministic build. Load only the selected prompt at runtime; do not
  concatenate all regional examples into every request. Ensure the policy used
  for category validation, code-driven decisions and the model prompt belongs
  to the same selected revision. A switch must refresh relevant cached
  components atomically, or take effect on restart with a clear message.
- Ship precompiled, signed profile-specific resources or an equivalently
  authenticated deterministic composition. Specify the resource inventory,
  versioning, installation, rollback and old-release compatibility before
  implementation; never edit a signed resource in place or weaken resource
  verification. A missing, invalid or mismatched selected resource must report
  an error and stop processing rather than silently use a minimal prompt or a
  different region.
- Preserve existing receipt extraction safety and template-enabled states.
  Apply the region-related bank-template selection described below.

### Regional banking templates

- Bank templates are static, reviewed resources associated with one or more
  regions, not generated or selected by an AI. Use the same explicit region
  selection as the category profile. A bank operating in both countries may
  belong to both; verify applicability using representative messages rather
  than assuming a bank's country from its name or domain.
- Within the selected static set, retain the existing sender-domain lookup
  and category-eligibility checks to select an enabled bank template for a
  particular receipt. This is template routing, **not** dynamic inference of
  the user's region. Never silently enable currently disabled or unverified
  templates. Preserve template IDs and mappings where applicable.
- Core-only, unknown banks, or banks outside the selected regions use the
  existing generic receipt extractor. This may change extraction quality for
  cross-border messages, so compare against the existing full configuration
  and make that tradeoff clear during profile selection. Existing users retain
  their current template behavior until they explicitly select a new profile.
  A missing or corrupt resource for a selected template is an error, not an
  ordinary out-of-region fallback.
- Splitting bank resources alone will not shorten the classification prompt:
  they are used in a separate extraction step. Measure receipt-extraction
  prompt size and quality separately, including known, unknown and
  cross-border banks. Keep the universal extraction guardrails in all cases.

### Compatibility and safety

Keep all existing category IDs, aliases, default actions, `force_read`,
`force_keep`, `never_read` and `generate_categories` semantics unless a
separate change is approved. Retain the current precedence of safety rules
over model output and learned actions. In particular, don't turn protected
government, health, identity, tax, fraud or security notices into automatic
READ merely because a regional example is absent.

Continue to process foreign and ambiguous mail safely: a regional selection
changes prompt guidance, not the user's country of residence or the set of
messages the system may encounter. Preserve current unknown-category handling
and conservative review/KEEP behavior; verify cross-region and unseen sender
cases rather than assuming that a shorter prompt is equally accurate.

## Measurement and acceptance

1. Establish a reproducible baseline using the **actual assembled
   classification model input** for a fixed representative, synthetic or
   consented anonymized corpus. Record the model and its tokenizer, prompt
   revision, input/output token counts, latency and hardware. Compare each
   profile on identical messages; distinguish fixed prompt tokens from message
   tokens. Don't send private email to a third party for measurement.
2. Before implementation, agree on a measurable minimum token reduction for
   core + Canada and core + US versus the current full prompt, and on
   acceptable classification/action quality and latency. Report counts and
   percentages rather than estimating savings from file size. If either
   regional profile fails the agreed reduction or quality gate, retain the
   legacy prompt as the default and revise the design.
3. Use a labeled, held-out set covering Canada, US and third-country messages,
   neutral cases, multilingual examples if supported, and cross-border mail.
   Include marketing versus actual notices, government/health/identity/tax,
   security/fraud, unpaid bills versus completed purchases, travel,
   statements, attachments and ambiguous messages. Compare category,
   resulting READ/KEEP/GENERATE action, false READs of protected mail, review
   decisions and extraction outcomes against both labels and the baseline.
   Report regressions and sample counts; no passing result may conceal a
   protected-message safety regression.
4. Add focused automated tests for deterministic composition and selection,
   missing/invalid/duplicate/conflicting content, all profile combinations,
   unknown categories, cache refresh, and profile switching. Verify that core
   protections and actions are identical across regions, and that only the
   selected regional guidance enters the assembled prompt.
5. Test existing user rules and review history; bank membership in one or both
   regions; enabled, disabled, unknown and out-of-region bank routing; generic
   extraction; and correct receipt fields against representative fixtures.
   Test old profile upgrade and rollback, signed resource generation, tampering,
   source and packaged startup, supported model backends and normal Gmail
   processing. Record test commands and results. Model evaluation must use a
   supported real model in addition to mocks.

## Review decisions

Static user selection, a core-only new-user default, legacy behavior for
existing users and combined Canada+US selection were accepted. The default
must still pass the quality gate before release. Remaining decisions:

1. What minimum token reduction and acceptable accuracy/latency thresholds
   should each regional profile meet?
2. Is profile-wide selection sufficient for the first release?

The owner subsequently authorized implementation. This does not authorize
changing category actions, accessing real mail, or using signing keys without
separate approval.
