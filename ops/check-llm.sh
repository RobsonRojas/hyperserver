#!/usr/bin/env bash
# Checks that the AI provider configured for the edge answers, with a 1-token request. Prints "ok" or the reason; NEVER prints the key.
#   ops/check-llm.sh                  (reads /etc/superserver/edge.env, or ENV_FILE=...)
# Exit: 0 ok | 1 the provider refused or did not answer | 3 AI off or no key configured.
# LLM_CHECK_BASE_URL overrides https://api.anthropic.com (tests only).
set -u
ENV_FILE="${ENV_FILE:-/etc/superserver/edge.env}"
BASE="${LLM_CHECK_BASE_URL:-https://api.anthropic.com}"

# Read only the three variables we need (the file is not sourced: no surprises from its content).
getvar() { grep -E "^$1=" "$ENV_FILE" 2>/dev/null | tail -n 1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//' -e "s/^'//" -e "s/'\$//"; }
[ -r "$ENV_FILE" ] || { echo "cannot read $ENV_FILE (run as root or set ENV_FILE)" >&2; exit 1; }

enabled="$(getvar LLM_ENABLED)"
case "$(printf '%s' "${enabled:-true}" | tr 'A-Z' 'a-z')" in 1|true|yes|on) ;; *) echo "AI is turned off (LLM_ENABLED=$enabled)"; exit 3 ;; esac
key="$(getvar ANTHROPIC_API_KEY)"
[ -n "$key" ] || { echo "no ANTHROPIC_API_KEY configured"; exit 3; }
model="$(getvar LLM_MODEL_PRIMARY)"; model="${model:-claude-haiku-4-5}"
case "$model" in claude-*) model="${model//./-}" ;; esac   # the API takes dashed ids; the edge applies the same rule

out="$(mktemp)"; trap 'rm -f "$out"' EXIT
# The key goes through stdin (curl -K -), so it never shows in the process list or in this script's output.
code="$(printf 'header = "x-api-key: %s"\n' "$key" | curl -sS -K - -o "$out" -w '%{http_code}' --max-time 20 \
  -H 'anthropic-version: 2023-06-01' -H 'content-type: application/json' \
  -d "{\"model\":\"$model\",\"max_tokens\":1,\"messages\":[{\"role\":\"user\",\"content\":\"hi\"}]}" \
  "$BASE/v1/messages" 2>/dev/null)" || code="000"

case "$code" in
  200) echo "ok: anthropic answered (model $model)"; exit 0 ;;
  401|403) echo "FAIL: anthropic HTTP $code - the API key was refused"; exit 1 ;;
  404) echo "FAIL: anthropic HTTP 404 - model '$model' does not exist"; exit 1 ;;
  000) echo "FAIL: anthropic unreachable"; exit 1 ;;
  *) echo "FAIL: anthropic HTTP $code"; exit 1 ;;
esac
