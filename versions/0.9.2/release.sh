#!/usr/bin/env bash
# Release helper for the JK BMS (BLE) integration.
#
#   ./release.sh beta  [patch|minor|major] [--message "text"]   (default: patch)
#   ./release.sh stable [--message "text"] [--checks]
#   ./release.sh check
#
# beta   : bumps VERSION/manifest to <base>-beta.<n>, runs the tests, builds the
#          rollback copy, commits, tags and pushes the beta branch, then creates
#          a GitHub pre-release.
# stable : merges beta fast-forward into stable, ships <base> without the beta
#          suffix, pushes stable, creates the regular release and moves the
#          "stable" tag. No test run: the beta the user released was tested;
#          --checks runs the full suite anyway.
#
# Everything new goes to beta. stable only moves on an explicit call.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

BETA_BRANCH="beta"
STABLE_BRANCH="stable"
MANIFEST="custom_components/jk_bms_ble/manifest.json"
VERSION_FILE="VERSION"
CHANGELOG="CHANGELOG.md"

red()   { printf '\033[31m%s\033[0m\n' "$*" >&2; }
green() { printf '\033[32m%s\033[0m\n' "$*"; }
log()   { printf '\033[1m%s\033[0m\n' "$*"; }

die() { red "Abbruch: $*"; exit 1; }

fetch_all() { git fetch --tags --prune origin; }

need_clean_worktree() {
  if [ -n "$(git status --porcelain)" ]; then
    red "Arbeitsverzeichnis ist nicht sauber:"
    git status --short >&2
    die "erst committen oder verwerfen"
  fi
}

# HEAD is symbolic: read the branch file, git may shorten "stable" to the
# tag of the same name.
current_branch() {
  local ref
  ref="$(cat .git/HEAD 2>/dev/null || true)"
  case "$ref" in
    "ref: refs/heads/"*) echo "${ref#ref: refs/heads/}" ;;
    *) echo "detached" ;;
  esac
}

ensure_branch() {
  local branch="$1"
  if git rev-parse --verify --quiet "refs/heads/$branch" >/dev/null; then
    return 0
  fi
  git switch --track "$branch" >/dev/null 2>&1 && git switch - >/dev/null 2>&1
}

# Test environment: the local venv, else $RELEASE_PYTHON (a python that has
# pytest-homeassistant-custom-component and ruff), else plain python3.
test_python() {
  if [ -n "${RELEASE_PYTHON:-}" ]; then echo "$RELEASE_PYTHON"; return; fi
  if [ -x "$ROOT/.venv/bin/python" ]; then echo "$ROOT/.venv/bin/python"; return; fi
  if [ -x /tmp/opencode/.venv/bin/python ]; then echo /tmp/opencode/.venv/bin/python; return; fi
  echo python3
}

run_checks() {
  local python
  python="$(test_python)"
  log "Prüfungen mit $python"
  "$python" -m ruff check custom_components tests
  "$python" -m ruff format --check custom_components tests
  log "Tests laufen (das dauert einige Minuten)"
  "$python" -m pytest -q
}

set_version() {
  local version="$1"
  printf '%s\n' "$version" > "$VERSION_FILE"
  "$(test_python)" - "$MANIFEST" "$version" <<'PY'
import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
data = json.loads(path.read_text())
data["version"] = sys.argv[2]
path.write_text(json.dumps(data, indent=2) + "\n")
PY
}

# The first released heading of the changelog follows the released version.
update_changelog_heading() {
  local version="$1"
  "$(test_python)" - "$CHANGELOG" "$version" <<'PY'
import re
import sys
from pathlib import Path

path = Path(sys.argv[1])
version = sys.argv[2]
text = path.read_text()
match = re.search(r"^## \d+\.\d+\.\d+(-beta\.\d+)?$", text, re.MULTILINE)
if match is not None and match.group(0) != f"## {version}":
    text = text[: match.start()] + f"## {version}" + text[match.end() :]
    path.write_text(text)
PY
}

rollback_copy() {
  local version="$1"
  local target="versions/$version"
  [ -d "$target" ] && return 0
  log "Rollback-Kopie nach $target"
  mkdir -p "$target"
  git ls-files -z | while IFS= read -r -d '' file; do
    case "$file" in
      versions/*|*.db|*.sqlite*|*.env|.env*|*keystore*|*.jks) continue ;;
    esac
    mkdir -p "$target/$(dirname "$file")"
    cp "$file" "$target/$file"
  done
}

next_base_version() {
  local kind="${1:-patch}"
  local base major minor patch
  base="$(tr -d '[:space:]' < "$VERSION_FILE" | sed 's/-beta\.[0-9]*$//')"
  IFS=. read -r major minor patch <<< "$base"
  case "$kind" in
    major) major=$((major + 1)); minor=0; patch=0 ;;
    minor) minor=$((minor + 1)); patch=0 ;;
    patch) patch=$((patch + 1)) ;;
    *) die "Unbekannte Art '$kind' (patch|minor|major)" ;;
  esac
  echo "$major.$minor.$patch"
}

latest_beta_build() {
  local base="$1"
  git tag --list "$base-beta.*" | sed -n "s/^$base-beta\.\([0-9]\+\)$/\1/p" | sort -n | tail -1
}

release_notes() {
  "$(test_python)" - "$CHANGELOG" "${1:-}" <<'PY'
import re
import sys
from pathlib import Path

lines = Path(sys.argv[1]).read_text().splitlines()
version = sys.argv[2]
out: list[str] = []
started = False
for line in lines:
    if line.startswith("## "):
        if started:
            break
        if re.match(r"^## \d+\.\d+\.\d+(-beta\.\d+)?$", line):
            started = True
        continue
    if started:
        out.append(line)
text = "\n".join(out).strip()
print(text or "Siehe CHANGELOG.md")
if version:
    print()
    print(
        f"> Beta-Version `{version}` – nicht automatisch in HACS, sondern über "
        "\u201eVersionen anzeigen\u201c."
    )
PY
}

# ------------------------------------------------------------------ beta ---
release_beta() {
  local kind="patch"
  local message=""
  while [ $# -gt 0 ]; do
    case "$1" in
      patch|minor|major) kind="$1" ;;
      --message) shift; message="${1:-}" ;;
      *) die "Unbekanntes Argument '$1'" ;;
    esac
    shift
  done

  fetch_all
  if [ "$(current_branch)" != "$BETA_BRANCH" ]; then
    need_clean_worktree
    log "Wechsel auf $BETA_BRANCH"
    git switch "$BETA_BRANCH"
    git pull --ff-only origin "$BETA_BRANCH"
  fi
  need_clean_worktree

  local base build version
  base="$(next_base_version "$kind")"
  build="$(latest_beta_build "$base")"
  build="${build:-0}"
  version="$base-beta.$((build + 1))"

  log "Beta-Release $version vorbereiten"
  set_version "$version"
  update_changelog_heading "$version"
  rollback_copy "$version"
  run_checks

  git add -A
  git commit -m "$version: ${message:-$version}"
  git tag "$version"
  git push origin "refs/heads/$BETA_BRANCH:refs/heads/$BETA_BRANCH"
  git push origin "refs/tags/$version:refs/tags/$version"
  gh release create "$version" --title "$version" --prerelease \
    --notes "$(release_notes "$version")"
  green "Beta $version veröffentlicht"
}

# ---------------------------------------------------------------- stable ---
release_stable() {
  local message=""
  local checks=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --message) shift; message="${1:-}" ;;
      --checks) checks=1 ;;
      *) die "Unbekanntes Argument '$1'" ;;
    esac
    shift
  done

  fetch_all
  [ "$(current_branch)" = "$STABLE_BRANCH" ] ||
    die "Bitte auf '$STABLE_BRANCH' auschecken und erneut starten"
  need_clean_worktree
  git fetch origin "refs/heads/$STABLE_BRANCH:refs/remotes/origin/$STABLE_BRANCH"

  # The branch name "stable" is ambiguous (a tag uses it too): use full refs.
  local beta_version stable_version behind ahead
  behind="$(git rev-list --count "refs/heads/$BETA_BRANCH..refs/heads/$STABLE_BRANCH")"
  ahead="$(git rev-list --count "refs/heads/$STABLE_BRANCH..refs/heads/$BETA_BRANCH")"
  if [ "$behind" != "0" ]; then
    # Only release tooling (release.sh, rollback copies): fast-forward the
    # stable side onto beta instead of blocking the release.
    log "$STABLE_BRANCH hat $behind eigene Commits, werden mit $BETA_BRANCH zusammengeführt"
    git merge --no-edit "refs/heads/$BETA_BRANCH" ||
      die "beta lässt sich nicht mergen"
    ahead="$(git rev-list --count "refs/heads/$STABLE_BRANCH..refs/heads/$BETA_BRANCH")"
  fi
  beta_version="$(git show "refs/heads/$BETA_BRANCH:$VERSION_FILE" | tr -d '[:space:]')"
  stable_version="${beta_version%%-beta.*}"
  [ "$beta_version" != "$stable_version" ] ||
    die "Auf $BETA_BRANCH steht keine Beta-Version ('$beta_version')"

  log "Beta $beta_version wird Stable $stable_version"
  if [ "$ahead" != "0" ]; then
    git merge --ff-only "refs/heads/$BETA_BRANCH" ||
      die "beta lässt sich nicht fast-forward mergen"
  fi
  set_version "$stable_version"
  update_changelog_heading "$stable_version"
  rollback_copy "$stable_version"
  # Beta is the place where the tests run: a stable release only ships the
  # tested beta state. --checks repeats the full suite here as well.
  if [ "$checks" = "1" ]; then
    run_checks
  else
    log "Keine erneuten Tests (Beta wurde getestet); --checks erzwingt sie"
  fi

  git add -A
  # The rollback copy is part of the commit (nothing left to be dirty).
  git commit -m "${message:-$stable_version}"
  git tag "$stable_version"
  git tag -f stable
  # Explicit refspecs: a tag and a branch may share the name "stable".
  git push origin "refs/heads/$STABLE_BRANCH:refs/heads/$STABLE_BRANCH"
  git push origin "refs/tags/$stable_version:refs/tags/$stable_version"
  git push -f origin "refs/tags/stable:refs/tags/stable"
  gh release create "$stable_version" --title "$stable_version" \
    --notes "$(release_notes "")"
  green "Stable $stable_version veröffentlicht"
}

# ----------------------------------------------------------------- check ---
check() {
  fetch_all
  log "Branch : $(current_branch)"
  log "lokal  : $(tr -d '[:space:]' < "$VERSION_FILE")"
  log "beta   : $(git show "origin/$BETA_BRANCH:$VERSION_FILE" 2>/dev/null | tr -d '[:space:]' || echo '-')"
  log "stable : $(git show "origin/$STABLE_BRANCH:$VERSION_FILE" 2>/dev/null | tr -d '[:space:]' || echo '-')"
  log "Tags   : $(git tag --sort=-version:refname | head -5 | tr '\n' ' ')"
  log "Hinweis: HACS liest die Version aus $MANIFEST (muss zu $VERSION_FILE passen)"
}

case "${1:-}" in
  beta) shift; release_beta "$@" ;;
  stable) shift; release_stable "$@" ;;
  check) check ;;
  *) sed -n '1,15p' "$0" >&2; exit 1 ;;
esac
