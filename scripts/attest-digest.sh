#!/usr/bin/env bash
# Attaches one predicate to one pushed image digest as a cosign attestation:
# the SBOM in SPDX or CycloneDX, or the VEX in OpenVEX.
#
#   IMAGE=heyvaldemar/llama-server DIGEST=sha256:<hex> TYPE=spdxjson|cyclonedx|openvex \
#     PREDICATE=<file> scripts/attest-digest.sh
#
# Keyless, like scripts/sign-digest.sh: Sigstore issues a certificate for this
# run's GitHub Actions identity and records the attestation in Rekor. The
# attestation is stored beside the image as sha256-<hex>.att, which is how
# `cosign verify-attestation` finds it. A failed attempt is tried again 30 and
# then 90 seconds later: Fulcio, Rekor and the registry each answer 5xx for a
# minute now and then (Rekor did, on 2 November 2026, for another repository
# of this fleet).
set -euo pipefail

: "${IMAGE:?IMAGE is the repository the digest was pushed to}"
: "${DIGEST:?DIGEST is the digest to attest}"
: "${TYPE:?TYPE is spdxjson, cyclonedx or openvex}"
: "${PREDICATE:?PREDICATE is the file to attach}"
if ! [[ "$DIGEST" =~ ^sha256:[0-9a-f]{64}$ ]]; then
  echo "::error::not an image digest: ${DIGEST}"
  exit 1
fi
case "$TYPE" in
  spdxjson | cyclonedx | openvex) ;;
  *)
    echo "::error::unknown attestation type: ${TYPE}"
    exit 1
    ;;
esac
[ -s "$PREDICATE" ] || { echo "::error::${PREDICATE} is missing or empty"; exit 1; }

ref="${IMAGE}@${DIGEST}"
for pause in 30 90 last; do
  if cosign attest --yes --type "$TYPE" --predicate "$PREDICATE" "$ref"; then
    echo "attested ${ref} (${TYPE})"
    exit 0
  fi
  [ "$pause" = last ] && break
  echo "::warning::cosign could not attest ${ref} (${TYPE}); trying again in ${pause} seconds"
  sleep "$pause"
done
echo "::error::cosign could not attest ${ref} (${TYPE}) in three attempts"
exit 1
