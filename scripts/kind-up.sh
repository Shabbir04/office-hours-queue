#!/usr/bin/env bash
# Runs the whole app on a local Kubernetes cluster (kind), from the same images Docker
# Compose builds, with the Helm chart in charts/office-hours-queue:
#
#   scripts/kind-up.sh          # then open http://localhost:8088
#   kind delete cluster --name ohq
#
# It makes the cluster if needed, installs Traefik as the ingress controller, builds and
# loads the images, and installs the chart with Mailpit for sign-in emails. Run it again
# after a change: rebuilt images get new tags, so their pods are replaced.
set -euo pipefail
cd "$(dirname "$0")/.."

CLUSTER="${CLUSTER:-ohq}"
NAMESPACE="${NAMESPACE:-ohq}"
TRAEFIK_CHART_VERSION=43.3.1

say() { echo "== $*"; }

if ! grep --quiet --line-regexp "$CLUSTER" <<<"$(kind get clusters 2>/dev/null)"; then
  say "Making the kind cluster $CLUSTER"
  kind create cluster --name "$CLUSTER" --config k8s/kind.yaml --wait 120s
fi
kubectl config use-context "kind-$CLUSTER" >/dev/null

say "Installing Traefik"
helm upgrade --install traefik traefik --repo https://traefik.github.io/charts \
  --version "$TRAEFIK_CHART_VERSION" --namespace traefik --create-namespace \
  --values k8s/traefik-values.yaml --wait --timeout 3m >/dev/null

say "Building the images"
# Compose needs a value here to read compose.yaml; building doesn't use it.
POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-only-for-building}" docker compose build --quiet api web
# Tag each image by its content, so a rebuilt image gets a new tag and new pods.
tag_of() { docker image inspect --format '{{.Id}}' "$1" | cut -d: -f2 | cut -c1-12; }
api_tag="$(tag_of office-hours-queue-api)"
web_tag="$(tag_of office-hours-queue-web)"
docker tag office-hours-queue-api "office-hours-queue-api:$api_tag"
docker tag office-hours-queue-web "office-hours-queue-web:$web_tag"
kind load docker-image --name "$CLUSTER" \
  "office-hours-queue-api:$api_tag" "office-hours-queue-web:$web_tag" >/dev/null

say "Installing the chart"
helm upgrade --install ohq charts/office-hours-queue --namespace "$NAMESPACE" --create-namespace \
  --set mailpit.enabled=true \
  --set images.api.tag="$api_tag" --set images.web.tag="$web_tag" \
  --wait --timeout 5m

say "Ready at http://localhost:8088"
kubectl get pods --namespace "$NAMESPACE"
