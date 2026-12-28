#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
# Only test-owned volumes, including on concurrent local runs.
export COMPOSE_PROJECT_NAME="lens-test-$(date +%s)-$$" LENS_PORT=0
trap 'docker compose down --volumes' EXIT
docker compose up -d --wait --build lens
docker compose exec -T lens python - < tests/integration.py
