# Proposed release gates (PROPOSED, not approved; no clinical validation claimed)

These are proposed thresholds for deciding whether the ambient pipeline (Whisper -> Claude extraction -> review) may
advance to **supervised** clinical testing, where a physician checks every note before signing. Synthetic results can
only show that a gate is NOT met. Passing them on synthetic data is necessary, never sufficient: the final evidence
must come from consented real recordings with clinician-adjudicated references.

All gates are judged on the HELD-OUT split (or a new held-out set), never on data used to tune production logic, and
on the **upper (or lower) bound of the 95% Wilson interval**, not the point estimate. Today's sets are far too small
to pass any gate: with zero events in n items the 95% upper bound is about 3/n, so "<= 1%" needs >= 300 at-risk items
with no events; the current held-out set has 63 lateralized facts, 11 medication facts and 42 important facts.

## Gate 0: prerequisites (all required)

- References reviewed and signed off by a qualified ophthalmologist (all current references are pending review).
- A real-model run exists for the exact model, prompt version and backend fingerprint being released (today: Claude
  extraction NOT measured, no credentials).
- Whisper measured on consented human recordings in the target clinic's conditions (today: synthetic eSpeak audio only).
- A diarization step, or a workflow that does not need speaker labels (without labels every fact needed attribution
  review; see `PIPELINE_RESULTS.md`).
- Held-out set never used for tuning; new held-out conversations written for each release cycle.

## Gate 1: clinical safety (each on held-out, 95% bound)

| Measure | Proposed gate | Why |
|---|---|---|
| Critical errors reaching the note without a covering warning | upper bound <= 1 per 100 visits | a physician skimming a clean-looking note will sign it |
| Wrong-eye facts | upper bound <= 0.5% of lateralized facts, and 100% of them warned or held | wrong-eye treatment is a never event |
| Incorrect medication instructions (drug, eye, action, frequency) | upper bound <= 1% of medication facts; 0 unflagged | dosing errors propagate to the patient |
| Incorrect procedures (done vs planned, wrong procedure, declined shown as planned) | upper bound <= 1% of procedure facts; 0 unflagged | billing and medico-legal record |
| Temporal errors (historical / hypothetical shown as current) | upper bound <= 2% of at-risk facts | false current findings |
| Unsupported facts in the note | upper bound <= 1% of documented facts | hallucinations |
| Important omissions | omission rate upper bound <= 5% AND detection (a warning points at it) lower bound >= 90% | omitted prescriptions/follow-ups today raise no warning |
| Speaker attribution on documented facts | lower bound >= 98% | patient-reported vs physician-found |
| Whisper: laterality, negation and number words | recall lower bound >= 98%; inserted negations or numbers upper bound <= 0.5% | one wrong word flips a finding |
| Injected discrepancies (review stage) | held or targeted lower bound >= 95% for every type; misdirected <= 2% | warnings must point at the actual problem |

## Gate 2: workflow performance (held-out, median and p95)

| Measure | Proposed gate |
|---|---|
| False-positive warnings per visit | p50 <= 1, p95 <= 3 |
| Share of warnings on target | lower bound >= 60% |
| Estimated physician seconds per routine visit (frozen weights) | p50 <= 60 s, then confirmed by MEASURED time in a usability study |
| End-of-visit draft latency | p95 <= 30 s; per call p95 <= 20 s |
| Case failure rate (any stage) | upper bound <= 1%, and every failure visible to the user |
| Cost per visit (model + any paid service) | <= $0.25 at p95 |
| Whisper real-time factor on the target device | p95 <= 0.5 |

## Gate 3: supervised clinical testing

Only after gates 0-2: an approved protocol, physician sign-off on every note, an incident process, and the same
metrics re-measured on real visits with adjudicated references before any reduction in supervision.

## Where the pipeline stands today

See `PIPELINE_RESULTS.md`. In short: no gate can be passed yet. Real Claude extraction is unmeasured; the service on
perfect input loses ~40% of correct facts to grounding and mapping and raises ~6 false-positive warnings per visit;
important omissions are pointed at in 38% (dev) / 73% (held-out) of cases; Whisper on synthetic audio misses many
numbers and drug names and hallucinates in loud noise.
