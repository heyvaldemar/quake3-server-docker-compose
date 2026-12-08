#!/usr/bin/env bash
# README.md and scripts/verify-release.sh must give the same commands.
#
# The release workflow runs scripts/verify-release.sh on a fresh runner, and
# that run is the proof that the commands in README.md work. It proves it only
# while the two say the same, so every cosign, slsa-verifier and grype command
# in the script has to appear, character for character, in README.md. A plant
# changes one and shows the check fails.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# The commands in the script, one per line, with the output redirect that keeps
# CI logs short taken off (a reader wants to see the output).
commands() {
  grep -E '^[[:space:]]*(cosign|slsa-verifier|grype) ' "$1" | sed -E 's/^[[:space:]]+//; s/ > \/dev\/null$//'
}

missing=0
while IFS= read -r line; do
  if ! grep -qF -- "$line" "$root/README.md"; then
    echo "README.md does not show: $line"
    missing=1
  fi
done < <(commands "$root/scripts/verify-release.sh")
[ "$missing" = 0 ] || exit 1
echo "README.md shows every command scripts/verify-release.sh runs."

# The plant: one character changed in a command, and the check must notice.
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
# shellcheck disable=SC2016
sed 's/--certificate-oidc-issuer "\$ISSUER"/--certificate-oidc-issuer "$ISSUR"/' "$root/scripts/verify-release.sh" > "$tmp/changed.sh"
caught=0
while IFS= read -r line; do
  grep -qF -- "$line" "$root/README.md" || caught=1
done < <(commands "$tmp/changed.sh")
[ "$caught" = 1 ] || { echo "the check did not notice a changed command"; exit 1; }
echo "A changed command is noticed."
