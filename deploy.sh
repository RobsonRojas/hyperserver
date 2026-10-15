#!/bin/bash
set -e

TARGET_DIR="${1:-/tmp/superserver_deploy}"
echo "Starting deployment process to $TARGET_DIR..."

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

echo "Deployment completed successfully!"
