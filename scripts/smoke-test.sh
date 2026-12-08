#!/usr/bin/env bash
# Runs an image the way the compose file runs it, and asks it things.
#
#   scripts/smoke-test.sh <image reference> <linux/amd64|linux/arm64>
#
# The publish workflow gives it each architecture's own digest, pulled from the
# registry on a native runner of that architecture, so what is tested is the
# exact image that is signed and then named. It checks, in this order:
#
#   1. the game answers Quake 3's getstatus through the players' WebSocket:
#      Docker's health status, which runs /healthcheck.js, turns healthy
#   2. the web client answers 200 on port 80
#   3. the RCON password is on no command line in the container
#   4. a stop ends the game before Docker's grace period runs out, and not in
#      Docker's SIGKILL (exit 137), the way tests/clean-stop.sh judges it
#
# The RCON password is made here and reaches the container in an env file, never
# on a command line; it is only ever counted, not printed.
set -euo pipefail

REF="${1:?usage: smoke-test.sh <image reference> <linux/amd64|linux/arm64>}"
PLATFORM="${2:?usage: smoke-test.sh <image reference> <linux/amd64|linux/arm64>}"
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
name="q3-smoke-$$"
work="$(mktemp -d)"

cleanup() {
  docker rm -f "$name" > /dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT

umask 077
pw="$work/pw"
openssl rand -hex 16 | tr -d '\n' > "$pw"
{
  printf 'RCON_PASSWORD='
  cat "$pw"
  printf '\nSERVER=127.0.0.1\nTINI_KILL_PROCESS_GROUP=1\n'
} > "$work/env"
umask 022

# The compose file's settings: Docker's init as process 1, no new privileges, the
# repository's server.cfg mounted read-only beside the file the server reads.
docker run -d --init --name "$name" --platform "$PLATFORM" --env-file "$work/env" \
  --security-opt no-new-privileges:true --memory 512m \
  -v "${root}/server.cfg:/quakejs/base/baseq3/server.cfg.template:ro" \
  -p 127.0.0.1::80 "$REF" > /dev/null

echo "== the game answers getstatus (Docker's health status, from /healthcheck.js)"
status=none
for _ in $(seq 1 60); do
  status="$(docker inspect -f '{{.State.Health.Status}}' "$name")"
  [ "$status" = healthy ] && break
  [ "$(docker inspect -f '{{.State.Running}}' "$name")" = true ] || { echo "the container stopped before it was healthy" >&2; docker logs --tail 40 "$name" >&2; exit 1; }
  sleep 5
done
echo "health: ${status}"
[ "$status" = healthy ] || { echo "never healthy" >&2; docker inspect -f '{{json .State.Health.Log}}' "$name" | tail -c 600 >&2; exit 1; }
docker exec "$name" node /healthcheck.js

echo "== the web client answers 200"
port="$(docker port "$name" 80/tcp | head -n 1 | sed 's/.*://')"
code=000
for _ in $(seq 1 12); do
  code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:${port}/" || true)"
  [ "$code" = 200 ] && break
  sleep 5
done
echo "GET /: ${code}"
[ "$code" = 200 ] || exit 1

echo "== the RCON password is on no command line in the container"
# shellcheck disable=SC2016  # expanded by the container's shell
seen="$(docker exec "$name" sh -c 'for f in /proc/[0-9]*/cmdline; do tr "\000" " " < "$f" 2>/dev/null; echo; done' | grep -cF -f "$pw" || true)"
echo "command lines carrying it: ${seen}"
[ "$seen" = 0 ] || exit 1

echo "== a stop ends the game, and does not need Docker's SIGKILL"
start="$(date +%s)"
docker stop --time 10 "$name" > /dev/null
took=$(($(date +%s) - start))
code="$(docker inspect -f '{{.State.ExitCode}}' "$name")"
echo "stopped in ${took}s of a 10s grace period, exit ${code}"
[ "$code" != 137 ] || { echo "Docker's SIGKILL ended it" >&2; exit 1; }
[ "$took" -lt 10 ] || { echo "the stop used the whole grace period" >&2; exit 1; }

echo "smoke test passed: ${REF} (${PLATFORM})"
