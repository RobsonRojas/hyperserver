#!/usr/bin/env bash
# Publishes pSEO artifacts as numbered releases and switches the daemon between them (openspec: add-pseo-wasm-platform, 6.3).
#   pseo-release.sh publish BUILD_OUT_DIR   verify every artifact, copy to releases/<id>, point `current` at it, reload
#   pseo-release.sh rollback                point `current` at the previous release, reload
#   pseo-release.sh list                    releases, the active one marked
# pseo-hostd runs with --artifacts $PSEO_HOME/current. The switch is one atomic symlink rename, and SIGHUP makes the
# daemon rescan: mapped packs keep serving from the old files until the next request for that tenant sees a new hash.
# Packs are never rewritten in place (a live mapping of a truncated file would fault): releases are new directories.
# PSEO_RELOAD_CMD overrides how the daemon is signalled (default: systemd unit pseo-hostd).
set -euo pipefail
HOME_DIR=${PSEO_HOME:-/var/lib/pseo}
KEEP=${PSEO_KEEP:-5}
RELOAD=${PSEO_RELOAD_CMD:-systemctl kill -s HUP --kill-whom=main pseo-hostd}
mkdir -p "$HOME_DIR/releases"

releases() { ls -1 "$HOME_DIR/releases" | grep -v '\.partial$' | sort; }
active() { if [ -L "$HOME_DIR/current" ]; then basename "$(readlink "$HOME_DIR/current")"; fi; }
switch() {  # release id
  ln -sfn "releases/$1" "$HOME_DIR/current.tmp" && mv -T "$HOME_DIR/current.tmp" "$HOME_DIR/current"
  $RELOAD || echo "warning: could not signal the daemon; run: $RELOAD" >&2
  echo "active release: $1"
}
verify() {  # dir: every .meta.json has a .pack with the recorded sha256 and size
  local dir=$1 n=0 m t want got size
  for m in "$dir"/*.meta.json; do
    [ -e "$m" ] || { echo "no artifacts in $dir" >&2; return 1; }
    t=${m%.meta.json}
    [ -f "$t.pack" ] || { echo "missing $t.pack" >&2; return 1; }
    want=$(jq -r .pack_sha256 "$m"); size=$(jq -r .pack_bytes "$m"); got=$(sha256sum "$t.pack" | cut -d' ' -f1)
    [ "$want" = "$got" ] && [ "$size" = "$(stat -c %s "$t.pack")" ] || { echo "artifact does not match its metadata: $t" >&2; return 1; }
    n=$((n + 1))
  done
  echo "verified $n artifacts"
}

case "${1:-}" in
  publish)
    src=${2:?usage: pseo-release.sh publish BUILD_OUT_DIR}
    verify "$src"
    id=$(date -u +%Y%m%dT%H%M%SZ)
    [ ! -e "$HOME_DIR/releases/$id" ] || { echo "release $id already exists" >&2; exit 1; }
    cp -r "$src" "$HOME_DIR/releases/$id.partial" && mv "$HOME_DIR/releases/$id.partial" "$HOME_DIR/releases/$id"
    verify "$HOME_DIR/releases/$id"
    switch "$id"
    # Keep the newest $KEEP releases (never the active one).
    releases | sort -r | tail -n +$((KEEP + 1)) | while read -r old; do
      [ "$old" = "$(active)" ] || rm -rf "${HOME_DIR:?}/releases/$old"
    done
    ;;
  rollback)
    cur=$(active); [ -n "$cur" ] || { echo "no active release" >&2; exit 1; }
    prev=$(releases | grep -B1 -x "$cur" | head -1)
    [ -n "$prev" ] && [ "$prev" != "$cur" ] || { echo "no earlier release to roll back to" >&2; exit 1; }
    verify "$HOME_DIR/releases/$prev"
    switch "$prev"
    ;;
  list)
    cur=$(active)
    releases | while read -r r; do if [ "$r" = "$cur" ]; then echo "* $r"; else echo "  $r"; fi; done
    ;;
  *) echo "usage: pseo-release.sh publish DIR | rollback | list" >&2; exit 2 ;;
esac
