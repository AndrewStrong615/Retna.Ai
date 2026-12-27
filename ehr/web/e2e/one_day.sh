#!/usr/bin/env bash
# A browser script is ONE clinic day (the test clinics and the demo there have UTC days). Begun just before midnight, a patient signed "today" is off the schedule a moment later,
# and the demo starts its new day in the middle of a check. So a script that would begin in the last 4 minutes of the day waits for the new one. (demo_rollover.js tests the change of day with a clock of its own.)
left=$((86400 - $(date +%s) % 86400))
[ $left -gt 240 ] || { echo "waiting $left s for the new day"; sleep $((left + 2)); }
