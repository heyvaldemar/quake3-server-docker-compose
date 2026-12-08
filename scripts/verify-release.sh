#!/usr/bin/env bash
# Verifies a published release the way README.md tells a user to: the cosign
# signature, the SBOM and VEX attestations, the SLSA provenance, and the
# scanner with and without the VEX.
#
#   scripts/verify-release.sh <image> <image tag> <owner/repo> [<git branch>]
#
# The publish workflow runs it in a job that has nothing but this checkout and
# the tools, no registry login (for Docker Hub) and no secret. Every command
# below that README.md also shows is on a line of its own, written the same
# way; tests/readme-commands.sh fails if the two drift apart.
#
# Needs: docker (buildx), cosign, slsa-verifier, grype, jq, base64.
set -euo pipefail

IMAGE="${1:?usage: verify-release.sh <image> <image tag> <owner/repo> [<git branch>]}"
TAG="${2:?image tag}"
REPO="${3:?owner/repo}"
BRANCH="${4:-main}"

# Every image of this repository is built by the publish workflow on the main
# branch (a push, the weekly rebuild or a hand-started run), so that is the
# identity it signs as, and the branch its provenance names.
ISSUER=https://token.actions.githubusercontent.com
SOURCE="github.com/${REPO}"
ID="https://github.com/${REPO}/.github/workflows/00-publish-docker-image.yml@refs/heads/${BRANCH}"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cd "$work"

step() { printf '\n== %s\n' "$*"; }

step "the digests the tag names"
INDEX="$(docker buildx imagetools inspect "$IMAGE:$TAG" --format '{{.Manifest.Digest}}')"
AMD64="$(docker buildx imagetools inspect "$IMAGE:$TAG" --raw | jq -r '.manifests[] | select(.platform.architecture == "amd64") | .digest')"
ARM64="$(docker buildx imagetools inspect "$IMAGE:$TAG" --raw | jq -r '.manifests[] | select(.platform.architecture == "arm64") | .digest')"
for d in "$INDEX" "$AMD64" "$ARM64"; do
  [[ "$d" =~ ^sha256:[0-9a-f]{64}$ ]] || { echo "not a digest: ${d}" >&2; exit 1; }
done
echo "index ${INDEX}"
echo "amd64 ${AMD64}"
echo "arm64 ${ARM64}"

step "the signature and the attestations: the tag, and each architecture"
cosign verify "$IMAGE:$TAG" --certificate-identity "$ID" --certificate-oidc-issuer "$ISSUER" > /dev/null
for DIGEST in "$AMD64" "$ARM64"; do
  cosign verify "$IMAGE@$DIGEST" --certificate-identity "$ID" --certificate-oidc-issuer "$ISSUER" > /dev/null
  for TYPE in spdxjson cyclonedx openvex; do
    cosign verify-attestation "$IMAGE@$DIGEST" --type "$TYPE" --certificate-identity "$ID" --certificate-oidc-issuer "$ISSUER" > /dev/null
  done
done
cosign verify-attestation "$IMAGE@$INDEX" --type openvex --certificate-identity "$ID" --certificate-oidc-issuer "$ISSUER" > /dev/null

step "the SLSA provenance"
slsa-verifier verify-image "$IMAGE@$INDEX" --source-uri "$SOURCE" --source-branch "$BRANCH"

step "the VEX: every finding the scanner reports has a status"
cosign verify-attestation "$IMAGE@$AMD64" --type openvex --certificate-identity "$ID" --certificate-oidc-issuer "$ISSUER" | jq -r '.payload' | base64 -d | jq '.predicate' > vex.openvex.json
jq -r '.statements | group_by(.status) | map("\(.[0].status): \(length)") | join(", ")' vex.openvex.json
left="$(jq '[.statements[] | select(.status == "under_investigation")] | length' vex.openvex.json)"
[ "$left" = 0 ] || { echo "${left} findings are still under investigation" >&2; exit 1; }
grype "$IMAGE@$AMD64" --vex vex.openvex.json

echo
echo "verified: ${IMAGE}:${TAG} (${INDEX}) from ${BRANCH}"
