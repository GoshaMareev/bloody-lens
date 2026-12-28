#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
name="lens-probe-$$"
docker compose run --no-deps -T --name "$name" lens python - <tests/probe.py >/dev/null
trap 'docker rm "$name" >/dev/null' EXIT
LENS_TAIL=24 ./bin/connect gateway-probe "$name"
