#!/bin/bash

set -euo pipefail

usage() {
    cat <<'EOF'
Usage: scripts/userhome_cleanup.sh [--apply] [--yes] [--root PATH]

By default, show a dry run only. Use --apply to move known legacy data into
an archive folder under the MailTiday data directory. --yes skips confirmation.
EOF
}

apply=false
auto_yes=false
root=""

while (($#)); do
    case "$1" in
        --apply)
            apply=true
            shift
            ;;
        --yes)
            auto_yes=true
            shift
            ;;
        --root)
            if (($# < 2)); then
                echo "Missing value for --root" >&2
                usage >&2
                exit 2
            fi
            root="$2"
            shift 2
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Unknown option: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

if [[ -z "$root" ]]; then
    if [[ -n "${GMAIL_AGENT_DATA_DIR:-}" ]]; then
        root="$GMAIL_AGENT_DATA_DIR"
    elif [[ -n "${AGENT_DATA_DIR:-}" ]]; then
        root="$AGENT_DATA_DIR"
    else
        root="$HOME/.gmail_agent"
    fi
fi

root="$(cd -- "$(dirname -- "$root")" 2>/dev/null && pwd -P)/$(basename -- "$root")" 
if [[ ! -d "$root" ]]; then
    echo "MailTiday data directory does not exist: $root" >&2
    exit 1
fi

# The script is deliberately conservative: active state, credentials, receipts,
# configuration, licenses, models, logs, trial state, and the SQLite memory store
# are never candidates for cleanup.
candidates=(
    "templates"
    "backups"
    "cache/processed_emails.json"
    "cache/history.json"
    "cache/sender_cache.json"
    "cache/gmail_agent.lock"
    "cache/review_queue.json.lock"
)

existing=()
for relative in "${candidates[@]}"; do
    path="$root/$relative"
    if [[ -e "$path" || -L "$path" ]]; then
        existing+=("$relative")
    fi
done

printf 'MailTiday data directory: %s\n' "$root"

if ((${#existing[@]} == 0)); then
    echo "No known legacy items found."
    exit 0
fi

if [[ "$apply" == false ]]; then
    echo "Dry run: no files will be moved."
    echo "The following legacy items would be archived:"
    for relative in "${existing[@]}"; do
        printf '  %s\n' "$relative"
    done
    echo "Run with --apply to archive these items."
    exit 0
fi

printf 'Known legacy items will be moved to an archive under %s:\n' "$root"
for relative in "${existing[@]}"; do
    printf '  %s\n' "$relative"
done

if [[ "$auto_yes" != true ]]; then
    if [[ ! -t 0 ]]; then
        echo "Refusing --apply without --yes in a non-interactive shell." >&2
        exit 1
    fi
    read -r -p "Archive these items? [y/N] " answer
    if [[ ! "$answer" =~ ^[Yy]([Ee][Ss])?$ ]]; then
        echo "Cleanup cancelled."
        exit 0
    fi
fi

timestamp="$(date '+%Y%m%d-%H%M%S')"
archive="$root/archive-$timestamp"
mkdir -p -- "$archive"

for relative in "${existing[@]}"; do
    source="$root/$relative"
    destination="$archive/$relative"
    mkdir -p -- "$(dirname -- "$destination")"
    mv -- "$source" "$destination"
    printf 'Archived: %s -> %s\n' "$relative" "${destination#$root/}"
done

for directory in "$root/cache" "$root/templates" "$root/backups"; do
    if [[ -d "$directory" ]] && ! find "$directory" -mindepth 1 -print -quit | grep -q .; then
        rmdir -- "$directory"
    fi
done

echo "Cleanup complete."
