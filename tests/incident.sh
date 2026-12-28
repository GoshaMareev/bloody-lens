#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
case "${1:-}" in ''|--openrouter) ;; *) exit 2;; esac
id=$(docker run -d --network none --name "lens-case-$$" --cpus 0.8 --memory 192m --memory-swap 192m --read-only --cap-drop ALL --security-opt no-new-privileges --user 10001:10001 -v "$PWD/tests/incident_probe.py:/probe.py:ro" python:3.12-slim-trixie python -Bu /probe.py)
cleanup() {
 docker rm -f "$id" >/dev/null
 wait "$bridge" || true
}
LENS_TAIL=100 ./bin/connect bloody-lens "$id" &
bridge=$!
trap cleanup EXIT
docker compose exec -T lens python -u - "$id" "${1:-}" <tests/verify_incident.py
