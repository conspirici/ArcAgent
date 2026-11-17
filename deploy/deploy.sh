#!/usr/bin/env bash
# Rolls the production stack forward to one image release. Run on the VM from
# the repo checkout (the Deploy workflow does this over SSH):
#
#   echo "$REGISTRY_TOKEN" | IMAGE_TAG=<sha> deploy/deploy.sh
#
# The registry token is read from stdin (never argv/env, so it doesn't show
# up in `ps`), used for one `docker login`, and logged out again. Without a
# token on stdin it skips the login (public images, or already logged in).
set -euo pipefail

cd "$(dirname "$0")/.."
: "${IMAGE_TAG:?set IMAGE_TAG (commit SHA or 'main')}"
REGISTRY="${REGISTRY:-ghcr.io}"
REGISTRY_USER="${REGISTRY_USER:-${GITHUB_ACTOR:-deploy}}"
COMPOSE=(docker compose -f compose.prod.yml)
export IMAGE_TAG

if [ ! -t 0 ] && read -r TOKEN && [ -n "$TOKEN" ]; then
  echo "$TOKEN" | docker login "$REGISTRY" -u "$REGISTRY_USER" --password-stdin >/dev/null
  trap 'docker logout "$REGISTRY" >/dev/null 2>&1 || true' EXIT
fi

echo "==> pulling images for $IMAGE_TAG"
"${COMPOSE[@]}" pull --quiet
"${COMPOSE[@]}" build --quiet backup

echo "==> migrating + restarting"
# `migrate` runs first (app services depend on it completing successfully).
"${COMPOSE[@]}" up -d --remove-orphans

echo "==> cleanup"
docker image prune -f --filter "until=168h" >/dev/null
"${COMPOSE[@]}" ps
