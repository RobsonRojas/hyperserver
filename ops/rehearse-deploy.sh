#!/usr/bin/env bash
# Clean-deploy rehearsal (openspec: migrate-sqlite-to-postgres, 8.3, 8.5).
#
#   ops/rehearse-deploy.sh            # builds the image, starts everything from empty volumes, exercises the main journeys,
#                                     # restarts every service, checks the data survived, runs the schema step again, tears down
#
# Needs only Docker with Compose. It uses a private compose project (superserver-rehearsal) and a local port
# (REHEARSAL_PORT, default 18580), and removes its containers and volumes at the end, pass or fail (KEEP=1 keeps them).
# Prints a timing line per phase, so the numbers can be pasted into docs/postgres-migration-report.md.
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(cd "$here/.." && pwd)"
export REHEARSAL_PORT="${REHEARSAL_PORT:-18580}"
export REHEARSAL_IMAGE="${REHEARSAL_IMAGE:-superserver:rehearsal}"
compose=(docker compose -f "$here/docker-compose.rehearsal.yml")
base="http://127.0.0.1:$REHEARSAL_PORT"
fails=0
t_start=$(date +%s)

phase() { echo; echo "== $* ($(( $(date +%s) - t_start )) s since start)"; }
ok()    { echo "  ok    $*"; }
bad()   { echo "  FAIL  $*"; fails=$((fails + 1)); }
check() { # check <description> <command...>
  local d="$1"; shift
  if "$@" >/dev/null 2>&1; then ok "$d"; else bad "$d"; fi
}
cleanup() {
  if [ "${KEEP:-0}" = 1 ]; then echo "KEEP=1: leaving the rehearsal stack up (docker compose -f $here/docker-compose.rehearsal.yml down -v)"; return; fi
  "${compose[@]}" down -v --remove-orphans >/dev/null 2>&1
}
trap cleanup EXIT

# --- tiny HTTP helpers (python keeps JSON handling honest) -------------------------------------------------------------
api() { # api METHOD PATH [json] [token] -> prints "<status> <body>"
  python3 - "$@" <<'PY'
import http.client, json, sys, urllib.parse
method, path = sys.argv[1], sys.argv[2]
body = sys.argv[3] if len(sys.argv) > 3 and sys.argv[3] else None
token = sys.argv[4] if len(sys.argv) > 4 else ""
u = urllib.parse.urlparse(__import__("os").environ["BASE"])
c = http.client.HTTPConnection(u.hostname, u.port, timeout=30)
h = {"Content-Type": "application/json"}
if token: h["Authorization"] = "Bearer " + token
c.request(method, path, body, h)
r = c.getresponse()
print(r.status, r.read().decode())
PY
}
export BASE="$base"
jget() { python3 -c "import json,sys; d=json.loads(sys.stdin.read().split(' ',1)[1]); print(eval(sys.argv[1]))" "$1"; }
status_of() { cut -d' ' -f1; }
pg() { "${compose[@]}" exec -T postgres psql -U superserver -d superserver -qAt -c "$1"; }
wait_http() { for _ in $(seq 1 90); do [ "$(curl -fsS --max-time 2 "$base/healthz" 2>/dev/null)" = ok ] && return 0; sleep 1; done; return 1; }

# --- 1. build and start from nothing ------------------------------------------------------------------------------------
phase "1. clean start: build the image, empty volumes, postgres -> schema-init -> edge"
"${compose[@]}" down -v --remove-orphans >/dev/null 2>&1
if [ "${SKIP_BUILD:-0}" != 1 ]; then
  t=$(date +%s); docker build -q -t "$REHEARSAL_IMAGE" "$root" >/dev/null && ok "image built in $(( $(date +%s) - t )) s" || { bad "image build"; exit 1; }
fi
t=$(date +%s)
"${compose[@]}" up -d >/dev/null 2>&1 || { bad "compose up"; "${compose[@]}" logs 2>&1 | tail -30; exit 1; }
wait_http && ok "edge answers /healthz after $(( $(date +%s) - t )) s" || { bad "edge did not come up"; "${compose[@]}" logs edge schema-init 2>&1 | tail -40; exit 1; }
check "schema-init finished successfully" test "$("${compose[@]}" ps -a --format '{{.Service}} {{.ExitCode}}' schema-init | awk '{print $2}')" = 0
tables=$(pg "select count(*) from information_schema.tables where table_schema='public'")
[ "${tables:-0}" -ge 55 ] && ok "schema has $tables tables" || bad "schema has only ${tables:-0} tables"
check "the platform stores nothing in a local SQLite file" bash -c "! docker run --rm -v superserver-rehearsal_sites:/s alpine sh -c 'ls /s | grep -q sqlite'"
[ "$(pg "select count(*) from schema_migrations")" -ge 35 ] && ok "migrations recorded in Postgres" || bad "migrations not recorded"

# --- 2. the first administrator and the main journeys ---------------------------------------------------------------------
phase "2. journeys"
login=$(api POST /api/login '{"username":"siteadmin","password":"rehearsal-admin-pass"}')
admin=$(echo "$login" | jget "d['token']") ; [ "$(echo "$login" | status_of)" = 200 ] && ok "first administrator exists and logs in" || bad "administrator login"
user="rehearsal$RANDOM"
reg=$(api POST /api/register "{\"username\":\"$user\",\"password\":\"supersecret1\",\"email\":\"$user@example.com\",\"consent\":true}")
[ "$(echo "$reg" | status_of)" = 201 ] && ok "sign up" || bad "sign up: $reg"
token=$(echo "$reg" | jget "d['token']")
[ "$(echo "$(api POST /api/login "{\"username\":\"$user\",\"password\":\"supersecret1\"}")" | status_of)" = 200 ] && ok "login" || bad "login"
site=$(api POST /api/sites '{"name":"Rehearsal Site","template":"landing-page"}' "$token")
domain=$(echo "$site" | jget "d['site']['domain']") ; [ "$(echo "$site" | status_of)" = 201 ] && ok "create a site ($domain)" || bad "create a site: $site"
[ "$(curl -s -o /dev/null -w '%{http_code}' "$base/site/$domain/index.html")" = 200 ] && ok "the generated site is served" || bad "site not served"
dom=$(api POST "/api/domains" "{\"site_domain\":\"$domain\",\"domain\":\"www.$user-example.com\"}" "$token")
[ "$(echo "$dom" | status_of)" = 201 ] && ok "bind a custom domain (pending verification)" || bad "bind a domain: $dom"
job=$(api POST "/api/sites/$domain/generation" '{}' "$token")
[ "$(echo "$job" | status_of)" = 202 ] && ok "queue a generation job" || bad "job: $job"
jid=$(echo "$job" | jget "d['id']"); state=""
for _ in $(seq 1 60); do state=$(api GET "/api/jobs/$jid" "" "$token" | jget "d['status']"); [ "$state" = done ] || [ "$state" = failed ] && break; sleep 1; done
[ "$state" = done ] && ok "the job ran to completion on a runner" || bad "job ended as '$state'"
a=$(api POST /api/admin/plans "{\"code\":\"reh-$RANDOM\",\"name\":\"Rehearsal\"}" "$admin"); [ "$(echo "$a" | status_of)" = 201 ] && ok "admin action (plan) is audited" || bad "admin action: $a"
[ "$(api GET /api/moderation/audit "" "$admin" | jget "d['intact']")" = True ] && ok "audit chain intact" || bad "audit chain"
form=$(api PUT "/api/sites/$domain/crm" '{"enabled":true}' "$token"); [ "$(echo "$form" | status_of)" = 200 ] && ok "enable the CRM" || bad "enable CRM: $form"
fid=$(api POST "/api/sites/$domain/crm/forms" '{"template":"contact","published":true}' "$token" | jget "d['form']['id']")
[ -n "$fid" ] && ok "create a CRM form" || bad "CRM form"
unsub=$(curl -s -o /dev/null -w '%{http_code}' -XPOST "$base/api/webhooks/stripe" -d '{}' ) ; [ "$unsub" != 000 ] && ok "billing webhook endpoint answers ($unsub; no provider is configured)" || bad "webhook endpoint"
[ "$(curl -s "$base/metrics?format=prometheus" | grep -c superserver_db_connections)" -ge 1 ] && ok "metrics expose the database connections" || bad "metrics"
n_users=$(pg "select count(*) from users"); n_sites=$(pg "select count(*) from user_sites"); n_audit=$(pg "select count(*) from admin_audit")
echo "  before restart: users=$n_users sites=$n_sites audit=$n_audit"

# --- 3. restart everything, data must survive --------------------------------------------------------------------------
phase "3. restart every service; the data must survive"
t=$(date +%s)
"${compose[@]}" restart >/dev/null 2>&1; wait_http && ok "edge back after a full restart in $(( $(date +%s) - t )) s" || bad "edge did not come back"
[ "$(pg "select count(*) from users")" = "$n_users" ] && [ "$(pg "select count(*) from user_sites")" = "$n_sites" ] && [ "$(pg "select count(*) from admin_audit")" = "$n_audit" ] && ok "users, sites and audit rows are all still there" || bad "data changed across the restart"
[ "$(api POST /api/login "{\"username\":\"$user\",\"password\":\"supersecret1\"}" | status_of)" = 200 ] && ok "the account created before the restart still logs in" || bad "login after restart"
[ "$(curl -s -o /dev/null -w '%{http_code}' "$base/site/$domain/index.html")" = 200 ] && ok "the site is still served" || bad "site after restart"

# --- 4. postgres goes away and comes back -------------------------------------------------------------------------------
phase "4. the database restarts under a running platform"
"${compose[@]}" stop postgres >/dev/null 2>&1; sleep 2
code=$(curl -s -o /dev/null -w '%{http_code}' -XPOST "$base/api/login" -H 'Content-Type: application/json' -d '{"username":"x","password":"y"}')
[ "$code" = 503 ] && ok "during the outage a request gets a controlled 503" || bad "outage answered $code"
"${compose[@]}" start postgres >/dev/null 2>&1
for _ in $(seq 1 60); do [ "$(api POST /api/login "{\"username\":\"$user\",\"password\":\"supersecret1\"}" | status_of)" = 200 ] && break; sleep 1; done
[ "$(api POST /api/login "{\"username\":\"$user\",\"password\":\"supersecret1\"}" | status_of)" = 200 ] && ok "the platform recovered without being restarted" || bad "no recovery"

# --- 5. idempotent schema step, and a second node ------------------------------------------------------------------------
phase "5. re-running the schema step, and a second node on the same database"
out=$("${compose[@]}" run --rm schema-init 2>&1); echo "$out" | grep -q "already initialised" && ok "schema-init a second time changes nothing" || bad "schema-init is not idempotent: $out"
[ "$(pg "select count(*) from users")" = "$n_users" ] && ok "no data touched by the second schema-init" || bad "data changed"
"${compose[@]}" run -d --no-deps --name superserver-rehearsal-node2 -p 127.0.0.1:$((REHEARSAL_PORT + 1)):8080 edge >/dev/null 2>&1
for _ in $(seq 1 60); do [ "$(curl -fsS --max-time 2 "http://127.0.0.1:$((REHEARSAL_PORT + 1))/healthz" 2>/dev/null)" = ok ] && break; sleep 1; done
BASE="http://127.0.0.1:$((REHEARSAL_PORT + 1))" api POST /api/login "{\"username\":\"$user\",\"password\":\"supersecret1\"}" | status_of | grep -q 200 && ok "a second node answers a login created through the first" || bad "second node"
docker rm -f superserver-rehearsal-node2 >/dev/null 2>&1

phase "result"
echo "total $(( $(date +%s) - t_start )) s"
if [ "$fails" = 0 ]; then echo "REHEARSAL PASSED"; exit 0; fi
echo "REHEARSAL FAILED: $fails check(s)"; exit 1
