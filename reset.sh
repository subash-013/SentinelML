#!/usr/bin/env bash
# SentinelML factory reset: permanently deletes ALL SentinelML data so the next ./start.sh begins from a fresh
# install (project IDs start again at 1).
#
# Deleted: projects, API keys, events, labels, batches, alerts, activity, uploads, model versions, retraining
#          requests, sandbox jobs, per-project Slack webhooks, generated secrets (signs everyone out) and logs.
#          Also the MLflow stack's data (registered models, versions, runs, artifacts), so model versions start
#          again at v1; MLflow is restarted empty and recreates its admin user from mlflow.env.
# Kept:    config.env, mlflow.env, source code, Docker images and anything outside these two stacks.
#
# Usage: ./reset.sh [--yes] [--keep-logs] [--keep-mlflow] [--mlflow-dir DIR]
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"
CONFIG_FILE="config.env"

log() { printf '%s [%s] [reset.sh] %s\n' "$(date -Iseconds)" "$1" "${*:2}" >&2; }
fail() { log FATAL "$*"; exit 1; }

usage() {
  cat <<'EOF'
Usage: ./reset.sh [--yes] [--keep-logs] [--keep-mlflow] [--mlflow-dir DIR]

Permanently deletes all SentinelML and MLflow data and returns the system to a fresh install.
  -y, --yes          do not ask for confirmation
  --keep-logs        keep the SentinelML log files
  --keep-mlflow      do not touch MLflow
  --mlflow-dir DIR   MLflow stack folder (default: demo-setup/sentinelml-mlflow)
  -h, --help         show this help
Run ./start.sh afterwards to start the fresh system.
EOF
}

ASSUME_YES=0
KEEP_LOGS=0
KEEP_MLFLOW=0
MLFLOW_DIR="$ROOT_DIR/demo-setup/sentinelml-mlflow"
while [ "$#" -gt 0 ]; do
  case "$1" in
    -y|--yes) ASSUME_YES=1 ;;
    --keep-logs) KEEP_LOGS=1 ;;
    --keep-mlflow) KEEP_MLFLOW=1 ;;
    --mlflow-dir) [ "$#" -ge 2 ] || fail "--mlflow-dir needs a folder"; MLFLOW_DIR="$2"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; fail "Unknown option: $1" ;;
  esac
  shift
done

[ -f "$CONFIG_FILE" ] || fail "$CONFIG_FILE not found in $ROOT_DIR"
set -a
# shellcheck disable=SC1090
source "$CONFIG_FILE"
set +a

STACK_NAME="${SENTINEL_STACK_NAME:?SENTINEL_STACK_NAME is missing in $CONFIG_FILE}"
API_PORT="${SENTINEL_API_PORT:-9902}"

# Resolves a configured directory (relative to the repository) and refuses anything that is not safe to empty.
safe_dir() {
  local configured="$1" resolved
  case "$configured" in /*) resolved="$configured" ;; *) resolved="$ROOT_DIR/$configured" ;; esac
  resolved="$(realpath -m -- "$resolved")"
  case "$resolved" in
    /|"$HOME"|"$ROOT_DIR"|"$ROOT_DIR"/backend*|"$ROOT_DIR"/frontend*|"$ROOT_DIR"/scripts*|"$ROOT_DIR"/docs*|"$ROOT_DIR"/demo-setup*)
      fail "Refusing to delete '$resolved' (from '$configured'); point it at a dedicated data folder in $CONFIG_FILE" ;;
  esac
  printf '%s\n' "$resolved"
}

LOCAL_DIRS=("$(safe_dir "${SENTINEL_DATA_DIR:-data}")" "$(safe_dir "${SENTINEL_DB_DIR:-data/db}")")
[ "$KEEP_LOGS" -eq 1 ] || LOCAL_DIRS+=("$(safe_dir "${SENTINEL_LOG_DIR:-logs}")")

DOCKER_AVAILABLE=0
if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  DOCKER_AVAILABLE=1
fi
VOLUMES=("$STACK_NAME-data")
[ "$KEEP_LOGS" -eq 1 ] || VOLUMES+=("$STACK_NAME-logs")

RESET_MLFLOW=0
if [ "$KEEP_MLFLOW" -eq 0 ]; then
  if [ "$DOCKER_AVAILABLE" -eq 1 ] && [ -f "$MLFLOW_DIR/docker-compose.yml" ] && [ -f "$MLFLOW_DIR/mlflow.env" ]; then
    MLFLOW_DIR="$(realpath -- "$MLFLOW_DIR")"
    RESET_MLFLOW=1
  else
    log WARN "MLflow stack not found at $MLFLOW_DIR (or Docker unavailable); MLflow data will not be reset"
  fi
fi

echo "This permanently deletes ALL SentinelML data for stack '$STACK_NAME':"
echo "  projects, API keys, events, labels, alerts, uploads, model versions, retraining requests, secrets$([ "$KEEP_LOGS" -eq 1 ] || echo ', logs')"
printf '  local folder: %s\n' "${LOCAL_DIRS[@]}"
[ "$DOCKER_AVAILABLE" -eq 0 ] || printf '  docker volume: %s\n' "${VOLUMES[@]}"
[ "$RESET_MLFLOW" -eq 0 ] || echo "  MLflow (all registered models, versions, runs, artifacts): $MLFLOW_DIR"
echo "config.env, mlflow.env, Docker images and other systems are not touched. There is no undo."
if [ "$ASSUME_YES" -ne 1 ]; then
  [ -t 0 ] || fail "Confirmation required; re-run with --yes for non-interactive use"
  read -r -p "Type RESET to continue: " answer
  [ "$answer" = "RESET" ] || { log INFO "Cancelled; nothing was deleted"; exit 1; }
fi

if [ "$DOCKER_AVAILABLE" -eq 1 ]; then
  log INFO "Stopping SentinelML containers"
  # Orphans are leftover containers from older versions of this stack; they still pin the data volume.
  docker compose --env-file "$CONFIG_FILE" down --remove-orphans --timeout 20

  job_containers="$(docker ps -aq --filter "label=sentinelml.stack=$STACK_NAME")"
  if [ -n "$job_containers" ]; then
    log INFO "Removing leftover sandbox job containers"
    # shellcheck disable=SC2086
    docker rm -f $job_containers >/dev/null
  fi

  for volume in "${VOLUMES[@]}"; do
    if docker volume inspect "$volume" >/dev/null 2>&1; then
      log INFO "Removing Docker volume $volume"
      docker volume rm "$volume" >/dev/null
    fi
  done
fi

# A local-mode start.sh keeps the databases open; deleting them underneath it would corrupt the reset.
if (exec 3<>"/dev/tcp/127.0.0.1/$API_PORT") 2>/dev/null; then
  fail "Something is still listening on API port $API_PORT. Stop ./start.sh (Ctrl+C) and run ./reset.sh again"
fi

for directory in "${LOCAL_DIRS[@]}"; do
  if [ -d "$directory" ]; then
    log INFO "Emptying $directory"
    find "$directory" -mindepth 1 -delete
  fi
done

if [ "$RESET_MLFLOW" -eq 1 ]; then
  log INFO "Resetting MLflow: removing its container and data volume"
  (cd "$MLFLOW_DIR" && docker compose --env-file mlflow.env down --volumes --timeout 20)
  log INFO "Starting an empty MLflow server"
  (cd "$MLFLOW_DIR" && docker compose --env-file mlflow.env up -d)
fi

log INFO "SentinelML is reset. Run ./start.sh to start a fresh system; the first new project will be ID 1."
