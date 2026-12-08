#!/usr/bin/env bash
# Checks that the AI provider configured for the edge answers, with a 1-token request. Prints "ok" or the reason; NEVER prints the key.
#   ops/check-llm.sh                  (reads /etc/superserver/edge.env, or ENV_FILE=...)
# Exit: 0 ok | 1 the provider refused or did not answer | 3 AI off or no key configured.
# The provider is chosen like the engine does it (ai-landing-engine/llm_adapter.py): LLM_PROVIDER_PRIMARY then LLM_PROVIDER_FALLBACK,
# "gemini" meaning "google", each with its own key (ANTHROPIC_API_KEY or GOOGLE_AI_API_KEY); the first one that has a key is checked.
# LLM_CHECK_BASE_URL overrides the provider's address (tests only).
set -u
ENV_FILE="${ENV_FILE:-/etc/superserver/edge.env}"

# Read only the variables we need (the file is not sourced: no surprises from its content).
getvar() { grep -E "^$1=" "$ENV_FILE" 2>/dev/null | tail -n 1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//' -e "s/^'//" -e "s/'\$//"; }
[ -r "$ENV_FILE" ] || { echo "cannot read $ENV_FILE (run as root or set ENV_FILE)" >&2; exit 1; }

enabled="$(getvar LLM_ENABLED)"
case "$(printf '%s' "${enabled:-true}" | tr 'A-Z' 'a-z')" in 1|true|yes|on) ;; *) echo "AI is turned off (LLM_ENABLED=$enabled)"; exit 3 ;; esac

normalize() {   # lower-case, no spaces, gemini -> google
  local n; n="$(printf '%s' "$1" | tr 'A-Z' 'a-z' | tr -d ' \t')"
  [ "$n" = "gemini" ] && n="google"
  printf '%s' "$n"
}

provider=""; key=""; model=""
for role in PRIMARY FALLBACK; do
  default="anthropic"; [ "$role" = "FALLBACK" ] && default="google"
  name="$(normalize "$(getvar "LLM_PROVIDER_$role")")"; name="${name:-$default}"
  case "$name" in
    anthropic) keyvar=ANTHROPIC_API_KEY; defmodel="claude-haiku-4-5"; other="gemini" ;;
    google)    keyvar=GOOGLE_AI_API_KEY; defmodel="gemini-3.1-flash"; other="claude-" ;;
    *) continue ;;
  esac
  k="$(getvar "$keyvar")"
  [ -n "$k" ] || continue
  m="$(getvar "LLM_MODEL_$role")"
  case "$m" in ""|"$other"*) m="$defmodel" ;; esac   # empty, or a model of the other provider: the provider's default
  provider="$name"; key="$k"; model="$m"; break
done
[ -n "$provider" ] || { echo "no provider with a key configured (set ANTHROPIC_API_KEY or GOOGLE_AI_API_KEY)"; exit 3; }
[ "$provider" = "anthropic" ] && model="${model//./-}"   # the Anthropic API takes dashed ids; the engine applies the same rule

out="$(mktemp)"; trap 'rm -f "$out"' EXIT
# The key goes through stdin (curl -K -), so it never shows in the process list, in a URL or in this script's output.
if [ "$provider" = "anthropic" ]; then
  base="${LLM_CHECK_BASE_URL:-https://api.anthropic.com}"
  code="$(printf 'header = "x-api-key: %s"\n' "$key" | curl -sS -K - -o "$out" -w '%{http_code}' --max-time 20 \
    -H 'anthropic-version: 2023-06-01' -H 'content-type: application/json' \
    -d "{\"model\":\"$model\",\"max_tokens\":1,\"messages\":[{\"role\":\"user\",\"content\":\"hi\"}]}" \
    "$base/v1/messages" 2>/dev/null)" || code="000"
else
  base="${LLM_CHECK_BASE_URL:-https://generativelanguage.googleapis.com}"
  code="$(printf 'header = "x-goog-api-key: %s"\n' "$key" | curl -sS -K - -o "$out" -w '%{http_code}' --max-time 20 \
    -H 'content-type: application/json' \
    -d '{"contents":[{"role":"user","parts":[{"text":"hi"}]}],"generationConfig":{"maxOutputTokens":1}}' \
    "$base/v1beta/models/$model:generateContent" 2>/dev/null)" || code="000"
  # Gemini answers 400 (not 401) to a key it does not know; the body says so. It is only looked at here, never printed.
  if [ "$code" = "400" ] && grep -q "API_KEY_INVALID" "$out" 2>/dev/null; then code="401"; fi
fi

case "$code" in
  200) echo "ok: $provider answered (model $model)"; exit 0 ;;
  401|403) echo "FAIL: $provider HTTP $code - the API key was refused"; exit 1 ;;
  404) echo "FAIL: $provider HTTP 404 - model '$model' does not exist"; exit 1 ;;
  000) echo "FAIL: $provider unreachable"; exit 1 ;;
  *) echo "FAIL: $provider HTTP $code"; exit 1 ;;
esac
