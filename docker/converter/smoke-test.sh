#!/usr/bin/env bash
set -euo pipefail

candidate=${1:?image required}
container_id=$(docker run --detach --read-only --user 1000:1000 \
  --cap-drop ALL --security-opt no-new-privileges --network none \
  --tmpfs /tmp:rw,noexec,nosuid,size=32m \
  --tmpfs /data:rw,noexec,nosuid,size=8m \
  --tmpfs /config:rw,noexec,nosuid,size=8m "$candidate")
browser_container=""
browser_tools=""
cleanup() {
  docker rm --force "$container_id" >/dev/null
  if [[ -n "$browser_container" ]]; then docker rm --force "$browser_container" >/dev/null; fi
  if [[ -n "$browser_tools" ]]; then rm -rf "$browser_tools"; fi
}
trap cleanup EXIT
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

if [[ ${CONVERTER_BROWSER_TEST:-false} == true ]]; then
  # CI's existing Chrome runs the real bundled WASM; no browser binary download.
  browser_tools=$(mktemp -d)
  npm install --prefix "$browser_tools" --no-save --no-audit --no-fund playwright@1.56.1
  browser_container=$(docker run --detach --read-only --user 1000:1000 \
    --cap-drop ALL --security-opt no-new-privileges \
    --publish 127.0.0.1:18080:8080 \
    --tmpfs /tmp:rw,noexec,nosuid,size=32m \
    --tmpfs /data:rw,noexec,nosuid,size=8m \
    --tmpfs /config:rw,noexec,nosuid,size=8m "$candidate")
  export CONVERTER_URL=http://127.0.0.1:18080
  export PLAYWRIGHT_MODULE="$browser_tools/node_modules/playwright"
  export CHROMIUM_PATH
  CHROMIUM_PATH=$(command -v google-chrome || command -v chromium)
  node docker/converter/browser-smoke.cjs
fi
