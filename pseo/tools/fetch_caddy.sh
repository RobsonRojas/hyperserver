#!/usr/bin/env bash
# Downloads stock Caddy (same version as ops/caddy/Dockerfile) into pseo/third_party for the edge integration test.
# Verified against the upstream sha512 checksum file. Production uses the image built from ops/caddy (adds the DNS module).
set -euo pipefail
V=2.8.4
ROOT="$(cd "$(dirname "$0")/.." && pwd)/third_party"
mkdir -p "$ROOT/dl" "$ROOT/caddy"
B=https://github.com/caddyserver/caddy/releases/download/v$V
F=caddy_${V}_linux_amd64.tar.gz
[ -f "$ROOT/dl/$F" ] || curl -fsSL --retry 3 -o "$ROOT/dl/$F" "$B/$F"
curl -fsSL --retry 3 -o "$ROOT/dl/caddy_${V}_checksums.txt" "$B/caddy_${V}_checksums.txt"
want=$(grep " $F\$" "$ROOT/dl/caddy_${V}_checksums.txt" | cut -d' ' -f1)
got=$(sha512sum "$ROOT/dl/$F" | cut -d' ' -f1)
[ -n "$want" ] && [ "$want" = "$got" ] || { echo "checksum mismatch for $F" >&2; rm -f "$ROOT/dl/$F"; exit 1; }
[ -x "$ROOT/caddy/caddy" ] || tar -xzf "$ROOT/dl/$F" -C "$ROOT/caddy" caddy
"$ROOT/caddy/caddy" version
