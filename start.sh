#!/usr/bin/env bash
# SentinelML one-command bootstrap:
#   validate config.env -> install dependencies -> provision database -> build images and assets -> launch
#   (API, sandbox runner and dashboard).
# Every step is logged to the terminal and to the rotating log file configured in config.env.
# Any failure halts the script immediately with a non-zero exit status.
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"
export PYTHONPATH="$ROOT_DIR/backend${PYTHONPATH:+:$PYTHONPATH}"

CONFIG_FILE="config.env"
BACKEND_VENV="backend/.venv"
BACKEND_PYTHON="$BACKEND_VENV/bin/python"
MIN_PYTHON_VERSION="3.10"
MIN_NODE_MAJOR_VERSION=20

# ---------- logging ----------
log() { # log LEVEL message...
  local level="$1"; shift
  if command -v python3 >/dev/null 2>&1; then
    python3 scripts/supervisor.py message "$level" start.sh "$*"
  else
    printf '%s [%s] [start.sh] %s\n' "$(date -Iseconds)" "$level" "$*" >&2
  fi
}

fail() { # fail message...
  log FATAL "$*"
  exit 1
}

report_failed_command() {
  local exit_code="$1" line_number="$2" failed_command="$3"
  log FATAL "Startup aborted: '$failed_command' failed with exit code $exit_code (start.sh line $line_number)"
  exit "$exit_code"
}
trap 'report_failed_command "$?" "$LINENO" "$BASH_COMMAND"' ERR

try_step() { # try_step COMPONENT TITLE COMMAND...  (returns the command's exit status)
  local component="$1" title="$2"; shift 2
  python3 scripts/supervisor.py step "$component" "$title" -- "$@"
}

run_step() { # run_step COMPONENT TITLE COMMAND...  (aborts start.sh when the command fails)
  local title="$2" exit_code=0
  try_step "$@" || exit_code=$?
  if [ "$exit_code" -ne 0 ]; then
    log FATAL "Startup aborted: step '$title' failed with exit code $exit_code"
    exit "$exit_code"
  fi
}

# ---------- runtimes ----------
ensure_python() {
  command -v python3 >/dev/null 2>&1 || fail "Python $MIN_PYTHON_VERSION or newer is required. Install python3 and re-run ./start.sh"
  python3 -c "import sys; sys.exit(0 if sys.version_info >= tuple(map(int, '$MIN_PYTHON_VERSION'.split('.'))) else 1)" \
    || fail "Python $MIN_PYTHON_VERSION or newer is required (found $(python3 --version 2>&1))"
}

ensure_node() {
  command -v node >/dev/null 2>&1 && command -v npm >/dev/null 2>&1 \
    || fail "Node.js $MIN_NODE_MAJOR_VERSION or newer (with npm) is required. Install it from https://nodejs.org and re-run ./start.sh"
  local node_major_version
  node_major_version="$(node -p 'process.versions.node.split(".")[0]')"
  [ "$node_major_version" -ge "$MIN_NODE_MAJOR_VERSION" ] \
    || fail "Node.js $MIN_NODE_MAJOR_VERSION or newer is required (found $(node --version))"
}

docker_is_usable() {
  command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1 && docker info >/dev/null 2>&1
}

resolve_run_mode() {
  case "$SENTINEL_RUN_MODE" in
    docker)
      docker_is_usable || fail "SENTINEL_RUN_MODE=docker but Docker with the Compose plugin is not installed or not running"
      echo docker ;;
    local)
      echo local ;;
    auto)
      if docker_is_usable; then echo docker; else echo local; fi ;;
  esac
}

# ---------- dependency installation ----------
create_backend_virtualenv() {
  [ -x "$BACKEND_PYTHON" ] && return 0
  if try_step setup "Creating Python virtual environment" python3 -m venv "$BACKEND_VENV"; then
    return 0
  fi
  fail "Cannot create a virtual environment; install the python3-venv package and re-run ./start.sh"
}

install_backend_dependencies() {
  local stamp="$BACKEND_VENV/.requirements-installed"
  if [ -f "$stamp" ] && [ ! backend/requirements.txt -nt "$stamp" ]; then
    log INFO "Backend dependencies are up to date"
    return 0
  fi
  run_step backend "Installing backend dependencies" "$BACKEND_PYTHON" -m pip install --disable-pip-version-check -r backend/requirements.txt
  touch "$stamp"
}

install_frontend_dependencies() {
  if [ -d frontend/node_modules ] && [ ! frontend/package-lock.json -nt frontend/node_modules/.package-lock.json ]; then
    log INFO "Frontend dependencies are up to date"
    return 0
  fi
  run_step frontend "Installing frontend dependencies" npm --prefix frontend ci
}

# ---------- lifecycle ----------
[ -f "$CONFIG_FILE" ] || fail "$CONFIG_FILE not found in $ROOT_DIR. It is the single configuration file; restore it and re-run ./start.sh"

ensure_python
log INFO "Step 1/5: validating $CONFIG_FILE"
run_step config "Validating $CONFIG_FILE" python3 -m sentinelml check-config
set -a
# shellcheck disable=SC1090
source "$CONFIG_FILE"
set +a

RUN_MODE="$(resolve_run_mode)"
log INFO "Run mode: $RUN_MODE (SENTINEL_RUN_MODE=$SENTINEL_RUN_MODE)"

log INFO "Step 2/5: installing dependencies"
if [ "$RUN_MODE" = local ]; then
  ensure_node
  create_backend_virtualenv
  install_backend_dependencies
  install_frontend_dependencies
else
  run_step compose "Building Docker images (dependencies are installed inside the images)" \
    docker compose --env-file "$CONFIG_FILE" build
fi

log INFO "Step 3/5: provisioning folders, secrets and databases"
if [ "$RUN_MODE" = local ]; then
  run_step database "Provisioning database" "$BACKEND_PYTHON" -m sentinelml setup
else
  run_step database "Provisioning database" docker compose --env-file "$CONFIG_FILE" run --rm --no-deps backend python -m sentinelml setup
fi

log INFO "Step 4/5: building assets"
if [ "$RUN_MODE" = local ]; then
  run_step frontend "Building frontend" npm --prefix frontend run build
  run_step sandbox "Building the sandbox base image (skipped without Docker)" "$BACKEND_PYTHON" -m sentinelml build-sandbox
else
  log INFO "Frontend assets were built into the Docker image"
  run_step sandbox "Building the sandbox base image" docker compose --env-file "$CONFIG_FILE" run --rm --no-deps \
    -e SENTINEL_SANDBOX_MOUNT_MODE=volume sandbox-runner python -m sentinelml build-sandbox
fi

log INFO "Step 5/5: launching services (press Ctrl+C to stop)"
exec python3 scripts/supervisor.py serve "$RUN_MODE"
