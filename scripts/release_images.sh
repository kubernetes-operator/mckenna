#!/usr/bin/env bash
# Build the API/web images, push them to the in-house registry and pin the tag for Argo CD.
#   scripts/release_images.sh [tag]        (default tag: current git short sha)
# Pushing writes to an external system: run only after approval. No credentials are handled here
# (registry.local.cloud:5000 is configured in the Docker daemon by the operator).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
REG="${MAKENNA_REGISTRY:-registry.local.cloud:5000/mckenna}"
TAG="${1:-$(git rev-parse --short=12 HEAD)}"
[[ -z "$(git status --porcelain -- backend frontend migrations deploy/docker)" ]] || { echo "uncommitted app changes — commit first" >&2; exit 2; }
docker build -f deploy/docker/api.Dockerfile -t "$REG/api:$TAG" .
docker build -f deploy/docker/web.Dockerfile --build-arg MAKENNA_API_ORIGIN=http://api:8000 -t "$REG/web:$TAG" .
docker push "$REG/api:$TAG"
docker push "$REG/web:$TAG"
sed -i -E "s|^(    newTag: ).*|\1\"$TAG\"|" deploy/k8s/kustomization.yaml
echo "pushed $REG/{api,web}:$TAG and set deploy/k8s/kustomization.yaml newTag — commit + merge to main for Argo CD to sync"
