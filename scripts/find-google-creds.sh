#!/bin/sh
# find-google-creds.sh
# Scan a project for Google credential files / secrets (working tree + git history).
# Reports locations and masked previews only — never prints full secrets.
# POSIX sh compatible (runs under dash, ash, bash).

set -u

ROOT="${1:-.}"
cd "$ROOT" || { echo "Cannot cd into $ROOT"; exit 1; }

echo "=== Scanning: $(pwd) ==="
echo

# ---------- Helpers: path relative to current dir ----------
GIT_PREFIX=""
if git rev-parse --git-dir >/dev/null 2>&1; then
  GIT_PREFIX="$(git rev-parse --show-prefix 2>/dev/null)"   # e.g. "sub/dir/" ("" at root)
fi

relpath() {
  p="$1"
  if [ -z "$GIT_PREFIX" ]; then
    printf '%s' "$p"
  else
    case "$p" in
      "$GIT_PREFIX"*) printf '%s' "${p#"$GIT_PREFIX"}" ;;
      *)              printf '//%s' "$p" ;;
    esac
  fi
}

short_commit() {
  printf '%s' "$1" | cut -c1-12
}

# Masking sed script (works in POSIX sed)
MASK='s/\(AIza[0-9A-Za-z_-]\{4\}\)[0-9A-Za-z_-]*/\1***MASKED***/g; s/\(ya29\.[0-9A-Za-z_-]\{4\}\)[0-9A-Za-z_-]*/\1***MASKED***/g; s/\("\(private_key\|client_secret\|refresh_token\)"[[:space:]]*:[[:space:]]*"\)[^"]*/\1***MASKED***/g'

SECRET_PATTERN='AIza[0-9A-Za-z_-]\{35\}|"private_key"[[:space:]]*:[[:space:]]*"-----BEGIN|"client_secret"[[:space:]]*:[[:space:]]*"|"refresh_token"[[:space:]]*:[[:space:]]*"|ya29\.[0-9A-Za-z_-]\{1,\}'

# ---------- 1. Known Google credential FILE NAMES ----------
echo "--- [1] Credential files by name (working tree) ---"
find . \
  -type d \( -name .git -o -name node_modules -o -name .venv -o -name venv \) -prune -o \
  -type f \( \
      -iname "*token*.json" -o \
      -iname "*credential*.json" -o \
      -iname "*service*account*.json" -o \
      -iname "client_secret*.json" -o \
      -iname "client_secrets*.json" -o \
      -iname "*oauth*.json" -o \
      -iname "application_default_credentials.json" -o \
      -iname "*.p12" -o \
      -iname "*google*.pem" -o \
      -iname "google-services.json" \
  \) -print 2>/dev/null
echo

# ---------- 2. Known Google credential file names in GIT HISTORY ----------
echo "--- [2] Credential files by name (git history, all branches) ---"
if git rev-parse --git-dir >/dev/null 2>&1; then
  git log --all --pretty=format: --name-only --diff-filter=A 2>/dev/null \
    | sort -u \
    | grep -Ei '(^|/)(.*token.*\.json|.*credential.*\.json|.*service[_-]?account.*\.json|client_secrets?.*\.json|.*oauth.*\.json|application_default_credentials\.json|.*\.p12|google.*\.pem|google-services\.json)$' \
    | while IFS= read -r p; do
        relpath "$p"; echo
      done
  :
else
  echo "(not a git repo)"
fi
echo

# ---------- 3. Google API key / secret PATTERNS (working tree) ----------
echo "--- [3] Secret patterns in working tree (grep) ---"
grep -rInE \
  --exclude-dir=.git --exclude-dir=node_modules --exclude-dir=.venv --exclude-dir=venv \
  --exclude-dir=dist --exclude-dir=build \
  --include="*.json" --include="*.yaml" --include="*.yml" \
  --include="*.env*" --include="*.ini" --include="*.cfg" \
  --include="*.js" --include="*.ts" --include="*.py" --include="*.go" \
  --include="*.java" --include="*.rb" --include="*.php" \
  -e 'AIza[0-9A-Za-z_-]\{35\}' \
  -e '"private_key"[[:space:]]*:[[:space:]]*"-----BEGIN' \
  -e '"client_secret"[[:space:]]*:[[:space:]]*"[^"]\{1,\}' \
  -e '"refresh_token"[[:space:]]*:[[:space:]]*"[^"]\{1,\}' \
  -e 'ya29\.[0-9A-Za-z_-]\{1,\}' \
  . 2>/dev/null \
  | sed -e "$MASK"
echo

# ---------- 4. Same patterns in GIT HISTORY (blob content) ----------
echo "--- [4] Secret patterns in git history (all commits) ---"
if git rev-parse --git-dir >/dev/null 2>&1; then
  found=0
  tmp_commits=$(mktemp)
  tmp_paths=$(mktemp)
  # shellcheck disable=SC2064
  trap "rm -f '$tmp_commits' '$tmp_paths'" EXIT INT TERM

  git rev-list --all 2>/dev/null > "$tmp_commits"
  while IFS= read -r commit; do
    [ -z "$commit" ] && continue
    git ls-tree -r --name-only "$commit" 2>/dev/null > "$tmp_paths"
    while IFS= read -r path; do
      [ -z "$path" ] && continue
      case "$path" in
        *.json|*.yaml|*.yml|*.env*|*.ini|*.cfg|*.js|*.ts|*.py|*.go|*.java|*.rb|*.php|*.pem|*.txt)
          content=$(git show "${commit}:${path}" 2>/dev/null) || continue
          if printf '%s' "$content" | grep -qE "$SECRET_PATTERN"; then
            echo "HIT  $(short_commit "$commit")  $(relpath "$path")"
            found=1
          fi
          ;;
      esac
    done < "$tmp_paths"
  done < "$tmp_commits"

  [ "$found" -eq 0 ] && echo "(none)"
  rm -f "$tmp_commits" "$tmp_paths"
  trap - EXIT INT TERM
else
  echo "(not a git repo)"
fi
echo

# ---------- 5. Summary of risky filenames currently tracked ----------
echo "--- [5] Currently tracked files matching risky names ---"
if git rev-parse --git-dir >/dev/null 2>&1; then
  git ls-files 2>/dev/null \
    | grep -Ei '(^|/)(.*token.*\.json|.*credential.*\.json|.*service[_-]?account.*\.json|client_secrets?.*\.json|.*oauth.*\.json|application_default_credentials\.json|.*\.p12|google.*\.pem|google-services\.json)$' \
    | while IFS= read -r p; do
        relpath "$p"; echo
      done
  :
else
  echo "(not a git repo)"
fi
echo

echo "=== Done ==="
