#!/usr/bin/env bash
# Downloads the pinned Wasm toolchain into pseo/third_party (git-ignored). Idempotent.
# Wasmtime: C API (host daemon) + CLI (`wasmtime compile`, AOT). wasi-sdk: clang for wasm32.
# The .cwasm files are only valid for the exact Wasmtime version that compiled them: bump WASMTIME together with the
# host daemon and rebuild every artifact.
set -euo pipefail
WASMTIME=v50.0.1
WASI_SDK=34
# Checksums below were recorded from the first download of these releases (trust on first use), not from upstream.
ROOT="$(cd "$(dirname "$0")/.." && pwd)/third_party"
mkdir -p "$ROOT/dl"
fetch() {  # url file sha256(or empty = record on first download)
  local url=$1 file="$ROOT/dl/$2" want=$3
  [ -f "$file" ] || curl -fsSL --retry 3 -o "$file" "$url"
  local got; got=$(sha256sum "$file" | cut -d' ' -f1)
  if [ -n "$want" ] && [ "$got" != "$want" ]; then echo "checksum mismatch for $2: $got" >&2; rm -f "$file"; exit 1; fi
  echo "$got  $2"
}
WT="https://github.com/bytecodealliance/wasmtime/releases/download/$WASMTIME"
SDK="https://github.com/WebAssembly/wasi-sdk/releases/download/wasi-sdk-$WASI_SDK"
fetch "$WT/wasmtime-$WASMTIME-x86_64-linux-c-api.tar.xz" wasmtime-c-api.tar.xz "${SHA_WT_CAPI:-e2c0c26e1aef52f82f0b9918ad6f34cc30f4b557aee3e261cb127a9462be8f4d}"
fetch "$WT/wasmtime-$WASMTIME-x86_64-linux.tar.xz" wasmtime-cli.tar.xz "${SHA_WT_CLI:-685466455dd42a14774a86c36c8f2e45cbb9bd6d92a850139315df60a75498a5}"
fetch "$SDK/wasi-sdk-$WASI_SDK.0-x86_64-linux.tar.gz" wasi-sdk.tar.gz "${SHA_WASI_SDK:-b761e3a0721dbae9c09a0059e5fdb2bf917d1b4a8a7b430fb3b5aafb0984b2c4}"
[ -d "$ROOT/wasmtime-c-api" ] || { mkdir -p "$ROOT/wasmtime-c-api"; tar -xf "$ROOT/dl/wasmtime-c-api.tar.xz" -C "$ROOT/wasmtime-c-api" --strip-components=1; }
[ -d "$ROOT/wasmtime-cli" ] || { mkdir -p "$ROOT/wasmtime-cli"; tar -xf "$ROOT/dl/wasmtime-cli.tar.xz" -C "$ROOT/wasmtime-cli" --strip-components=1; }
[ -d "$ROOT/wasi-sdk" ] || { mkdir -p "$ROOT/wasi-sdk"; tar -xf "$ROOT/dl/wasi-sdk.tar.gz" -C "$ROOT/wasi-sdk" --strip-components=1; }
"$ROOT/wasmtime-cli/wasmtime" --version
"$ROOT/wasi-sdk/bin/clang" --version | head -1
ls "$ROOT/wasmtime-c-api/lib" | head
