#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

export SDKROOT=/Library/Developer/CommandLineTools/SDKs/MacOSX26.5.sdk

BUNDLE=build/issuer/resources.bundle
OAUTH=google-oauth-client.json

for f in "$BUNDLE" "$OAUTH"; do
  [[ -f $f ]] || { echo "Missing: $f" >&2; exit 1; }
done

OUTPUT_DIR=build/nuitka-release
ARTIFACT_DIR=dist

# Remove output from the previous build before rebuilding.
.venv/bin/python scripts/build_release.py \
  --output-dir "$OUTPUT_DIR" \
  --artifact-dir "$ARTIFACT_DIR" \
  --clean \
  --clean-artifacts

.venv/bin/python scripts/build_release.py \
  --output-dir "$OUTPUT_DIR" \
  --artifact-dir "$ARTIFACT_DIR" \
  --resource-bundle "$BUNDLE" \
  --oauth-client "$OAUTH"
