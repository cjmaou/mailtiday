#!/usr/bin/env bash
# Rebuild the augmented training CSV from the pristine baseline and supplemental samples.
set -euo pipefail

BASE="training/public_emails.csv"
DATA="training/public_emails_augmented.csv"
ALLOW_EXTRA=()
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

Rebuild the augmented dataset only; it does not train the model.

Options:
  -b, --base PATH     Pristine baseline CSV (default: $BASE)
  -d, --data PATH     Augmented output CSV (default: $DATA)
  -a, --allow LABEL   Additional category to allow (may be repeated; missing labels are detected automatically)
  -n, --dry-run       Show commands without running them
  -x, --execute       Rebuild the augmented dataset
  -h, --help          Show this help
EOF
}

while (( $# )); do
  NO_ARGS=0
  case "$1" in
    -b|--base) BASE="$2"; shift 2 ;;
    -d|--data) DATA="$2"; shift 2 ;;
    -a|--allow) ALLOW_EXTRA+=("$2"); shift 2 ;;
    -n|--dry-run) DRY_RUN=1; SHOW_COMMANDS=1; shift ;;
    -x|--execute) DRY_RUN=0; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 1 ;;
  esac
done

training_files=(training/public_email_train*.csv)
category_info=$("$PYTHON" - "$BASE" "${training_files[@]}" <<'PY'
import csv
import sys

def categories(path):
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames or "category" not in reader.fieldnames:
            raise SystemExit(f"{path}: missing category column")
        labels = {(row.get("category") or "").strip() for row in reader}
    labels.discard("")
    return labels

base_labels = categories(sys.argv[1])
source_labels = set().union(*(categories(path) for path in sys.argv[2:]))
print(" ".join(sorted(base_labels | source_labels)))
print(" ".join(sorted(source_labels - base_labels)) or "-")
PY
)
ALL_CATEGORIES=${category_info%%$'\n'*}
NEW_CATEGORIES=${category_info#*$'\n'}
ALLOW_CATEGORIES=()
if [[ -n "$NEW_CATEGORIES" && "$NEW_CATEGORIES" != "-" ]]; then
  read -r -a ALLOW_CATEGORIES <<< "$NEW_CATEGORIES"
fi
if [[ -n "${ALLOW_EXTRA[*]-}" ]]; then
  ALLOW_CATEGORIES+=("${ALLOW_EXTRA[@]}")
fi

echo "Training categories: $ALL_CATEGORIES"
if [[ ${#ALLOW_CATEGORIES[@]} -gt 0 ]]; then
  echo "Additional allowed categories: ${ALLOW_CATEGORIES[*]}"
else
  echo "Additional allowed categories: none"
fi

if (( NO_ARGS )); then
  echo "No actions taken (default dry run)."
  echo "To rebuild the dataset: ./training/prepare_training_data.sh --execute"
  echo "Then train and test: ./training/train_model.sh --execute"
  exit 0
fi
if (( DRY_RUN && !SHOW_COMMANDS )); then
  echo "Dry run only; no files changed. Use --execute to rebuild the dataset."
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

run cp "$BASE" "$DATA"
for f in "${training_files[@]}"; do
  if (( !DRY_RUN || SHOW_COMMANDS )); then
    echo "Importing $f"
  fi
  import_args=(--base "$DATA" --out "$DATA" --import "$f")
  if [[ ${#ALLOW_CATEGORIES[@]} -gt 0 ]]; then
    import_args+=(--allow "${ALLOW_CATEGORIES[@]}")
  fi
  run "$PYTHON" -m gmail.add_training_data "${import_args[@]}"
done
if (( !DRY_RUN )); then
  echo "Prepared dataset: $DATA"
  echo "Next: ./training/train_model.sh --execute"
fi
