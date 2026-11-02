#!/bin/bash
# Smoke test for free platform subdomains (openspec: add-host-based-routing, 3.2, 3.3, 3.5).
# Usage: tests/platform_subdomain_smoke.sh <edge_host binary>   (run from the repo root)
set -u
BIN=${1:?path to edge_host binary}
W=$(mktemp -d); trap 'pkill -P $PID 2>/dev/null; kill $PID 2>/dev/null; [ -n "${KEEP:-}" ] || rm -rf "$W"' EXIT
ROOT=$PWD; PORT=${PORT:-18082}; BASE=http://127.0.0.1:$PORT
mkdir -p "$W/edge-host" "$W/ai-landing-engine/output/a-site" "$W/ai-landing-engine/output/b-site"
cp "$BIN" "$W/edge-host/edge_host"
ln -s "$ROOT/edge-host/migrations" "$W/edge-host/migrations"; ln -s "$ROOT/edge-host/seeds" "$W/edge-host/seeds"
ln -s "$ROOT/admin-panel" "$W/admin-panel"
echo "<h1>A</h1>" > "$W/ai-landing-engine/output/a-site/index.html"
(cd "$W/edge-host" && EDGE_PORT=$PORT EDGE_BIND=127.0.0.1 EDGE_DEV_MODE=1 HOST_ROUTING_ENFORCE=true \
  ADMIN_USERNAME=root ADMIN_PASSWORD='x12345678Aa!' exec ./edge_host >"$W/log" 2>&1) &
PID=$!
for _ in $(seq 20); do curl -s -o /dev/null "$BASE/healthz" && break; sleep 0.3; done
H=(-H "Host: usuario.ideiasemacao.com.br" -H "Content-Type: application/json")
fail=0
expect() { if [ "$2" != "$3" ]; then echo "FAIL $1: expected $3, got $2"; fail=1; else echo "ok   $1 -> $2"; fi; }
reg() { curl -s -o /dev/null "${H[@]}" -X POST "$BASE/api/register" \
  -d "{\"username\":\"$1\",\"password\":\"Passw0rd-$1!\",\"email\":\"$1@x.test\",\"consent\":true}"; }
login() { curl -s "${H[@]}" -X POST "$BASE/api/login" -d "{\"username\":\"$1\",\"password\":\"Passw0rd-$1!\"}" |
  python3 -c 'import json,sys; print(json.load(sys.stdin).get("token",""))'; }
reg alice; reg bob
TA=$(login alice); TB=$(login bob)
python3 - "$W/edge-host/hosting_admin.sqlite" <<'PY'
import sqlite3, sys
c = sqlite3.connect(sys.argv[1])
uid = {n: c.execute("select id from users where username=?", (n,)).fetchone()[0] for n in ("alice", "bob")}
for n, d in (("alice", "a-site"), ("bob", "b-site")):
    c.execute("insert into user_sites (user_id,name,domain,template,created_at,content_version) values (?,?,?,'t','2026-01-01',1)", (uid[n], d, d))
c.commit()
PY
claim() { curl -s -o /dev/null -w '%{http_code}' "${H[@]}" -H "Authorization: Bearer $1" -X POST "$BASE/api/domains" \
  -d "{\"domain\":\"$2\",\"site_domain\":\"$3\"}"; }
host_get() { curl -s -o /dev/null -w '%{http_code}' -H "Host: $1" "$BASE/"; }
expect "unassigned subdomain" "$(host_get loja.ideiasemacao.com.br)" 404
expect "claim loja" "$(claim "$TA" loja.ideiasemacao.com.br a-site)" 201
expect "serve loja" "$(host_get loja.ideiasemacao.com.br)" 200
expect "second claim, same label" "$(claim "$TB" loja.ideiasemacao.com.br b-site)" 409
expect "other user's site" "$(claim "$TB" outra.ideiasemacao.com.br a-site)" 403
expect "reserved label admin" "$(claim "$TA" admin.ideiasemacao.com.br a-site)" 400
expect "reserved label usuario" "$(claim "$TA" usuario.ideiasemacao.com.br a-site)" 400
expect "nested label" "$(claim "$TA" a.b.ideiasemacao.com.br a-site)" 400
expect "second subdomain for same site" "$(claim "$TA" segunda.ideiasemacao.com.br a-site)" 409
expect "release" "$(curl -s -o /dev/null -w '%{http_code}' "${H[@]}" -H "Authorization: Bearer $TA" -X DELETE "$BASE/api/domains/loja.ideiasemacao.com.br")" 200
expect "released label is gone" "$(host_get loja.ideiasemacao.com.br)" 404
expect "label can be claimed again" "$(claim "$TB" loja.ideiasemacao.com.br b-site)" 201

ask() { curl -s -o /dev/null -w '%{http_code}' "${@:2}" "$BASE/internal/tls-ask?domain=$1"; }
expect "tls ask: assigned platform subdomain" "$(ask loja.ideiasemacao.com.br)" 200
expect "tls ask: panel host" "$(ask admin.ideiasemacao.com.br)" 200
expect "tls ask: unknown host" "$(ask qualquer.com)" 404
expect "tls ask: unassigned subdomain" "$(ask livre.ideiasemacao.com.br)" 404
expect "tls ask: refused through the public proxy" "$(ask loja.ideiasemacao.com.br -H 'X-Forwarded-For: 1.2.3.4')" 404

# 3.4: legacy bindings under the platform domain are migrated at boot.
pkill -P $PID 2>/dev/null; kill $PID 2>/dev/null; sleep 1
python3 - "$W/edge-host/hosting_admin.sqlite" <<'PY'
import sqlite3, sys
c = sqlite3.connect(sys.argv[1])
site = c.execute("select id,user_id from user_sites where domain='a-site'").fetchone()
for d in ("antiga.ideiasemacao.com.br", "www.ideiasemacao.com.br"):
    c.execute("insert into custom_domains (user_id,site_id,domain,created_at,verification_status,verification_token,"
              "verification_method,verified_at,last_checked_at,grace_until) values (?,?,?,'2026-01-01','pending','t','dns_txt','','',0)",
              (site[1], site[0], d))
c.commit()
PY
(cd "$W/edge-host" && EDGE_PORT=$PORT EDGE_BIND=127.0.0.1 EDGE_DEV_MODE=1 HOST_ROUTING_ENFORCE=true \
  ADMIN_USERNAME=root ADMIN_PASSWORD='x12345678Aa!' exec ./edge_host >"$W/log2" 2>&1) &
PID=$!
for _ in $(seq 20); do curl -s -o /dev/null "$BASE/healthz" && break; sleep 0.3; done
expect "legacy valid label becomes servable" "$(host_get antiga.ideiasemacao.com.br)" 200
expect "legacy reserved label is not served" "$(host_get www.ideiasemacao.com.br)" 404
exit $fail
