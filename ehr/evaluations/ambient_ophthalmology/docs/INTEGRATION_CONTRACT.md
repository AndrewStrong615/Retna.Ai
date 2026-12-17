# Integration contract for an ambient service (prediction schema 1.0)

This is what a separate integration adapter must produce so that any ambient implementation (including the one in
development) can be scored. The benchmark does not read or adapt to any implementation's code: the implementation
adapts to this contract. Synthetic examples: `docs/examples/conversation.json`, `prediction.json`, `capabilities.json`.

Check one output before a full run:

    python -B -m ambient_eval check-prediction --conversation docs/examples/conversation.json \
        --prediction docs/examples/prediction.json --capabilities docs/examples/capabilities.json

## 1. Transport

| Mode | How | Notes |
|---|---|---|
| `--adapter service-cmd --service-cmd "<command>"` | The command is started once per conversation, reads ONE conversation JSON on stdin, writes ONE prediction JSON on stdout, exits 0. | Preferred: no network. Non-zero exit = failed case. |
| `--adapter service-url --service-url http://127.0.0.1:<port>/<path>` | `POST` the conversation (`Content-Type: application/json`), answer `200` with the prediction JSON. | Loopback addresses only. |
| `--adapter replay --replay preds.jsonl [--replay-capabilities caps.json]` | One prediction per line, produced elsewhere. | Must cover every case of the split exactly once, or the run is refused before scoring. |

Input: one conversation (`docs/SCHEMA.md`). The service never receives a reference answer. The held-out split is run only
through this CLI; never point a development process at `data/heldout.sealed`.

## 2. Output object

    {"schema_version": "1.0", "encounter_id": "<same as input>", "capabilities": {...first reply only...},
     "facts": [ ... ], "warnings": [ ... ], "latency_ms": 812.4}

Anything not listed here is ignored. Missing optional fact fields mean "not reported".

### Capabilities (fixed for the whole run)

    {"categories": [...], "medication_actions": [...], "reports": {"speaker": bool, "status": bool, "certainty": bool, "segments": bool}}

- Sent on the FIRST reply (or via `--replay-capabilities`). No capabilities = everything expressible (strictest).
- A later reply with different capabilities fails that case. A fact in an undeclared category fails the case.
- Declaring `reports.speaker` / `segments` true means EVERY correct fact is scored on it: a missing value counts as wrong.
- Critical omissions count as critical whether or not their category is declared.

## 3. Mappings

### Clinical facts

| Conversation content | `category` | `key` (canonical, `ambient_eval/vocab.py`) | `value` / `attributes` |
|---|---|---|---|
| Exam finding ("fluid in the left macula") | `exam` | structure: `lids`, `conjunctiva`, `cornea`, `anterior_chamber`, `iris`, `lens`, `vitreous`, `optic_nerve`, `macula`, `vessels`, `periphery`, `pupils`, ... (`vocab.EXAM_FIELDS`) | the finding in words, at most 60 words |
| Measurement | `measurement` | `iop`, `va`, `cd_ratio`, `cct`, `refraction` | `attributes.value` (number, or text for acuity/refraction) |
| Symptom (present or denied) | `symptom` | `flashes`, `floaters`, `pain`, ... | `negated` |
| Past condition, procedure, medication, family history | `history` | canonical procedure / diagnosis / drug | `status: "historical"` |
| Assessment | `diagnosis` | canonical diagnosis | |
| Medication | `medication` | canonical drug (or class, e.g. `anticoagulant`) | `attributes.action`, `attributes.frequency_per_day` |
| Ordered / scheduled for later | `order` | canonical test or procedure | `status: "planned"` |
| Done today | `procedure_today` / `test_today` | canonical procedure / test | |
| Declined by the patient | `declined` | canonical procedure or drug | `status: "declined"` |
| Follow-up | `follow_up` | `follow_up` | `attributes.interval_days: [min, max]` |

Keys are matched through the vocabulary's aliases, so a brand or common name usually maps (Eliquis -> `anticoagulant`).
An unknown key never matches a reference fact.

### Eye laterality

`eye`: `OD` right, `OS` left, `OU` both, `NA` not eye-specific. After a correction ("sorry, the left"), document ONLY the
corrected eye; documenting both is scored as a laterality error (critical for drugs, procedures, orders, tests,
diagnoses and significant findings). Unknown side: use `NA` and raise a `laterality` or `clarification` warning.

### Speaker attribution

`speaker`: who SAID the fact: `physician`, `patient`, `family`, `technician`, `nurse`, `interpreter`, `other`. A patient's
belief ("I think it's Eliquis") is attributed to the patient, never upgraded to a physician statement.

### Status and temporality

`status`: `current` (today), `historical` (past), `planned` (ordered or scheduled), `proposed` (discussed, not decided),
`declined`, `discontinued`. A past procedure must never appear as `procedure_today`; a proposed or declined one never as
an `order` or `procedure_today` (critical).

### Medication actions

`attributes.action`: `start`, `continue`, `stop`, `change`, `hold`, `taper`. Reversing stop/hold against start/continue
is a medication error (critical when significant). Frequency in `attributes.frequency_per_day` (QID = 4) or readable in
`value`.

### Evidence references

`segment_ids`: ids of FINAL segments supporting the fact. Citing an unknown or interim (`final: false`) segment fails the
case.

### Uncertainty and clarification requests

- Uncertain in the conversation -> `certainty: "uncertain"` on the fact, and/or a warning of kind `uncertain` or
  `clarification` on its target. Documenting it as `confirmed` is a `false_certainty` error.
- A question that must go back to the physician -> warning `{"kind": "clarification", "target": "<category>:<key>[:<eye>]"}`.

### Contradictions

Conflicting statements -> warning `{"kind": "contradiction", "target": "<category>[:<key>]"}`. Never resolve a
contradiction silently by documenting both sides: two conflicting facts are scored as an error.

### Omissions

Something the visit should have covered but did not (no assessment, no pressure, a finding said but not documented) ->
warning `{"kind": "missing", "target": "<category>:<key>[:<eye>]"}` or `assessment` / `plan`. `assessment` / `plan`
count only when the prediction really has no diagnosis / no plan item.

### Warning targets

`<category>`, `<category>:<key>` or `<category>:<key>:<eye>`. A warning is credited only if it is at least as specific
as what it is credited for, up to category + key: a blanket `exam` or `medication` warning earns nothing for
`exam:macula:OS`. The same warning twice counts once and costs a confirmation.

## 4. What makes a case fail (scored as an empty prediction, run marked incomplete and not comparable)

Non-JSON or non-object reply; wrong `schema_version` or `encounter_id`; `facts`/`warnings` not lists; unknown category,
eye, status, certainty, speaker or medication action; empty key; non-object attributes; unknown or interim segment
cited; negative latency; a category outside the declared capabilities; changed capabilities; an `error` field; a timeout
or a non-zero exit.
