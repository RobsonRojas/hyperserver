#!/usr/bin/env bash
# Rebuilds the panel's local assets: the Tailwind CSS with only the classes the panel uses, named by content hash, and
# the pinned Vue runtime. Needs node/npm and network once; the results are committed, so deploys need neither.
#   admin-panel/build/build.sh          rebuild and update index.html
#   admin-panel/build/build.sh --check  exit 1 when the committed assets are out of date (used by CI)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PANEL="$(cd "$HERE/.." && pwd)"
TAILWIND_VERSION=3.4.17
VUE_VERSION=3.5.13
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT

# Tailwind CLI, pinned.
(cd "$WORK" && npm init -y >/dev/null && npm install --silent "tailwindcss@$TAILWIND_VERSION" >/dev/null)
(cd "$HERE" && "$WORK/node_modules/.bin/tailwindcss" -c tailwind.config.js -i input.css -o "$WORK/panel.css" --minify >/dev/null 2>&1)
HASH="$(sha256sum "$WORK/panel.css" | cut -c1-8)"
CSS="panel.$HASH.css"

# Vue runtime with the template compiler (the panel's template lives in the page), pinned.
(cd "$WORK" && npm pack --silent "vue@$VUE_VERSION" >/dev/null && tar xzf "vue-$VUE_VERSION.tgz")
VUE="vue-$VUE_VERSION.global.prod.js"

if [ "${1:-}" = "--check" ]; then
  [ -f "$PANEL/vendor/$CSS" ] && grep -q "/admin/vendor/$CSS" "$PANEL/index.html" && cmp -s "$WORK/package/dist/vue.global.prod.js" "$PANEL/vendor/$VUE" \
    && grep -q "/admin/vendor/$VUE" "$PANEL/index.html" && { echo "panel assets are up to date"; exit 0; }
  echo "panel assets are out of date: run admin-panel/build/build.sh and commit" >&2; exit 1
fi

find "$PANEL/vendor" -maxdepth 1 -name 'panel.*.css' -delete
cp "$WORK/panel.css" "$PANEL/vendor/$CSS"
cp "$WORK/package/dist/vue.global.prod.js" "$PANEL/vendor/$VUE"
python3 - "$PANEL/index.html" "$CSS" "$VUE" <<'PY'
import re, sys
path, css, vue = sys.argv[1:4]
page = open(path, encoding="utf-8").read()
page = re.sub(r'<link rel="stylesheet" href="/admin/vendor/panel\.[0-9a-f]+\.css">', f'<link rel="stylesheet" href="/admin/vendor/{css}">', page)
page = re.sub(r'<script src="/admin/vendor/vue-[0-9.]+\.global\.prod\.js"></script>', f'<script src="/admin/vendor/{vue}"></script>', page)
open(path, "w", encoding="utf-8").write(page)
PY
echo "built vendor/$CSS and vendor/$VUE"
