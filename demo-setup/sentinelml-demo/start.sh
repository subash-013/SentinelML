#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -f demo.env ]; then
  echo "Copy demo.env.example to demo.env and configure the required credentials and token." >&2
  exit 1
fi
case "${1:-}" in
  setup) exec docker compose --env-file demo.env up --build --force-recreate --no-deps --exit-code-from setup setup ;;
  model-service|traffic) exec docker compose --env-file demo.env up --build --force-recreate --no-deps "$1" ;;
  *) echo "Usage: ./start.sh {setup|model-service|traffic}" >&2; exit 2 ;;
esac
