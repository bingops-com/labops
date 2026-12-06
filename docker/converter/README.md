# VERT browser converter image

The existing Build and Push workflow builds `ghcr.io/bingops-com/converter`.
It uses the exact VERT commit and verified source archive in the Dockerfile,
upstream's frozen Bun lockfile and digest-pinned builder/runtime images.
`VERSION` publishes a release tag; deployment must select the published digest.
Pull requests build and run the hardened runtime smoke check without publishing.
The master build publishes only after that smoke check succeeds.
CI also runs Playwright 1.56.1 against the image using the runner's installed
Chrome: real PNG/JPEG, Markdown/DOCX and WAV/FLAC conversions must succeed with
no external requests, upload requests, CSP violations or uncaught page errors.
The known caught Markdown image-thumbnail diagnostic is excluded explicitly;
conversion/engine errors still fail the check.
Set `CONVERTER_BROWSER_TEST=true` when invoking the smoke script locally to run
the same check (requires npm and an installed Chrome/Chromium). The plain smoke
check requires Docker only.

External requests are disabled at **build time**, including the official video
daemon, analytics and payments. Browser conversions, including supported local
video codecs, remain available. No server conversion daemon is deployed.
The same-origin Content Security Policy additionally blocks external requests.
Do not substitute the upstream image: its options are baked in and enable
external services. Pod environment variables cannot change this configuration.

The runtime serves static files as UID 1000 on port 8080, without capabilities,
a writable root or application credentials. COOP/COEP enable browser isolation
for threaded WebAssembly. libvips' Emscripten glue also requires JavaScript
`unsafe-eval`; external connections remain blocked. `/healthz` returns `ok`.
The upstream AGPL licence is served at `/LICENSE.txt`; upstream source is the
[VERT commit](https://github.com/VERT-sh/VERT/tree/5f014fb6fc9fadf17ac226741dd25058a6092c96).
`customize.mjs` adds the missing external-request guard to upstream's video
size-limit probe and points the footer's Source code link to a versioned
`/source-<VERSION>.tar.gz` download. The bundle directory is also versioned,
so updates never reuse cached worker CSP headers from an older image. Stable
pages use `no-cache`; hashed bundle assets can remain immutable. No Cloudflare
cache-purge permission or manual cache clear is needed for a new release.
That archive contains the exact modified source, upstream lockfile and LabOps
build inputs, generated before dependencies/build output are added. Both exact
source matches are asserted before the build; an upstream change fails closed.

Rebuild with `docker build -t converter docker/converter`, then run
`bash docker/converter/smoke-test.sh converter`. A registry loss is recoverable
by rebuilding these tracked inputs; upstream source, pinned package tarballs
and public base images must remain obtainable. Keep the published GHCR image
for recovery. There are no new external secrets: publication uses the existing
GitHub Actions package identity. Access recovery belongs to the repository
owner. Update source/archive hashes, frozen dependencies and `VERSION` together
for an application upgrade, then publish before promoting its digest.
