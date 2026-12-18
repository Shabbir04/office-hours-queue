#!/usr/bin/env bash
# Scans the API and web images that Docker Compose built, with Trivy, and fails on any
# high or critical vulnerability that has a fix:
#
#   docker compose build --pull && scripts/scan-images.sh
#
# A finding with no fix yet doesn't fail it, since there's nothing to upgrade to;
# docs/known-issues.md says what those are. Building with --pull gets the fixes the
# base images have, and both Dockerfiles also install the distribution's newer ones.
set -euo pipefail

# Pinned by digest, so a moved tag can't change what runs here.
trivy=aquasec/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36
cache="${TRIVY_CACHE_DIR:-$HOME/.cache/trivy}"
mkdir -p "$cache"

status=0
for image in office-hours-queue-api office-hours-queue-web; do
  echo "== $image"
  docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v "$cache:/root/.cache/trivy" \
    "$trivy" image --quiet --scanners vuln --severity HIGH,CRITICAL --ignore-unfixed \
    --exit-code 1 "$image:latest" || status=1
done
[ "$status" = 0 ] && echo "ok: no high or critical vulnerabilities with a fix"
exit "$status"
