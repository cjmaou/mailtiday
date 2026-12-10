# Independent Repository Migration

The former monorepo was split into three independent local repositories:

| Repository | Former paths | Role |
|---|---|---|
| `mailtiday` | `core/`, plus earlier root-level application history | Customer application |
| `mailtiday-free` | `mailtiday-free-issuer/` | Trial-license server |
| `mailtiday-pro` | `mailtiday-pro-issuer/` and `license_revoke/` | Paid-license and revocation servers |

This checkout has its own object database and no configured remote. Nothing was
pushed. The original monorepo was retained unchanged. Current source changes were
carried into these working trees without creating migration commits.

## History

Component commits retain their authors, dates and messages. Application history
from before the move into `core/` was included; extracting only that directory
would have lost those earlier commits. Empty component commits were pruned, and
commit IDs changed when paths and parentage changed. The mapping is recorded in
`.git/filter-repo/commit-map`. Normal branch/tag history was extracted; internal
agent checkpoint refs were left in the original repository.

Retaining history also retains any previously committed credentials, personal
configuration or licenses. Ignoring/removing a current file does not erase its
historical contents. Review historical secrets and rotate affected credentials
before granting access or publishing a remote.

## Working locally

Work from this repository root, without a `core/` prefix. Create `.venv` here
using Python 3.12 and restore dependencies from the requirements files.
Do not move an old environment: interpreter paths may be embedded in scripts.
The development environment is independent of each server's environment.

The previous local configuration was preserved as ignored `.env`.
`.env.example` is the public example. Legacy `config.env` is a fallback only
when `.env` is absent, and `GMAIL_AGENT_CONFIG_FILE` still overrides the path.
Existing local configuration values take precedence over new defaults.

Generated compilation files belong in `build/`; archives/checksums in `dist/`.
Keep tracked packaging inputs in `release/`. Cleanup now stops at this repository
boundary and must never remove sibling issuer files.

Runtime paths, vault service names, environment variables, public verification
key, license token format and signed-license semantics are unchanged.
No signing key was generated or replaced. Tests that exercise processing must
provide a test license rather than depend on a developer's private license file.

## Server integration

The customer application must not import code from an issuer checkout.
Issuers must retain compatible signatures and payloads, and explicitly coordinate
public-key changes with the application. See [license contract](LICENSE_CONTRACT.md).
Server installation, configuration and databases remain server concerns; moving
these source checkouts does not deploy or restart any live service.

## Migration validation

The extracted histories contain 148 application, 13 Free issuer and 17 Pro
repository commits. History checks verify object integrity, author names/emails
and timestamps, pre-`core/` application history, independent object stores and
the absence of configured remotes. The original source-file hashes, Git refs,
HEAD and working-tree status were verified unchanged.

Application migration validation covers cleanup boundaries, polling/configuration,
source staging, release setup, licensing/bundles, imports and isolated MCP
subprocesses. Test dependencies were restored in this repository's fresh `.venv`.
This does not certify a native customer build or install the complete local-model
toolchain; follow [native release preparation](RELEASES.md) to restore the full
release requirements and build on each target platform.
