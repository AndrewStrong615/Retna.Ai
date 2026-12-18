# Ambient clinical intelligence (drafts only)

Turns an ordinary physician–patient conversation, as an ordered stream of transcript segments, into a structured
ophthalmology **draft**: chief complaint, HPI, history, symptoms, medications, allergies, exam by eye, measurements,
imaging, assessment, plan, proposed orders/prescriptions, follow-up and patient instructions. Every fact carries the
transcript quote it came from, who said it, and when in time it applies (current / historical / planned /
hypothetical / completed). The result also contains a `scribe.ScribeResult`, checked by the existing
`scribe.review()` and `scribe.check()`, so it plugs into the same physician review and signing path as dictation.

**Drafts only.** Nothing in this package signs, bills, orders, prescribes, confirms a discrepancy, or writes to the
database. `AmbientDraft.draft_only` is the literal `true`. Every blocking issue becomes a `ReviewItem` that the
physician must resolve through the existing signing review.

## Simulated vs real AI: read this first

| Provider | `AMBIENT_PROVIDER` | What it is |
|---|---|---|
| `simulated` (default) | `simulated` | A hand-written **rule/keyword extractor** (`rules.py`, `lexicon.py`). Deterministic, offline, free. It exists so the contracts, streaming, consent, reconciliation, safety rules and tests run without a paid model. **It is not AI and its test results are not evidence of real conversation understanding.** Output is labelled `processing.simulated = true`, `model = "ambient rule extractor (simulated, not AI)"`. Refused in `APP_MODE=production`. |
| `anthropic` | `anthropic` | Claude through the existing provider pattern (`claude.py`: structured outputs via `client.beta.messages.parse`, model `AMBIENT_MODEL` or `SCRIBE_MODEL`, default `claude-sonnet-5-5`). Transcript is de-identified first (`app.deid.mask`). Every returned fact must quote the utterance verbatim or it is dropped (`unverified_facts_dropped`). **Refuses to run unless `AMBIENT_ALLOW_PAID_CALLS=1`.** No fallback to `simulated` on error. Never run on real input in this PR: its accuracy is **not evaluated**. |

Both extractors produce the same per-utterance `Extraction`; everything after that (cross-utterance reconciliation,
corrections, contradictions, ScribeResult, review) is shared, deterministic code.

## Run it

From `ehr/backend` (no database needed):

    python -m pytest tests/ambient -q                     # 180 tests
    python -m app.ambient process tests/ambient/conversations/14_correction_spoken_eye.json
    python -m app.ambient process my_input.json --out draft.json
    python -m app.ambient bench                           # timing (simulated)
    python -m app.ambient cost [--model claude-opus-5-5]  # token/cost estimate, no call made
    python -m app.ambient schema                          # regenerate schema/*.json

In Python:

    from app.ambient import session, extractors, contracts
    s = session.AmbientSession("enc-1", extractors.default_extractor(), contracts.EncounterContext())
    s.give_consent("patient", "verbal")
    s.ingest([contracts.Segment(id="s1", speaker="physician", text="Pressure is 18 in the right eye.",
                                start_ms=0, end_ms=1800, final=True)])
    draft = s.draft()          # AmbientDraft; call again after more segments (incremental)

## Files

| File | Role |
|---|---|
| `contracts.py` | Versioned input/output models (input 1.0/1.1/1.2, output 1.2). See CONTRACT.md. |
| `schema/` | JSON Schema of input 1.2 and output 1.2 (a test checks they match the code). |
| `transcript.py` | Segment store: duplicates, retries, out-of-order, late corrections, segment revision ordering, provisional text, fragment joining. |
| `session.py` | Consent state machine (consent, pause, resume, stop, discard, withdraw), thread-safe incremental drafting (generation tokens, atomic snapshots, regeneration), snapshot/restore (whole transcript store + checksum; older snapshots get a blocking issue); `process()` one-shot. |
| `safety.py` | Clause-level procedure events (done this visit / earlier / by another provider / almost / considered / recommended / scheduled / canceled / declined / conditional; `procedure_event`, `completion_supported_at`, `imaging_event`: earlier / outside / hearsay / counterfactual / comparison); used by the extractor, grounding and billing. |
| `grounding.py` | Checks every provider fact's value, eye, structure, negation, medication details and time against its quoted clause; unsupported facts are quarantined. |
| `rules.py`, `lexicon.py` | Simulated per-utterance extractor (keyword rules, labelled as such). |
| `claude.py` | Real provider extractor (Claude structured outputs, quote verification, paid-call guard). |
| `extractors.py` | Chooses the extractor from `AMBIENT_PROVIDER`; `ensure_allowed()` refuses simulation in production for every entry point. |
| `reconcile.py` | Cross-utterance logic: speaker → source, Q&A pairing, eye corrections, spoken corrections, contradictions, omissions, ScribeResult, billing suggestion, review. |
| `privacy.py` | Errors that never carry transcript text; `log()` that only accepts safe scalars. |
| `router.py` | Optional FastAPI router (`make_router(auth, extractor_factory)`), **not mounted**. See INTEGRATION.md. |
| `bench.py` | `bench()` and `cost()` behind the CLI. |

See also CONTRACT.md (interfaces), INTEGRATION.md (exact shared-file changes for a later PR), RESULTS.md
(measurements, cost method, known limitations), and `tests/ambient/README.md` (test corpus).
