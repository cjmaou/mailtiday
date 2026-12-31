# macOS arm64 release Python module inventory

## Scope and evidence

This is a read-only analysis of the existing December 29, 2026 macOS arm64 release snapshot, not a new build or a description of current releases. The source is the existing [Nuitka compilation report](../build/nuitka-release/nuitka-work/compilation-report.xml), SHA-256 `0597d8ba5f1624962e8f0f6a30289411b9cda84ec24243de819436b5fae5c4d6`. The report is the machine-readable exhaustive list of its 5,186 module entries, including standard-library and third-party names not individually enumerated here. It contains multiple kinds, not just compiled Python modules.

The companion [release binary file inventory](RELEASE_BINARY_FILE_INVENTORY.md) describes the ZIP and intermediate onefile staging files; a module is not necessarily a separate file. Nuitka's onefile executable packages a payload, while the report describes what Nuitka recorded during compilation. No independent extraction or verification of the archived executable's payload was performed for this inventory. The report and intermediate staging are evidence about the build, not proof of byte-for-byte identity with that payload.

The project entries below are selected where the report's `source_path` refers to the temporary `mailtiday-build-…/source` tree or the module's top-level name is an application prefix: `gmail`, `learning`, `llm`, `providers`, `service`, `utils`, `main`, `master_orchestrator`, `telegram_agent`, `release_main`, or `__main__`. This yields exactly **101 entries**, including the generated parent and preload entries. Inclusion in the report does not mean a module executes or is used by every workflow; explicitly included packages can contain potentially unused code. `scripts/user_rules.py` is not a packaged module in this report. Source files added or updated since this old snapshot need not exist in it or match its contents.

## Report-wide kinds

These are counts of report entries, not counts of standalone files or a claim that every entry is compiled Python source:

| Report kind | Entries | Meaning |
| --- | ---: | --- |
| `CompiledPythonModule` | 3,963 | Python modules compiled by Nuitka |
| `CompiledPythonPackage` | 435 | Compiled regular Python packages |
| `CompiledPythonNamespacePackage` | 11 | Compiled namespace package entries |
| `PythonMainModule` | 1 | Main entrypoint module |
| `UncompiledPythonModule` | 430 | Uncompiled Python module entries |
| `UncompiledPythonPackage` | 37 | Uncompiled Python package entries |
| `PythonExtensionModule` | 309 | Native Python extension module entries, not compiled Python source |
| **Total** | **5,186** | |

## Project module source mapping

The first two columns reproduce the report's exact `name` and `kind`. The staged path is the report's `source_path` relative to the temporary staging `source` directory; temporary absolute paths are omitted. The final column identifies the corresponding repository-relative source path by name, or explains generated entries. Regular package entries map to `__init__.py`; `llm` is a namespace directory, not an initializer.

Renamed paths are interpreted using the **current checkout's** [obfuscation map](../release/obfuscation_map.yaml), which is not guaranteed to be the map used for this snapshot. Unrenamed correspondence is likewise by reported path, not a comparison of source bytes; neither the map nor current files proves their contents match the build. Current [source preparation](../scripts/build_prepare.py) describes the staging and renaming mechanism.

`__main__` is the report's `PythonMainModule`, attributed to staged `release_main.py`. `__parents_main__` is a generated parent helper attributed by the report to that same source; `__parents_main__-preLoad` is a generated preload with a synthetic staged path, not a repository file. For `gmail._embedded_oauth`, the current [release builder](../scripts/build_release.py) writes a staged override; its presence in this report identifies the module, not whether configuration was enabled or what values it contained. No OAuth values are reproduced here.

| Report module name | Report kind | Staged source path | Repository source correspondence |
| --- | --- | --- | --- |
| `__main__` | `PythonMainModule` | `release_main.py` | `release_main.py` (entrypoint) |
| `__parents_main__` | `CompiledPythonModule` | `release_main.py` | Generated parent helper; attributed to `release_main.py` |
| `__parents_main__-preLoad` | `CompiledPythonModule` | `__parents_main__-preLoad.py` | Generated preload; no repository source |
| `gmail` | `CompiledPythonPackage` | `gmail/__init__.py` | `gmail/__init__.py` |
| `gmail._embedded_oauth` | `CompiledPythonModule` | `gmail/_embedded_oauth.py` | `gmail/_embedded_oauth.py` (staged override) |
| `gmail._m1` | `CompiledPythonModule` | `gmail/_m1.py` | `gmail/generate.py` (renamed) |
| `gmail._m10` | `CompiledPythonModule` | `gmail/_m10.py` | `gmail/category_config.py` (renamed) |
| `gmail._m11` | `CompiledPythonModule` | `gmail/_m11.py` | `gmail/account_manager.py` (renamed) |
| `gmail._m12` | `CompiledPythonModule` | `gmail/_m12.py` | `gmail/imap_client.py` (renamed) |
| `gmail._m13` | `CompiledPythonModule` | `gmail/_m13.py` | `gmail/promo_guard.py` (renamed) |
| `gmail._m14` | `CompiledPythonModule` | `gmail/_m14.py` | `gmail/expense_summary.py` (renamed) |
| `gmail._m15` | `CompiledPythonModule` | `gmail/_m15.py` | `gmail/helpers.py` (renamed) |
| `gmail._m16` | `CompiledPythonModule` | `gmail/_m16.py` | `gmail/cache_manager.py` (renamed) |
| `gmail._m17` | `CompiledPythonModule` | `gmail/_m17.py` | `gmail/cache_pattern.py` (renamed) |
| `gmail._m18` | `CompiledPythonModule` | `gmail/_m18.py` | `gmail/cache_sender.py` (renamed) |
| `gmail._m19` | `CompiledPythonModule` | `gmail/_m19.py` | `gmail/gmail_agent.py` (renamed) |
| `gmail._m2` | `CompiledPythonModule` | `gmail/_m2.py` | `gmail/preprocessor.py` (renamed) |
| `gmail._m20` | `CompiledPythonModule` | `gmail/_m20.py` | `gmail/processed_tracker.py` (renamed) |
| `gmail._m21` | `CompiledPythonModule` | `gmail/_m21.py` | `gmail/settings.py` (renamed) |
| `gmail._m22` | `CompiledPythonModule` | `gmail/_m22.py` | `gmail/graph.py` (renamed) |
| `gmail._m23` | `CompiledPythonModule` | `gmail/_m23.py` | `gmail/gmail_orchestrator.py` (renamed) |
| `gmail._m25` | `CompiledPythonModule` | `gmail/_m25.py` | `gmail/log_filter.py` (renamed) |
| `gmail._m3` | `CompiledPythonModule` | `gmail/_m3.py` | `gmail/prompt_manager.py` (renamed) |
| `gmail._m4` | `CompiledPythonModule` | `gmail/_m4.py` | `gmail/prompt_secure.py` (renamed) |
| `gmail._m5` | `CompiledPythonModule` | `gmail/_m5.py` | `gmail/prompt_learner.py` (renamed) |
| `gmail._m6` | `CompiledPythonModule` | `gmail/_m6.py` | `gmail/safety.py` (renamed) |
| `gmail._m7` | `CompiledPythonModule` | `gmail/_m7.py` | `gmail/prompt_loader.py` (renamed) |
| `gmail._m8` | `CompiledPythonModule` | `gmail/_m8.py` | `gmail/classify.py` (renamed) |
| `gmail._m9` | `CompiledPythonModule` | `gmail/_m9.py` | `gmail/review_queue.py` (renamed) |
| `gmail.account_auth` | `CompiledPythonModule` | `gmail/account_auth.py` | `gmail/account_auth.py` |
| `gmail.action` | `CompiledPythonModule` | `gmail/action.py` | `gmail/action.py` |
| `gmail.add_training_data` | `CompiledPythonModule` | `gmail/add_training_data.py` | `gmail/add_training_data.py` |
| `gmail.category_normalizer` | `CompiledPythonModule` | `gmail/category_normalizer.py` | `gmail/category_normalizer.py` |
| `gmail.classification_guard` | `CompiledPythonModule` | `gmail/classification_guard.py` | `gmail/classification_guard.py` |
| `gmail.collect` | `CompiledPythonModule` | `gmail/collect.py` | `gmail/collect.py` |
| `gmail.download` | `CompiledPythonModule` | `gmail/download.py` | `gmail/download.py` |
| `gmail.embed_model` | `CompiledPythonModule` | `gmail/embed_model.py` | `gmail/embed_model.py` |
| `gmail.expense_approval` | `CompiledPythonModule` | `gmail/expense_approval.py` | `gmail/expense_approval.py` |
| `gmail.fetch` | `CompiledPythonModule` | `gmail/fetch.py` | `gmail/fetch.py` |
| `gmail.generate_gate` | `CompiledPythonModule` | `gmail/generate_gate.py` | `gmail/generate_gate.py` |
| `gmail.gmail_api` | `CompiledPythonModule` | `gmail/gmail_api.py` | `gmail/gmail_api.py` |
| `gmail.keep` | `CompiledPythonModule` | `gmail/keep.py` | `gmail/keep.py` |
| `gmail.ml_classifier` | `CompiledPythonModule` | `gmail/ml_classifier.py` | `gmail/ml_classifier.py` |
| `gmail.ports` | `CompiledPythonModule` | `gmail/ports.py` | `gmail/ports.py` |
| `gmail.process` | `CompiledPythonModule` | `gmail/process.py` | `gmail/process.py` |
| `gmail.public_model` | `CompiledPythonModule` | `gmail/public_model.py` | `gmail/public_model.py` |
| `gmail.recovery` | `CompiledPythonModule` | `gmail/recovery.py` | `gmail/recovery.py` |
| `gmail.regional_catalog` | `CompiledPythonModule` | `gmail/regional_catalog.py` | `gmail/regional_catalog.py` |
| `gmail.rule_engine` | `CompiledPythonModule` | `gmail/rule_engine.py` | `gmail/rule_engine.py` |
| `gmail.state` | `CompiledPythonModule` | `gmail/state.py` | `gmail/state.py` |
| `gmail.unimportant` | `CompiledPythonModule` | `gmail/unimportant.py` | `gmail/unimportant.py` |
| `learning` | `CompiledPythonPackage` | `learning/__init__.py` | `learning/__init__.py` |
| `learning._l1` | `CompiledPythonModule` | `learning/_l1.py` | `learning/user_rule_store.py` (renamed) |
| `learning._l2` | `CompiledPythonModule` | `learning/_l2.py` | `learning/rule_builder.py` (renamed) |
| `learning.graph_integration` | `CompiledPythonModule` | `learning/graph_integration.py` | `learning/graph_integration.py` |
| `learning.memory_store` | `CompiledPythonModule` | `learning/memory_store.py` | `learning/memory_store.py` |
| `llm` | `CompiledPythonNamespacePackage` | `llm` | `llm/` (namespace directory) |
| `llm.local_llama_client` | `CompiledPythonModule` | `llm/local_llama_client.py` | `llm/local_llama_client.py` |
| `main` | `CompiledPythonModule` | `main.py` | `main.py` |
| `master_orchestrator` | `CompiledPythonModule` | `master_orchestrator.py` | `master_orchestrator.py` |
| `providers` | `CompiledPythonPackage` | `providers/__init__.py` | `providers/__init__.py` |
| `providers.imap` | `CompiledPythonPackage` | `providers/imap/__init__.py` | `providers/imap/__init__.py` |
| `providers.imap.client` | `CompiledPythonModule` | `providers/imap/client.py` | `providers/imap/client.py` |
| `providers.imap.credentials` | `CompiledPythonModule` | `providers/imap/credentials.py` | `providers/imap/credentials.py` |
| `providers.imap.setup` | `CompiledPythonModule` | `providers/imap/setup.py` | `providers/imap/setup.py` |
| `providers.outlook` | `CompiledPythonPackage` | `providers/outlook/__init__.py` | `providers/outlook/__init__.py` |
| `providers.outlook.client` | `CompiledPythonModule` | `providers/outlook/client.py` | `providers/outlook/client.py` |
| `providers.outlook.credentials` | `CompiledPythonModule` | `providers/outlook/credentials.py` | `providers/outlook/credentials.py` |
| `providers.outlook.setup` | `CompiledPythonModule` | `providers/outlook/setup.py` | `providers/outlook/setup.py` |
| `service` | `CompiledPythonPackage` | `service/__init__.py` | `service/__init__.py` |
| `service.core` | `CompiledPythonModule` | `service/core.py` | `service/core.py` |
| `service.linux_service` | `CompiledPythonModule` | `service/linux_service.py` | `service/linux_service.py` |
| `service.macos_service` | `CompiledPythonModule` | `service/macos_service.py` | `service/macos_service.py` |
| `service.windows_service` | `CompiledPythonModule` | `service/windows_service.py` | `service/windows_service.py` |
| `telegram_agent` | `CompiledPythonModule` | `telegram_agent.py` | `telegram_agent.py` |
| `utils` | `CompiledPythonPackage` | `utils/__init__.py` | `utils/__init__.py` |
| `utils._x9` | `CompiledPythonModule` | `utils/_x9.py` | `utils/license.py` (renamed) |
| `utils.ai_trace` | `CompiledPythonModule` | `utils/ai_trace.py` | `utils/ai_trace.py` |
| `utils.audio` | `CompiledPythonModule` | `utils/audio.py` | `utils/audio.py` |
| `utils.billing_period` | `CompiledPythonModule` | `utils/billing_period.py` | `utils/billing_period.py` |
| `utils.credential_store` | `CompiledPythonModule` | `utils/credential_store.py` | `utils/credential_store.py` |
| `utils.env_loader` | `CompiledPythonModule` | `utils/env_loader.py` | `utils/env_loader.py` |
| `utils.file_lock` | `CompiledPythonModule` | `utils/file_lock.py` | `utils/file_lock.py` |
| `utils.license_pubkey` | `CompiledPythonModule` | `utils/license_pubkey.py` | `utils/license_pubkey.py` |
| `utils.llm_utils` | `CompiledPythonModule` | `utils/llm_utils.py` | `utils/llm_utils.py` |
| `utils.logging_setup` | `CompiledPythonModule` | `utils/logging_setup.py` | `utils/logging_setup.py` |
| `utils.model_setup` | `CompiledPythonModule` | `utils/model_setup.py` | `utils/model_setup.py` |
| `utils.privacy` | `CompiledPythonModule` | `utils/privacy.py` | `utils/privacy.py` |
| `utils.profile_lifecycle` | `CompiledPythonModule` | `utils/profile_lifecycle.py` | `utils/profile_lifecycle.py` |
| `utils.prompt_guard` | `CompiledPythonModule` | `utils/prompt_guard.py` | `utils/prompt_guard.py` |
| `utils.resource_bundle` | `CompiledPythonModule` | `utils/resource_bundle.py` | `utils/resource_bundle.py` |
| `utils.runtime_mode` | `CompiledPythonModule` | `utils/runtime_mode.py` | `utils/runtime_mode.py` |
| `utils.runtime_paths` | `CompiledPythonModule` | `utils/runtime_paths.py` | `utils/runtime_paths.py` |
| `utils.scheduler` | `CompiledPythonModule` | `utils/scheduler.py` | `utils/scheduler.py` |
| `utils.secrets_vault` | `CompiledPythonModule` | `utils/secrets_vault.py` | `utils/secrets_vault.py` |
| `utils.telegram_pairing` | `CompiledPythonModule` | `utils/telegram_pairing.py` | `utils/telegram_pairing.py` |
| `utils.telegram_scan_notification` | `CompiledPythonModule` | `utils/telegram_scan_notification.py` | `utils/telegram_scan_notification.py` |
| `utils.tracker` | `CompiledPythonModule` | `utils/tracker.py` | `utils/tracker.py` |
| `utils.trial_state` | `CompiledPythonModule` | `utils/trial_state.py` | `utils/trial_state.py` |
| `utils.trial_usage` | `CompiledPythonModule` | `utils/trial_usage.py` | `utils/trial_usage.py` |
| `utils.update_check` | `CompiledPythonModule` | `utils/update_check.py` | `utils/update_check.py` |