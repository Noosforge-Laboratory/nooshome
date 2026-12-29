#!/bin/bash
# Both Workers in wrangler's local runtime, nothing leaves this machine. WRANGLER may name another wrangler.
cd "$(dirname "$(readlink -f "$0")")" || exit 1; T=$(mktemp -d); W=${WRANGLER:-npx --yes wrangler@4}; export LINK_KEY=$(head -c 36 /dev/urandom | base64 | tr '+/' '-_') WRANGLER_REGISTRY_PATH="$T/reg" WRANGLER_SEND_METRICS=false
V=(--var PORTAL_URL:http://localhost:8911 --var APPS_URL:http://localhost:8912 --var DEV_LOGIN:true --var "LINK_KEY:$LINK_KEY")
setsid $W dev -c wrangler.portal.jsonc --port 8911 --inspector-port 9361 --persist-to "$T/p" "${V[@]}" < /dev/null > "$T/portal.log" 2>&1 & A=$!
setsid $W dev -c wrangler.apps.jsonc --port 8912 --inspector-port 9362 --persist-to "$T/p" < /dev/null > "$T/apps.log" 2>&1 & B=$!
trap 'kill -- -$A -$B 2>/dev/null; rm -rf "$T"' EXIT
for i in $(seq 60); do curl -fs -o /dev/null localhost:8911/ && [ "$(curl -s -o /dev/null -w '%{http_code}' localhost:8912/open/)" = 302 ] && break; sleep 1; done
[ -n "${KEEP:-}" ] && { echo "$LINK_KEY" > "$KEEP"; wait; }
timeout 60 node test.mjs; r=$?; [ $r = 0 ] || tail -n 15 "$T"/*.log; exit $r
