#!/usr/bin/env bash
# Real stack for the e2e/*_real.js scripts: a fresh PostgreSQL database (migrated + seeded with synthetic data),
# FastAPI (uvicorn, API role ehr_app under RLS, mock scribe, stub clearinghouse, APP_MODE=test), and the
# production Next.js server (`next build` + `next start`, NOT the demo build) forwarding /api/* to FastAPI.
# Needs: a Postgres superuser URL in EHR_TEST_ADMIN_URL, Python with ehr/backend's requirements, node + npm ci done
# in ehr/web, Playwright on NODE_PATH, psql. Usage (from ehr/web): bash e2e/real_stack.sh
set -euo pipefail
cd "$(dirname "$0")/.."
WEB=$PWD
ADMIN=${EHR_TEST_ADMIN_URL:-postgresql://postgres:postgres@localhost/postgres}
HOST=$(echo "$ADMIN" | sed -E 's|.*@([^/]+)/.*|\1|')
OWNER=$(echo "$ADMIN" | sed -E 's|/[^/]*$|/ehr_e2e|')
API_PORT=${API_PORT:-8000}; WEB_PORT=${WEB_PORT:-3000}
LOGS=${E2E_LOGS:-/tmp/e2e-real-logs}; mkdir -p "$LOGS"
pids=()
# each server runs in its own process group (setsid), so the whole group (npx -> next-server) is stopped at exit
trap 'r=$?; [ $r = 0 ] || tail -n 25 "$LOGS/api.log" 2>/dev/null; for p in "${pids[@]}"; do kill -- -"$p" 2>/dev/null || true; done' EXIT

psql "$ADMIN" -q -c "DROP DATABASE IF EXISTS ehr_e2e WITH (FORCE)" -c "CREATE DATABASE ehr_e2e"
(cd ../backend && EHR_DEMO_TIME_ZONE=UTC python -c "from app import migrate, seed; migrate.migrate('$OWNER'); seed.seed('$OWNER')")

# the e2e scripts get the API's signing key so refresh_real.js can make an EXPIRED access token for a real session
export E2E_JWT_SECRET="e2e-only-secret-$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"
(cd ../backend && exec env APP_MODE=test DATABASE_URL="postgresql://ehr_app:ehr_app_dev@$HOST/ehr_e2e" \
  JWT_SECRET="$E2E_JWT_SECRET" \
  setsid python -m uvicorn app.main:app --no-proxy-headers --port "$API_PORT" >"$LOGS/api.log" 2>&1) & pids+=($!)

if [ ! -f .next/BUILD_ID ] || [ -f out/index.html ] || [ "${E2E_REBUILD:-0}" = 1 ]; then
  rm -rf .next out && API_URL="http://localhost:$API_PORT" npx next build >"$LOGS/build.log" 2>&1
fi
API_URL="http://localhost:$API_PORT" setsid npx next start -p "$WEB_PORT" >"$LOGS/web.log" 2>&1 & pids+=($!)

for url in "http://localhost:$API_PORT/docs" "http://localhost:$WEB_PORT/"; do   # wait until both answer
  for i in $(seq 60); do curl -sf -o /dev/null "$url" && break; sleep 1
    [ "$i" = 60 ] && { echo "not up: $url"; tail -n 50 "$LOGS"/*.log; exit 1; }; done
done
# E2E_SCRIPTS: run only these (e.g. "refresh_recovery_real.js"); E2E_HOLD=1: keep the stack up afterwards (debugging)
for s in ${E2E_SCRIPTS:-recalls_real.js followups_real.js tasks_real.js auth_real.js sessions_real.js staff_real.js refresh_real.js refresh_recovery_real.js imaging_real.js unsigned_real.js privacy_real.js access_real.js lost_answer_real.js intake_real.js arrivals_real.js front_desk_real.js join_charts_real.js claims_real.js payments_real.js statements_real.js prices_real.js second_insurer_real.js}; do
  # Each script is its own visitor: together they pass the real limit of 30 sign-ins per address in 15 minutes. The limit
  # itself stays on, and auth_real.js tests it within its own run. So do the used codes: a script cannot know that the one
  # before it signed the same account in during this half minute.
  psql "$OWNER" -q -v ON_ERROR_STOP=1 -c 'DELETE FROM auth_attempts; DELETE FROM auth_lockouts; DELETE FROM totp_used'
  # a script is ONE clinic day (the test clinics' day is UTC): begun just before midnight, a patient signed "today" is off the schedule a moment later. So it waits for the new day (4 minutes at most)
  left=$((86400 - $(date +%s) % 86400)); [ $left -gt 240 ] || { echo "waiting $left s for the new day"; sleep $((left + 2)); }
  E2E_WEB="http://localhost:$WEB_PORT" E2E_OWNER_URL="$OWNER" node "$WEB/e2e/$s"
done
[ "${E2E_HOLD:-0}" = 1 ] && { echo "stack up (E2E_JWT_SECRET=$E2E_JWT_SECRET)"; sleep infinity; }
true
