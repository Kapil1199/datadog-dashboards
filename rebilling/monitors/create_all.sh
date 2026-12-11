#!/usr/bin/env bash
# Creates every monitor JSON in this folder via the Datadog API.
# Needs: DD_API_KEY, DD_APP_KEY; optional DD_SITE (default datadoghq.com).
# Set them in your shell, or copy .env.example to .env in this folder (git-ignored).
# Alerts already notify @webhook-Clinnexus-Dev-Alerts (Google Chat). Optional DD_NOTIFY adds more handles, e.g.
#   DD_NOTIFY="@someone@example.com"
set -euo pipefail
cd "$(dirname "$0")"
if [ -f .env ]; then set -a; . ./.env; set +a; fi
: "${DD_API_KEY:?DD_API_KEY is not set (export it or put it in .env)}"
: "${DD_APP_KEY:?DD_APP_KEY is not set (export it or put it in .env)}"
SITE="${DD_SITE:-datadoghq.com}"
RESP="${TMPDIR:-/tmp}/dd_resp.json"
for f in [0-9][0-9]-*.json; do
  body=$(sed "s|@webhook-Clinnexus-Dev-Alerts|@webhook-Clinnexus-Dev-Alerts ${DD_NOTIFY:-}|g" "$f")
  code=$(printf '%s' "$body" | curl -s -o "$RESP" -w '%{http_code}' -X POST "https://api.${SITE}/api/v1/monitor" \
    -H "Content-Type: application/json" -H "DD-API-KEY: ${DD_API_KEY}" -H "DD-APPLICATION-KEY: ${DD_APP_KEY}" \
    --data @-)
  if [ "$code" = "200" ]; then echo "OK    $f"; else echo "FAIL  $f ($code): $(cat "$RESP")"; fi
done
