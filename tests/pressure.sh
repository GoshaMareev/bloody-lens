#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
id="lens-check-$$"
net="$id-internal"
peer="$id-peer"
docker network create --internal "$net" >/dev/null
cleanup() {
  if [ -n "${probe_id:-}" ]; then docker rm -f "$probe_id" >/dev/null; fi
  if [ -n "${peer_id:-}" ]; then docker rm -f "$peer_id" >/dev/null; fi
  docker network rm "$net" >/dev/null
}
trap cleanup EXIT
launch_bounded_container() {
 docker run -d --network "$net" --network-alias "$2" --name "$1" --cpus="$3" --memory="$4" --memory-swap="$4" --read-only --cap-drop ALL --security-opt no-new-privileges --user 10001:10001 -v "$PWD/tests/pressure.py:/pressure.py:ro" python:3.12-slim-trixie python -B /pressure.py "$2"
}
peer_id=$(launch_bounded_container "$peer" peer 0.4 96m)
probe_id=$(launch_bounded_container "$id" probe 0.80 192m)
echo "$id $probe_id"
for phase in baseline load recovery; do
 case "$phase" in baseline) sleep 40 ;; load) sleep 24 ;; recovery) sleep 32 ;; esac
 docker stats --no-stream --format '{{.Name}} {{.CPUPerc}} {{.MemUsage}} {{.NetIO}}' "$id"
 docker compose exec -T lens python - "$phase" "$probe_id" <tests/verify_pressure.py
done
