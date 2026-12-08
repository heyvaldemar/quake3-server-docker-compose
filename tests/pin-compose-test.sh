#!/usr/bin/env bash
# scripts/pin-compose.sh moves the compose pin and .env.example together, and
# refuses what it cannot move; each case below is the failure it exists for.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

sha="$(printf 'b%.0s' $(seq 1 40))"
digest="sha256:$(printf 'c%.0s' $(seq 1 64))"

fixture() { # fixture <dir>
  mkdir -p "$1/scripts"
  cp "$root/scripts/pin-compose.sh" "$1/scripts/"
  cp "$root/quake3-server-docker-compose.yml" "$root/.env.example" "$1/"
}

# 1. A pin is moved in both files, and the pin line carries the new build.
fixture "$work/ok"
"$work/ok/scripts/pin-compose.sh" "$sha" "$digest" > /dev/null
grep -q "${sha}@${digest}" "$work/ok/quake3-server-docker-compose.yml" || fail "the compose file was not moved"
grep -q "^# *QUAKE3_SERVER_IMAGE_VERSION=${sha}\$" "$work/ok/.env.example" || fail ".env.example was not moved"
echo "ok: a pin moves in both files"

# 2. Pinning the same build again changes nothing.
cp "$work/ok/quake3-server-docker-compose.yml" "$work/again.yml"
"$work/ok/scripts/pin-compose.sh" "$sha" "$digest" > /dev/null
cmp -s "$work/again.yml" "$work/ok/quake3-server-docker-compose.yml" || fail "a second run changed the file"
echo "ok: the same pin twice is a no-op"

# 3. A compose file without a pin is refused and nothing is half changed.
fixture "$work/nopin"
sed -E 's/[0-9a-f]{40}@sha256:[0-9a-f]{64}/latest/' "$work/nopin/quake3-server-docker-compose.yml" > "$work/nopin.yml"
cp "$work/nopin.yml" "$work/nopin/quake3-server-docker-compose.yml"
cp "$work/nopin/.env.example" "$work/nopin-env.before"
if "$work/nopin/scripts/pin-compose.sh" "$sha" "$digest" > /dev/null 2>&1; then fail "a compose file with no pin was accepted"; fi
cmp -s "$work/nopin-env.before" "$work/nopin/.env.example" || fail ".env.example was changed although the compose file could not be"
echo "ok: no pin, no change"

# 4. A .env.example whose default is gone is refused before the compose file moves.
fixture "$work/noenv"
sed -E 's/^(# *QUAKE3_SERVER_IMAGE_VERSION=).*/\1latest/' "$work/noenv/.env.example" > "$work/noenv.env"
cp "$work/noenv.env" "$work/noenv/.env.example"
cp "$work/noenv/quake3-server-docker-compose.yml" "$work/noenv.before"
if "$work/noenv/scripts/pin-compose.sh" "$sha" "$digest" > /dev/null 2>&1; then fail "an .env.example with no default was accepted"; fi
cmp -s "$work/noenv.before" "$work/noenv/quake3-server-docker-compose.yml" || fail "the compose file moved although .env.example could not"
echo "ok: the two files move together or not at all"

# 5. A tag that is not a commit, and a digest that is not a digest, are refused.
if "$work/ok/scripts/pin-compose.sh" latest "$digest" > /dev/null 2>&1; then fail "a tag that is not a commit was accepted"; fi
if "$work/ok/scripts/pin-compose.sh" "$sha" sha256:abc > /dev/null 2>&1; then fail "a short digest was accepted"; fi
echo "ok: a tag that is not a commit and a short digest are refused"
