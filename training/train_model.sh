#!/usr/bin/env bash
# Train and evaluate the model using an already-prepared augmented dataset.
set -euo pipefail

DATA="training/public_emails_augmented.csv"
DRY_RUN=1
SHOW_COMMANDS=0
NO_ARGS=1
PYTHON="${PYTHON:-python3}"
if [[ "$PYTHON" == "python3" && -x ".venv/bin/python" ]]; then
  PYTHON=".venv/bin/python"
fi

usage() {
  cat <<EOF
Usage: $(basename "$0") [OPTIONS]

Train and run holdout tests. Prepare the dataset first with prepare_training_data.sh.

Options:
  -d, --data PATH   Prepared dataset CSV (default: $DATA)
  -n, --dry-run     Show commands without running them
  -x, --execute     Train and test the model
  -h, --help        Show this help
EOF
}

while (( $# )); do
  NO_ARGS=0
  case "$1" in
    -d|--data) DATA="$2"; shift 2 ;;
    -n|--dry-run) DRY_RUN=1; SHOW_COMMANDS=1; shift ;;
    -x|--execute) DRY_RUN=0; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 1 ;;
  esac
done

if (( NO_ARGS )); then
  echo "This script only trains and tests; it does not rebuild the dataset."
  echo "Step 1: ./training/prepare_training_data.sh --execute"
  echo "Step 2: ./training/train_model.sh --execute"
  exit 0
fi

if [[ ! -f "$DATA" ]]; then
  echo "Prepared dataset not found: $DATA" >&2
  echo "Run ./training/prepare_training_data.sh --execute first." >&2
  exit 1
fi

run() {
  if (( DRY_RUN )); then
    if (( SHOW_COMMANDS )); then
      printf '+ %s\n' "$(printf '%q ' "$@")"
    fi
  else
    "$@"
  fi
}

if (( DRY_RUN && !SHOW_COMMANDS )); then
  echo "Dry run only; no files or models changed. Use --execute to train and test."
fi
run "$PYTHON" -m gmail.embed_model train --csv "$DATA"
echo "--- main holdout"
run "$PYTHON" -m gmail.embed_model test --csv training/holdout/holdout.csv
echo "--- security holdout"
run "$PYTHON" -m gmail.embed_model test --csv training/holdout/holdout_security.csv
echo "--- urgent-action holdout"
run "$PYTHON" -m gmail.embed_model test --csv training/holdout/holdout_urgent.csv
echo "--- finance holdout"
run "$PYTHON" -m gmail.embed_model test --csv training/holdout/holdout_finance.csv
