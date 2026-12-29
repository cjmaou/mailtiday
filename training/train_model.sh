#!/usr/bin/env bash
#
# retrain.sh - Rebuild augmented dataset from pristine base, retrain, run holdouts.
#
set -euo pipefail

BASE="training/public_emails.csv"
DATA="training/public_emails_augmented.csv"
ALLOW="ACCOUNT_SECURITY"
DRY_RUN=0
PYTHON="${PYTHON:-python3}"
if [[ "$PYTHON" == "python3" && -x ".venv/bin/python" ]]; then
  PYTHON=".venv/bin/python"
fi

usage() {
  cat <<EOF
Usage: $(basename "$0") [OPTIONS]

Options:
  -b, --base PATH     Pristine base CSV (default: $BASE)
  -d, --data PATH     Augmented output CSV (default: $DATA)
  -a, --allow LABEL   --allow value (default: $ALLOW)
  -n, --dry-run       Show commands without running them
  -h, --help          Show this help
EOF
}

while (( $# )); do
  case "$1" in
    -b|--base)    BASE="$2"; shift 2 ;;
    -d|--data)    DATA="$2"; shift 2 ;;
    -a|--allow)   ALLOW="$2"; shift 2 ;;
    -n|--dry-run) DRY_RUN=1; shift ;;
    -h|--help)    usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 1 ;;
  esac
done

run() {
  if (( DRY_RUN )); then
    printf '+ %s\n' "$(printf '%q ' "$@")"
  else
    "$@"
  fi
}

# 0. start from the pristine base
run cp "$BASE" "$DATA"

# 1. import each AI-drafted file (duplicates are skipped)
for f in training/public_email_train*.csv; do
  echo "Importing $f"
  run "$PYTHON" -m gmail.add_training_data \
    --base "$DATA" --out "$DATA" --import "$f" --allow "$ALLOW"
done

# 2. train the embedding model once, after all imports
run "$PYTHON" -m gmail.embed_model train --csv "$DATA"

# 3. test
echo "--- main holdout"
run "$PYTHON" -m gmail.embed_model test --csv training/holdout/holdout.csv
echo "--- security holdout"
run "$PYTHON" -m gmail.embed_model test --csv training/holdout/holdout_security.csv