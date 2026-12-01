#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -f mlflow.env ]; then
  echo "Copy mlflow.env.example to mlflow.env and configure the credentials and secret." >&2
  exit 1
fi
exec docker compose --env-file mlflow.env up --build --force-recreate
