# syntax=docker/dockerfile:1
FROM oven/bun@sha256:3aa040e5445efa09d75bb428a64ba50db13e2b3ac9b6b0c7f145615f62b2ee18 AS builder
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
WORKDIR /app

# VERT source and package resolution are immutable; no upstream default branch.
ADD https://codeload.github.com/VERT-sh/VERT/tar.gz/5f014fb6fc9fadf17ac226741dd25058a6092c96 /tmp/vert.tar.gz
RUN echo '0483b9b0e3c724201c7ae65befccfc820ab71e3e6082986e7042131c9359f24e  /tmp/vert.tar.gz' | sha256sum -c - \
    && tar -xzf /tmp/vert.tar.gz --strip-components=1 -C /app \
    && rm /tmp/vert.tar.gz

ENV SOURCE_COMMIT=5f014fb6fc9fadf17ac226741dd25058a6092c96 \
    PUB_ENV=production \
    PUB_HOSTNAME=convert.lab.bingo \
    PUB_DISABLE_ALL_EXTERNAL_REQUESTS=true \
    PUB_PLAUSIBLE_URL="" \
    PUB_VERTD_URL="" \
    PUB_DONATION_URL="" \
    PUB_STRIPE_KEY="" \
    PUB_DISABLE_FAILURE_BLOCKS=false
COPY customize.mjs Dockerfile Caddyfile VERSION /app/labops-build/
RUN bun /app/labops-build/customize.mjs \
    && tar -czf /tmp/converter-source.tar.gz -C /app . \
    && bun install --frozen-lockfile && bun run build \
    && cp /tmp/converter-source.tar.gz "build/source-$(cat labops-build/VERSION).tar.gz"

FROM caddy:2.11.7-alpine@sha256:e70b164da81ef698b3ad19af799ea6086ce6d9e48ed4079eb9fe26f6fbf14ee5
# Drop the upstream binary's privileged-port file capability at image build time.
RUN cp /usr/bin/caddy /usr/local/bin/caddy-unprivileged
COPY Caddyfile /etc/caddy/Caddyfile
COPY --from=builder /app/build /srv
COPY --from=builder /app/LICENSE /srv/LICENSE.txt
COPY --from=builder /tmp/converter-source.tar.gz /srv/source.tar.gz
USER 1000:1000
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD wget -q --spider http://127.0.0.1:8080/healthz || exit 1
ENTRYPOINT ["/usr/local/bin/caddy-unprivileged"]
CMD ["run", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"]
