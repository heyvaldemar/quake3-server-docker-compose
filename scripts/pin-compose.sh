#!/usr/bin/env bash
# Points the compose file and .env.example at one published build.
#
#   scripts/pin-compose.sh <tag> <sha256:digest>
#
# The compose file carries the image this repository tested as
# `heyvaldemar/quake3-server:<tag>@<digest>` in its x-images block, and
# .env.example repeats the tag in a comment; conformance reports the two
# disagreeing, so they move together. <tag> is the commit the build came from.
# Exit status 0 when both files say what was asked, and nothing is left half
# changed otherwise.
set -euo pipefail

tag="${1:?usage: pin-compose.sh <tag> <sha256:digest>}"
digest="${2:?usage: pin-compose.sh <tag> <sha256:digest>}"
[[ "$tag" =~ ^[0-9a-f]{40}$ ]] || { echo "pin-compose: ${tag} is not a commit" >&2; exit 1; }
[[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]] || { echo "pin-compose: ${digest} is not an image digest" >&2; exit 1; }
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
compose="${root}/quake3-server-docker-compose.yml"
env_example="${root}/.env.example"
new="${tag}@${digest}"

tmp_compose="$(mktemp)"
tmp_env="$(mktemp)"
trap 'rm -f "$tmp_compose" "$tmp_env"' EXIT
sed -E "s|[0-9a-f]{40}@sha256:[0-9a-f]{64}|${new}|" "$compose" > "$tmp_compose"
grep -q "$new" "$tmp_compose" || { echo "pin-compose: pin pattern not found in the compose file" >&2; exit 1; }
# The commented default in .env.example names the same build.
sed -E "s|^(# *QUAKE3_SERVER_IMAGE_VERSION=)[0-9a-f]{40}\$|\1${tag}|" "$env_example" > "$tmp_env"
grep -q "^# *QUAKE3_SERVER_IMAGE_VERSION=${tag}\$" "$tmp_env" || { echo "pin-compose: the .env.example default was not moved" >&2; exit 1; }
cat "$tmp_compose" > "$compose"
cat "$tmp_env" > "$env_example"
echo "pinned ${new}"
