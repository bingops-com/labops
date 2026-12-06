#!/usr/bin/env bash
set -euo pipefail

candidate=${1:?image required}
container_id=$(docker run --detach --read-only --user 1000:1000 \
  --cap-drop ALL --security-opt no-new-privileges --network none \
  --tmpfs /tmp:rw,noexec,nosuid,size=32m \
  --tmpfs /data:rw,noexec,nosuid,size=8m \
  --tmpfs /config:rw,noexec,nosuid,size=8m "$candidate")
trap 'docker rm --force "$container_id" >/dev/null' EXIT
for _ in {1..15}; do
  if docker exec "$container_id" wget -qO- http://127.0.0.1:8080/healthz | grep -qx ok; then
    break
  fi
  sleep 1
done
docker exec "$container_id" wget -qO- http://127.0.0.1:8080/healthz | grep -qx ok
docker exec "$container_id" wget -qO- http://127.0.0.1:8080/ | grep -qi '<!doctype html>'
docker exec "$container_id" wget -qO- http://127.0.0.1:8080/LICENSE.txt | grep -q 'GNU AFFERO GENERAL PUBLIC LICENSE'
docker exec "$container_id" wget -SO /dev/null http://127.0.0.1:8080/ 2>&1 | grep -qi 'Cross-Origin-Embedder-Policy: credentialless'
