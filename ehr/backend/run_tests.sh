#!/usr/bin/env bash
# The whole backend suite, in parallel: one group of test files per PostgreSQL server, so no two groups ever share a
# database. Every test file under tests/ lands in exactly one group (a new file needs no entry anywhere).
#   EHR_TEST_ADMIN_URLS="postgresql://postgres:postgres@localhost:5432/postgres postgresql://...:5441/postgres" bash run_tests.sh
# With one server it is the plain `pytest`. Fails if any group fails; each group's full log is printed.
set -uo pipefail
cd "$(dirname "$0")"
read -ra URLS <<<"${EHR_TEST_ADMIN_URLS:-${EHR_TEST_ADMIN_URL:?a Postgres superuser URL}}"
LOGS=$(mktemp -d); export APP_MODE=test PYTHONPATH=. PYTHONUNBUFFERED=1
# longest files first, dealt out like cards: the groups end up about equally long
find tests -name 'test_*.py' -print0 | xargs -0 wc -l | awk '$2 != "total"' | sort -k1,1nr -k2 | awk '{print $2}' >"$LOGS/files"
pids=()
for i in "${!URLS[@]}"; do
  mapfile -t files < <(awk -v n="${#URLS[@]}" -v i="$i" 'NR % n == i' "$LOGS/files")
  EHR_TEST_ADMIN_URL=${URLS[$i]} python -m pytest -v -p no:cacheprovider -o faulthandler_timeout=120 "${files[@]}" >"$LOGS/$i.log" 2>&1 &
  pids+=($!)
done
bad=0
for i in "${!pids[@]}"; do
  wait "${pids[$i]}" || bad=1
  echo "::group::tests, group $((i + 1))"; cat "$LOGS/$i.log"; echo "::endgroup::"
done
grep -hE '^(FAILED|ERROR) ' "$LOGS"/*.log
tail -qn 1 "$LOGS"/[0-9]*.log
exit $bad
