#!/usr/bin/env bash
# One command that takes a fresh server to "the main branch deploys itself" (openspec: add-auto-deploy-on-main).
#
#   ops/enable-auto-deploy.sh [--yes] [--dry-run] [--help]
#
# Run it ON THE PRODUCTION SERVER, as a user that can sudo, with the GitHub CLI logged in as a repository admin
# (`gh auth login`, or GH_TOKEN with the `repo` and `workflow` scopes). Every step checks the current state first and
# skips what is already done, so running it twice is safe.
#
# Steps:
#   1. preflight       tools, sudo, gh login, repository name, admin rights
#   2. provision       ops/setup-and-deploy.sh setup (deploy user, dirs, edge.env, systemd, sudoers); never overwrites
#   3. secrets         CRM_MASTER_KEY and DEPLOY_SECRET in edge.env: generated only when missing (existing ones are kept)
#   4. backup          one database backup before the first deploy (SQLite or Postgres, from METADATA_BACKEND)
#   5. runner          installs the GitHub Actions runner with label superserver-prod as the deploy user, as a service
#   6. gate            sets the repository variable DEPLOY_ENABLED=true (only after the runner is online)
#   7. first deploy    dispatches the deploy workflow for the tip of main and follows it
#   8. verify          ops/setup-and-deploy.sh verify
#
# The Postgres schema step needs no separate command: ops/deploy-release.sh runs pg_init + `pg_migrate.py migrate` on the
# candidate release before the switch (migrations 037 and 038 included), and rolls back if the new version does not answer.
#
# Environment: REPO (owner/name; default from `git remote origin`), APP_ROOT (/opt/superserver), DEPLOY_USER (deploy),
#   ENV_DIR (/etc/superserver), RUNNER_DIR (/opt/actions-runner), RUNNER_NAME (<hostname>-superserver), RUNNER_VERSION
#   (default: latest release), BACKUP_DIR (/var/backups/superserver), SKIP_PACKAGES=1, SKIP_BACKUP=1, SKIP_RUNNER=1,
#   SKIP_DISPATCH=1 (set the gate but do not start the first deploy), NO_GATE=1 (do not set DEPLOY_ENABLED).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$HERE/.." && pwd)"
APP_ROOT="${APP_ROOT:-/opt/superserver}"
DEPLOY_USER="${DEPLOY_USER:-deploy}"
ENV_DIR="${ENV_DIR:-/etc/superserver}"
ENV_FILE="$ENV_DIR/edge.env"
RUNNER_DIR="${RUNNER_DIR:-/opt/actions-runner}"
RUNNER_NAME="${RUNNER_NAME:-$(hostname -s)-superserver}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/superserver}"
RUNNER_LABEL="superserver-prod"
ASSUME_YES=0
DRY_RUN=0

log()  { printf '\033[1;34m[auto-deploy]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[warn]\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31m[error]\033[0m %s\n' "$*" >&2; exit 1; }
usage() { sed -n '2,29p' "$0" | sed 's/^# \{0,1\}//'; }

for arg in "$@"; do
  case "$arg" in
    --yes|-y) ASSUME_YES=1 ;;
    --dry-run) DRY_RUN=1 ;;
    --help|-h) usage; exit 0 ;;
    *) die "unknown option: $arg (see --help)" ;;
  esac
done

# Mutating commands go through run(): in --dry-run they are printed, not executed.
run() {
  if [ "$DRY_RUN" = 1 ]; then printf '  (dry-run) %s\n' "$*"; return 0; fi
  "$@"
}
as_root() { if [ "$(id -u)" -eq 0 ]; then run "$@"; else run sudo "$@"; fi; }
# Read-only variant: runs even in --dry-run, because it only inspects state.
# In --dry-run it never asks for a password: it tries without sudo and a failure just means "not found".
as_root_ro() {
  if [ "$DRY_RUN" = 1 ]; then "$@" 2>/dev/null; return
  fi
  if [ "$(id -u)" -eq 0 ]; then "$@"; else sudo "$@"; fi
}

# Installs the GitHub CLI from the official apt repository (Debian/Ubuntu) when it is missing.
install_gh() {
  command -v apt-get >/dev/null || die "gh not found and this is not a Debian/Ubuntu host: install the GitHub CLI by hand (https://cli.github.com)"
  log "gh not found: installing the GitHub CLI from cli.github.com"
  if [ "$DRY_RUN" = 1 ]; then
    printf '  (dry-run) add the cli.github.com apt repository and: apt-get install -y gh\n'
    printf '\nThe rest of the plan needs gh. Install it (rerun without --dry-run, or: sudo apt install gh), run `gh auth login`, then repeat --dry-run.\n'
    exit 0
  fi
  as_root mkdir -p -m 755 /etc/apt/keyrings
  curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg | as_root tee /etc/apt/keyrings/githubcli-archive-keyring.gpg >/dev/null
  as_root chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
    | as_root tee /etc/apt/sources.list.d/github-cli.list >/dev/null
  as_root apt-get update -y
  as_root env DEBIAN_FRONTEND=noninteractive apt-get install -y gh
  command -v gh >/dev/null || die "gh install failed"
}

# ---- 1. preflight -------------------------------------------------------------------------------------------------
preflight() {
  log "1/8 preflight"
  command -v curl >/dev/null || die "curl not found"
  command -v gh >/dev/null   || install_gh
  command -v git >/dev/null  || die "git not found"
  gh auth status >/dev/null 2>&1 || die "gh is not logged in: run 'gh auth login' (scopes: repo, workflow), or export GH_TOKEN with a token that has them, then run this script again"
  if [ "$(id -u)" -ne 0 ] && [ "$DRY_RUN" != 1 ]; then sudo -v || die "this script needs sudo"; fi

  if [ -z "${REPO:-}" ]; then
    local url; url="$(git -C "$REPO_DIR" remote get-url origin 2>/dev/null || true)"
    REPO="$(printf '%s' "$url" | sed -E 's#^(git@[^:]+:|https?://[^/]+/)##; s#\.git$##')"
  fi
  case "${REPO:-}" in */*) ;; *) die "cannot tell the repository: set REPO=owner/name" ;; esac
  log "repository $REPO"

  local admin; admin="$(gh api "repos/$REPO" --jq '.permissions.admin' 2>/dev/null || echo false)"
  [ "$admin" = "true" ] || die "the logged-in gh user is not an admin of $REPO (needed for runners and variables)"
  [ -x "$HERE/setup-and-deploy.sh" ] || [ -f "$HERE/setup-and-deploy.sh" ] || die "ops/setup-and-deploy.sh missing"

  if [ "$ASSUME_YES" != 1 ] && [ "$DRY_RUN" != 1 ]; then
    printf 'This provisions %s, installs a CI runner and enables production deploys of main for %s.\nContinue? [y/N] ' "$APP_ROOT" "$REPO"
    read -r answer
    case "$answer" in y|Y|yes|YES|s|S|sim) ;; *) die "cancelled" ;; esac
  fi
}

# ---- 2. provision -------------------------------------------------------------------------------------------------
provision() {
  log "2/8 provisioning the server (ops/setup-and-deploy.sh setup)"
  run env APP_ROOT="$APP_ROOT" DEPLOY_USER="$DEPLOY_USER" ENV_DIR="$ENV_DIR" SKIP_PACKAGES="${SKIP_PACKAGES:-0}" \
    bash "$HERE/setup-and-deploy.sh" setup
}

# ---- 3. secrets ---------------------------------------------------------------------------------------------------
ensure_secret() {   # ensure_secret NAME GENERATOR-COMMAND
  local name="$1"; shift
  if as_root_ro test -f "$ENV_FILE" && as_root_ro grep -Eq "^$name=.+" "$ENV_FILE"; then
    log "$name already set (kept)"
    return
  fi
  if [ "$DRY_RUN" = 1 ]; then printf '  (dry-run) would append a generated %s to %s\n' "$name" "$ENV_FILE"; return; fi
  local value; value="$("$@")"
  printf '%s=%s\n' "$name" "$value" | as_root tee -a "$ENV_FILE" >/dev/null
  log "$name generated and appended to $ENV_FILE"
  if [ "$name" = "CRM_MASTER_KEY" ]; then
    warn "KEEP A COPY OF CRM_MASTER_KEY OUTSIDE THIS SERVER (password manager): without it the CRM data and the e-signature"
    warn "credentials in the database backups cannot be read."
  fi
}

secrets() {
  log "3/8 secrets in $ENV_FILE"
  if [ "$DRY_RUN" != 1 ]; then as_root_ro test -f "$ENV_FILE" || die "$ENV_FILE missing: the provisioning step did not create it"; fi
  ensure_secret CRM_MASTER_KEY openssl rand -hex 32
  ensure_secret DEPLOY_SECRET openssl rand -hex 32
}

# ---- 4. backup ----------------------------------------------------------------------------------------------------
backup() {
  log "4/8 database backup before the first deploy"
  if [ "${SKIP_BACKUP:-0}" = 1 ]; then log "skipped (SKIP_BACKUP=1)"; return; fi
  local backend dsn
  backend="$(as_root_ro sh -c "grep -E '^METADATA_BACKEND=' '$ENV_FILE' 2>/dev/null | tail -n1 | cut -d= -f2-" || true)"
  if [ "$backend" = "postgres" ]; then
    dsn="$(as_root_ro sh -c "grep -E '^PG_DSN=' '$ENV_FILE' | tail -n1 | cut -d= -f2-" || true)"
    [ -n "$dsn" ] || die "METADATA_BACKEND=postgres but PG_DSN is not set in $ENV_FILE"
    command -v pg_dump >/dev/null || die "pg_dump not found: install postgresql-client or use SKIP_BACKUP=1 after backing up by hand"
    as_root mkdir -p "$BACKUP_DIR"
    run env PG_DSN="$dsn" BACKUP_DIR="$BACKUP_DIR" bash "$HERE/backup-postgres.sh"
  else
    local db="$APP_ROOT/shared/hosting_admin.sqlite"
    if [ ! -f "$db" ]; then log "no database at $db yet (first install): nothing to back up"; return; fi
    command -v sqlite3 >/dev/null || die "sqlite3 not found"
    as_root mkdir -p "$BACKUP_DIR"
    as_root env DB_PATH="$db" BACKUP_DIR="$BACKUP_DIR" sh "$HERE/backup-sqlite.sh"
  fi
  log "backup written to $BACKUP_DIR"
}

# ---- 5. runner ----------------------------------------------------------------------------------------------------
runner_service() { systemctl list-units --all --plain --no-legend 'actions.runner.*' 2>/dev/null | awk '{print $1}' | head -n1; }

runner_online() {
  gh api "repos/$REPO/actions/runners" \
    --jq "[.runners[] | select(.status==\"online\") | select([.labels[].name] | index(\"$RUNNER_LABEL\"))] | length" 2>/dev/null || echo 0
}

runner() {
  log "5/8 GitHub Actions runner (label $RUNNER_LABEL)"
  if [ "${SKIP_RUNNER:-0}" = 1 ]; then log "skipped (SKIP_RUNNER=1)"; return; fi
  if [ "$(runner_online)" -ge 1 ]; then log "a runner with label $RUNNER_LABEL is already online"; return; fi

  local version="${RUNNER_VERSION:-}"
  if [ -z "$version" ]; then
    version="$(gh api repos/actions/runner/releases/latest --jq '.tag_name' | sed 's/^v//')"
  fi
  [ -n "$version" ] || die "could not find the runner version: set RUNNER_VERSION"
  local arch; case "$(uname -m)" in x86_64) arch=x64 ;; aarch64|arm64) arch=arm64 ;; *) die "unsupported CPU: $(uname -m)" ;; esac
  local tarball="actions-runner-linux-$arch-$version.tar.gz"
  local url="https://github.com/actions/runner/releases/download/v$version/$tarball"

  if [ ! -x "$RUNNER_DIR/config.sh" ]; then
    log "downloading runner $version"
    as_root mkdir -p "$RUNNER_DIR"
    local tmp; tmp="$(mktemp -d)"
    run curl -fsSL -o "$tmp/$tarball" "$url"
    as_root tar -xzf "$tmp/$tarball" -C "$RUNNER_DIR"
    rm -rf "$tmp"
    as_root chown -R "$DEPLOY_USER:$DEPLOY_USER" "$RUNNER_DIR"
  fi

  if [ ! -f "$RUNNER_DIR/.runner" ]; then
    log "registering the runner as $RUNNER_NAME"
    local token
    if [ "$DRY_RUN" = 1 ]; then
      token="DRY-RUN-TOKEN"
    else
      token="$(gh api -X POST "repos/$REPO/actions/runners/registration-token" --jq '.token')"
    fi
    [ -n "$token" ] || die "could not get a runner registration token"
    # --replace: re-registering a runner with the same name (for example after a reinstall) takes over the old entry.
    run sudo -u "$DEPLOY_USER" -H bash -c "cd '$RUNNER_DIR' && ./config.sh --unattended --replace --url 'https://github.com/$REPO' --token '$token' --name '$RUNNER_NAME' --labels '$RUNNER_LABEL' --work _work"
  else
    log "runner already registered in $RUNNER_DIR"
  fi

  if [ -z "$(runner_service)" ]; then
    as_root bash -c "cd '$RUNNER_DIR' && ./svc.sh install '$DEPLOY_USER'"
  fi
  as_root bash -c "cd '$RUNNER_DIR' && ./svc.sh start" || true

  if [ "$DRY_RUN" = 1 ]; then return; fi
  local i
  for i in $(seq 1 30); do
    [ "$(runner_online)" -ge 1 ] && { log "runner online"; return; }
    sleep 2
  done
  die "the runner did not come online in 60 s: check 'systemctl status $(runner_service)' and $RUNNER_DIR/_diag"
}

# ---- 6. gate ------------------------------------------------------------------------------------------------------
gate() {
  log "6/8 repository variable DEPLOY_ENABLED"
  if [ "${NO_GATE:-0}" = 1 ]; then log "skipped (NO_GATE=1)"; return; fi
  if [ "${SKIP_RUNNER:-0}" != 1 ] && [ "$DRY_RUN" != 1 ] && [ "$(runner_online)" -lt 1 ]; then
    die "no online runner with label $RUNNER_LABEL: not enabling the gate (a job would wait forever)"
  fi
  run gh variable set DEPLOY_ENABLED --repo "$REPO" --body true
  log "DEPLOY_ENABLED=true: from now on every green CI run on main deploys"
}

# ---- 7. first deploy ----------------------------------------------------------------------------------------------
first_deploy() {
  log "7/8 first deploy"
  if [ "${SKIP_DISPATCH:-0}" = 1 ]; then log "skipped (SKIP_DISPATCH=1)"; return; fi
  local sha; sha="$(gh api "repos/$REPO/commits/main" --jq '.sha')"
  [ -n "$sha" ] || die "could not read the tip of main"
  log "deploying ${sha:0:12}"
  run gh workflow run deploy --repo "$REPO" --ref main -f "sha=$sha"
  [ "$DRY_RUN" = 1 ] && return
  sleep 5
  local id
  id="$(gh run list --repo "$REPO" --workflow deploy --limit 1 --json databaseId --jq '.[0].databaseId')"
  [ -n "$id" ] || die "the deploy run did not start: check the Actions tab"
  gh run watch "$id" --repo "$REPO" --exit-status || die "the deploy failed: tail -n 50 $APP_ROOT/shared/logs/deploy.log (an automatic rollback may have happened)"
}

# ---- 8. verify ----------------------------------------------------------------------------------------------------
verify() {
  log "8/8 verification"
  if [ "${SKIP_DISPATCH:-0}" = 1 ]; then log "skipped (no deploy was started)"; return; fi
  run env APP_ROOT="$APP_ROOT" DEPLOY_USER="$DEPLOY_USER" ENV_DIR="$ENV_DIR" bash "$HERE/setup-and-deploy.sh" verify
}

preflight
provision
secrets
backup
runner
gate
first_deploy
verify
log "done. Rollback if needed: sudo -u $DEPLOY_USER $APP_ROOT/ops/rollback.sh"
