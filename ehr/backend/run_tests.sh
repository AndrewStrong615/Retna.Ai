#!/usr/bin/env bash
# The whole backend suite, in parallel: one group of test files per PostgreSQL server, so no two groups ever share a
# database. Every test file under tests/ lands in exactly one group (a new file needs no entry anywhere).
#   EHR_TEST_ADMIN_URLS="postgresql://postgres:postgres@localhost:5432/postgres postgresql://...:5441/postgres" bash run_tests.sh
# With one server it is the plain `pytest`. Fails if any group fails; each group's full log is printed.
set -uo pipefail
cd "$(dirname "$0")"
read -ra URLS <<<"${EHR_TEST_ADMIN_URLS:-${EHR_TEST_ADMIN_URL:?a Postgres superuser URL}}"
[ "${#URLS[@]}" -gt 0 ] || { echo "no Postgres server given"; exit 1; }
LOGS=$(mktemp -d); export APP_MODE=test PYTHONPATH=. PYTHONUNBUFFERED=1
# longest files first, dealt out like cards: the groups end up about equally long
find tests -name 'test_*.py' -print0 | xargs -0 wc -l | awk '$2 != "total"' | sort -k1,1nr -k2 | awk '{print $2}' >"$LOGS/files"
# the tests that time the code run alone, once the groups are done: beside them they would time how busy the machine is
TIMED=(tests/test_unchanged.py::test_long_and_odd_input_is_quick
  tests/test_scribe_review.py::test_review_is_fast_enough_to_be_invisible
  tests/test_agreement.py::test_a_very_long_assessment_is_judged_quickly
  tests/test_said_risks.py::test_a_long_dictation_is_read_quickly
  tests/test_directions.py::test_long_dictation_without_punctuation_stays_fast
  tests/test_exam_details.py::test_long_and_odd_input_is_quick
  tests/test_normal_exam.py::test_long_and_odd_input_is_quick
  tests/test_said_findings.py::test_long_and_odd_input_is_quick
  tests/test_two_eyes.py::test_long_and_odd_input_is_quick
  tests/test_left_out.py::test_long_and_odd_input_is_quick
  tests/test_drug_safety.py::test_long_and_odd_input_is_quick
  tests/test_diagnosis_search.py::test_a_very_long_assessment_answers_in_time
  tests/test_test_results.py::test_long_and_odd_input_is_quick
  tests/test_refraction.py::test_long_dictations_take_no_time
  tests/test_calls.py::test_odd_input_is_quick
  tests/test_plan_lines.py::test_long_and_odd_input_is_quick
  tests/test_papers.py::test_long_and_odd_input_is_quick
  tests/test_told_meds.py::test_long_and_odd_input_is_quick
  tests/test_bring_over.py::test_ten_thousand_patients_are_quick
  tests/ambient/test_review_round12.py::test_ingest_cost_does_not_grow_with_the_length_of_the_visit
  tests/ambient/test_review_round12.py::test_a_draft_with_nothing_new_is_served_from_the_last_one
  tests/ambient/test_review_round12.py::test_untimed_segments_are_joined_and_ingest_stays_cheap)
pids=()
for i in "${!URLS[@]}"; do
  mapfile -t files < <(awk -v n="${#URLS[@]}" -v i="$i" 'NR % n == i' "$LOGS/files")
  EHR_TEST_ADMIN_URL=${URLS[$i]} python -m pytest -v -p no:cacheprovider -o faulthandler_timeout=120 "${TIMED[@]/#/--deselect=}" "${files[@]}" >"$LOGS/$i.log" 2>&1 &
  pids+=($!)
done
bad=0
for i in "${!pids[@]}"; do
  wait "${pids[$i]}" || bad=1
  echo "::group::tests, group $((i + 1))"; cat "$LOGS/$i.log"; echo "::endgroup::"
done
EHR_TEST_ADMIN_URL=${URLS[0]} python -m pytest -v -p no:cacheprovider "${TIMED[@]}" >"$LOGS/timed.log" 2>&1 || bad=1
cat "$LOGS/timed.log"
grep -hE '^(FAILED|ERROR) ' "$LOGS"/*.log
tail -qn 1 "$LOGS"/*.log
exit $bad
