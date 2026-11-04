# Superserver edge host, multi-stage (openspec: productionize-runtime-p1, group 6).
# Build stage compiles the edge host and the brotli helper; the runtime stage carries only
# the binary, the engine, the panel, migrations and seeds, as a non-root user under tini.
# Base images are pinned by tag; pin them by digest before a production release.

# ---- build ----------------------------------------------------------------------------------
FROM ubuntu:24.04 AS build
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends g++ cmake make libssl-dev libcrypt-dev libbrotli-dev zlib1g-dev libpq-dev \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY edge-host ./edge-host
RUN cd edge-host \
 && cmake -DCMAKE_BUILD_TYPE=Release -DEDGE_BUILD_TESTS=OFF . \
 && make -j"$(nproc)" edge_host brotli_compress

# ---- runtime --------------------------------------------------------------------------------
FROM ubuntu:24.04 AS runtime
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      tini curl ca-certificates libssl3t64 libcrypt1 libbrotli1 libpq5 postgresql-client python3 python3-jsonschema python3-requests \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system --gid 10001 superserver \
 && useradd --system --uid 10001 --gid superserver --home-dir /data --shell /usr/sbin/nologin superserver

# The binary finds the engine, the panel, the migrations and the seeds relative to its own path.
COPY --from=build /src/edge-host/edge_host /app/edge-host/edge_host
COPY --from=build /src/edge-host/brotli_compress /app/edge-host/brotli_compress
COPY edge-host/migrations /app/edge-host/migrations
COPY edge-host/seeds /app/edge-host/seeds
COPY ai-landing-engine /app/ai-landing-engine
COPY admin-panel /app/admin-panel
# Postgres deployment tooling: schema initialisation, verification and rollback (openspec: plan-scale-out).
COPY ops/pg_migrate.py ops/pg_init.sh /app/ops/
# Generated sites, locks and previews live in the output volume, not in the image.
RUN rm -rf /app/ai-landing-engine/output /app/ai-landing-engine/__pycache__ \
 && mkdir -p /app/ai-landing-engine/output /data \
 && chown -R superserver:superserver /app/ai-landing-engine/output /data

ENV EDGE_PORT=8080 \
    EDGE_BIND=0.0.0.0
EXPOSE 8080
VOLUME ["/data", "/app/ai-landing-engine/output"]
WORKDIR /data
USER superserver

HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=3 \
  CMD curl -fsS "http://127.0.0.1:${EDGE_PORT}/healthz" | grep -q '^ok$' || exit 1

ENTRYPOINT ["/usr/bin/tini", "--", "/app/edge-host/edge_host"]
