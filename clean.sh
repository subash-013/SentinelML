#!/usr/bin/env bash
# SentinelML clean: removes installed dependencies, build output and caches so the folder is back to source only.
#
# Deleted: backend/.venv (Python libraries), frontend/node_modules (npm packages), frontend/dist (built UI),
#          Python/test/lint caches (__pycache__, .pytest_cache, .ruff_cache, .mypy_cache) and *.tsbuildinfo.
# Kept:    source code, config.env, data, logs and Docker volumes.
#          Run ./start.sh to reinstall the dependencies.
#
# Usage: ./clean.sh [--yes] [--dry-run] [--images]
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"
ENV_FILE="config.env"
# Folders/files relative to this folder that hold installed or generated dependencies.
TARGETS=(backend/.venv frontend/node_modules frontend/dist)
# Cache folders removed wherever they appear (outside data and dependency folders).
CACHE_NAMES=(__pycache__ .pytest_cache .ruff_cache .mypy_cache .hypothesis)
SKIP_DIRS=(.git data logs demo-setup )

log() { printf '%s [%s] [clean.sh] %s\n' "$(date -Iseconds)" "$1" "${*:2}" >&2; }
fail() { log FATAL "$*"; exit 1; }

usage() {
  cat <<'EOF'
Usage: ./clean.sh [--yes] [--dry-run] [--images]

Removes installed libraries, build output and caches from this folder.
  -y, --yes      do not ask for confirmation
  -n, --dry-run  only list what would be removed
  --images       also stop this folder's Docker stack and remove the images it built (volumes/data are kept)
  -h, --help     show this help
EOF
}

ASSUME_YES=0
DRY_RUN=0
REMOVE_IMAGES=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    -y|--yes) ASSUME_YES=1 ;;
    -n|--dry-run) DRY_RUN=1 ;;
    --images) REMOVE_IMAGES=1 ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; fail "Unknown option: $1" ;;
  esac
  shift
done

# Refuse while a local (non-Docker) process from this folder is still using the dependencies.
for pid in $(pgrep 'python|node|npm|uvicorn|vite' 2>/dev/null || true); do
  [ "$pid" = "$$" ] && continue
  program="$(tr '\0' '\n' 2>/dev/null < "/proc/$pid/cmdline" | head -n 1 || true)"
  [[ "$(basename -- "${program:-x}")" =~ ^(python[0-9.]*|node|npm|npx|uvicorn|vite)$ ]] || continue
  cwd="$(readlink "/proc/$pid/cwd" 2>/dev/null || true)"
  cmd="$(tr '\0' ' ' 2>/dev/null < "/proc/$pid/cmdline" || true)"
  if [[ "$cwd" == "$ROOT_DIR"* || "$cmd" == *"$ROOT_DIR"* ]]; then
    fail "Process $pid is still running from this folder ($cmd). Stop ./start.sh first"
  fi
done

found=()
for target in "${TARGETS[@]}"; do
  [ -e "$target" ] && found+=("$target")
done
prune=()
for dir in "${SKIP_DIRS[@]}" "${TARGETS[@]}"; do prune+=(-path "./$dir" -prune -o); done
names=()
for name in "${CACHE_NAMES[@]}"; do names+=(-name "$name" -o); done
unset 'names[${#names[@]}-1]'
while IFS= read -r -d '' path; do found+=("${path#./}"); done \
  < <(find . "${prune[@]}" -type d \( "${names[@]}" \) -prune -print0)
while IFS= read -r -d '' path; do found+=("${path#./}"); done \
  < <(find . "${prune[@]}" -type f -not -path '*/__pycache__/*' \( -name '*.pyc' -o -name '*.pyo' -o -name '*.tsbuildinfo' \) -print0)

if [ "${#found[@]}" -eq 0 ] && [ "$REMOVE_IMAGES" -eq 0 ]; then
  log INFO "Nothing to clean in $ROOT_DIR"
  exit 0
fi
echo "This removes from $ROOT_DIR:"
for path in "${found[@]}"; do printf '  %-60s %s\n' "$path" "$(du -sh -- "$path" 2>/dev/null | cut -f1)"; done
[ "$REMOVE_IMAGES" -eq 0 ] || echo "  Docker: stop the stack from $ENV_FILE and remove the images it built (volumes kept)"
[ "$DRY_RUN" -eq 0 ] || { log INFO "Dry run; nothing removed"; exit 0; }

if [ "$ASSUME_YES" -eq 0 ]; then
  [ -t 0 ] || fail "Confirmation required; re-run with --yes for non-interactive use"
  read -r -p "Type CLEAN to continue: " answer
  [ "$answer" = "CLEAN" ] || { log INFO "Cancelled"; exit 1; }
fi

failed=0
for path in "${found[@]}"; do
  case "$path" in ""|/*|*..*) fail "Refusing unsafe path: $path" ;; esac
  if rm -rf -- "$path"; then log INFO "Removed $path"; else log ERROR "Could not remove $path"; failed=1; fi
done

if [ "$REMOVE_IMAGES" -eq 1 ]; then
  if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
    [ -f "$ENV_FILE" ] || fail "$ENV_FILE not found; cannot identify the Docker stack"
    log INFO "Stopping the Docker stack and removing its images"
    docker compose --env-file "$ENV_FILE" down --rmi all --remove-orphans --timeout 20 || failed=1
  else
    log WARN "Docker is not available; skipped --images"
  fi
fi

[ "$failed" -eq 0 ] || fail "Some items could not be removed (owned by another user?); remove them with sudo"
log INFO "Clean complete. Run ./start.sh to reinstall the dependencies."
