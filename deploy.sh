#!/bin/bash
set -e

TARGET_DIR="${1:-/tmp/superserver_deploy}"
echo "Starting deployment process to $TARGET_DIR..."

missing_postgresql_development_files() {
    echo "Error: PostgreSQL client development files (libpq headers and library) are required." >&2
    echo "Install libpq-dev (Debian/Ubuntu) or postgresql-devel (Fedora/RHEL), or the equivalent package for your distribution." >&2
    exit 1
}

if ! command -v pg_config >/dev/null 2>&1; then
    missing_postgresql_development_files
fi

if ! PG_INCLUDEDIR="$(pg_config --includedir)" || ! PG_LIBDIR="$(pg_config --libdir)"; then
    missing_postgresql_development_files
fi

if [[ ! -f "$PG_INCLUDEDIR/libpq-fe.h" || ( ! -f "$PG_LIBDIR/libpq.so" && ! -f "$PG_LIBDIR/libpq.a" ) ]]; then
    missing_postgresql_development_files
fi

DEPLOY_DIR="/tmp/deploy_$(date +%s)"

# Create deployment directory
mkdir -p "$DEPLOY_DIR"

# 1.2 Compilar Edge Host
echo "Compiling Edge Host in Release mode..."
cd edge-host
cmake -DCMAKE_BUILD_TYPE=Release .
make
cd ..

# 1.4 Copiar arquivos AI Landing Engine
echo "Preparing AI Landing Engine files..."
mkdir -p "$DEPLOY_DIR/ai-landing-engine"
cp -r ai-landing-engine/* "$DEPLOY_DIR/ai-landing-engine/"

# Preparar binário
echo "Preparing Edge Host binary..."
mkdir -p "$DEPLOY_DIR/edge-host"
cp edge-host/edge_host "$DEPLOY_DIR/edge-host/"

# Migrações, seeds e painel de administração (resolvidos junto ao binário)
echo "Copying migrations, seeds and admin panel..."
cp -r edge-host/migrations "$DEPLOY_DIR/edge-host/migrations"
cp -r edge-host/seeds "$DEPLOY_DIR/edge-host/seeds"
cp -r admin-panel "$DEPLOY_DIR/admin-panel"

# Configurar diretório de destino se não existir
mkdir -p "$TARGET_DIR"

# 1.3 Troca atômica e restart
echo "Performing atomic swap..."
rm -rf "$TARGET_DIR/next"
cp -r "$DEPLOY_DIR" "$TARGET_DIR/next"

# Atomic symlink swap
ln -sfn "$TARGET_DIR/next" "$TARGET_DIR/current_tmp"
mv -Tf "$TARGET_DIR/current_tmp" "$TARGET_DIR/current"

echo "Restarting Edge Host Master..."
if pgrep -f "edge_host" > /dev/null; then
    echo "Found running edge_host, sending restart signal (or killing to let supervisor restart)..."
    pkill -f "edge_host" || true
else
    echo "No edge_host running. You may start it from $TARGET_DIR/current/edge-host/edge_host"
fi

# ---------------------------------------------------------------------------
# Publish generated tenant sites through the signed deploy webhook.
#
# The platform tree above is placed directly because it is not a tenant
# release. Tenant sites must go through the authenticated webhook so the host
# verifies the HMAC signature/timestamp, extracts into a staging directory and
# atomically swaps output/<domain>, instead of copying files into place.
#
# Set the following to publish as part of this run:
#   DEPLOY_SECRET    shared secret the edge host expects (required to enable)
#   EDGE_DEPLOY_URL  webhook URL (default http://127.0.0.1:8080/deploy)
#   PUBLISH_DOMAINS  space separated output/<domain> directories to publish
# ---------------------------------------------------------------------------
if [[ -n "${DEPLOY_SECRET:-}" && -n "${PUBLISH_DOMAINS:-}" ]]; then
    echo "Publishing sites via the signed deploy CLI..."
    for DOMAIN in $PUBLISH_DOMAINS; do
        python3 ai-landing-engine/deploy.py \
            --site-dir "ai-landing-engine/output/$DOMAIN" \
            --domain "$DOMAIN" \
            ${EDGE_DEPLOY_URL:+--url "$EDGE_DEPLOY_URL"}
    done
else
    echo "Skipping signed site publish (set DEPLOY_SECRET and PUBLISH_DOMAINS to enable)."
fi

echo "Deployment completed successfully!"
