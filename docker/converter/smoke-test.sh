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
  if docker exec "$container_id" wget -qO- http://127.0.0.1:8080/healthz | grep -x ok >/dev/null; then
    break
  fi
  sleep 1
done
docker exec "$container_id" wget -qO- http://127.0.0.1:8080/healthz | grep -x ok >/dev/null
# Consume each response fully: grep -q can SIGPIPE docker exec under pipefail.
docker exec "$container_id" wget -qO- http://127.0.0.1:8080/ | grep -i '<!doctype html>' >/dev/null
docker exec "$container_id" wget -qO- http://127.0.0.1:8080/LICENSE.txt | grep 'GNU AFFERO GENERAL PUBLIC LICENSE' >/dev/null
docker exec "$container_id" wget -SO /dev/null http://127.0.0.1:8080/ 2>&1 | grep -i 'Cross-Origin-Embedder-Policy: credentialless' >/dev/null
docker exec "$container_id" tar -xOf /srv/source.tar.gz ./src/routes/+layout.svelte | grep 'if (!DISABLE_ALL_EXTERNAL_REQUESTS) useVertdSizeLimit();' >/dev/null
