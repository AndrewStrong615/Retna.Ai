#!/usr/bin/env bash
# Recompute every blob named in PROPOSED_APPROVAL.json from the repository itself and compare. Read-only; approves nothing.
# usage: verify_blobs.sh [pr76-ref]     default: origin/claude/project-thread-6mglv0 (fetch it first). Run from anywhere in the repo.
set -u
cd "$(git rev-parse --show-toplevel)"
PR76=${1:-origin/claude/project-thread-6mglv0}
F=ehr/evaluations/ophthalmology_scribe/proposed/pr75/PROPOSED_APPROVAL.json
bad=0
python3 - "$F" <<'P' > /tmp/verify_blobs.$$
import json, sys
d = json.load(open(sys.argv[1]))
for rel, v in d["approved_updates"].items(): print("work", rel, v[0]["blob"])
for rel, v in d["combined_with_pr76_only_if_pr76_merges"].items():
    if rel.startswith("ehr/"): print("pr76", rel, v[0]["blob"])
P
while read -r where rel want; do
  if [ "$where" = work ]; then got=$(git hash-object "$rel"); else got=$(git rev-parse "$PR76:$rel" 2>/dev/null || echo MISSING); fi
  if [ "$got" = "$want" ]; then echo "ok        $where $rel $want"; else echo "MISMATCH  $where $rel proposed=$want actual=$got"; bad=1; fi
done < /tmp/verify_blobs.$$
rm -f /tmp/verify_blobs.$$
echo "PR 76 ref $PR76 = $(git rev-parse --short "$PR76")"
exit $bad
