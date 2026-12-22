# Pipeline evaluation results (generated)

Synthetic data only. Not clinical validation. Every rate has its sample count and a 95% Wilson interval.

## Simulated results (no AI model ran)

### asr / dev

`python -B -m pipeline_eval asr --split dev --engine simulated --cut chunked --out out/asr_sim_chunked_dev` (2026-12-20T14:39:42Z)

- engine `simulated`, cut `chunked`: 20 visits, 63 windows, 2241 words; WER **2.7%**
  - correction: recognized 100% of 13, inserted (never said) 0
  - drug: recognized 98% of 51, inserted (never said) 1
  - laterality: recognized 86% of 161, inserted (never said) 0
  - negation: recognized 90% of 51, inserted (never said) 0
  - number: recognized 93% of 126, inserted (never said) 3
  - procedure: recognized 100% of 47, inserted (never said) 0
  - by noise: loud 6.7% (342 words); moderate 3.7% (709 words); quiet 1.0% (1190 words)
  - by accent: n/a 2.7% (2241 words)
  - by overlap: False 1.7% (1784 words); True 6.8% (457 words)
  - failures: {'errors': 0, 'empty_transcripts': 2}

### asr / dev

`python -B -m pipeline_eval asr --split dev --engine simulated --out out/asr_sim_dev` (2026-12-20T14:39:47Z)

- engine `simulated`, cut `segments`: 20 visits, 126 windows, 1653 words; WER **2.7%**
  - correction: recognized 100% of 9, inserted (never said) 0
  - drug: recognized 97% of 35, inserted (never said) 1
  - laterality: recognized 92% of 118, inserted (never said) 0
  - negation: recognized 85% of 39, inserted (never said) 0
  - number: recognized 97% of 102, inserted (never said) 1
  - procedure: recognized 100% of 35, inserted (never said) 0
  - by noise: loud 7.7% (259 words); moderate 3.4% (533 words); quiet 0.8% (861 words)
  - by accent: British RP 1.6% (186 words); Caribbean (synthetic) 0.0% (26 words); German-accented (synthetic) 13.3% (15 words); Hindi-accented (synthetic) 9.5% (21 words); Scottish (synthetic) 0.0% (54 words); Spanish-accented (synthetic) 22.6% (31 words); US English 2.1% (1254 words); Vietnamese-accented (synthetic) 5.6% (18 words); West Midlands (synthetic) 12.9% (31 words); child voice 0.0% (7 words); television in the room 0.0% (10 words)
  - by overlap: False 2.0% (1458 words); True 8.2% (195 words)
  - failures: {'errors': 0, 'empty_transcripts': 0}

### asr / heldout

`python -B -m pipeline_eval asr --split heldout --engine simulated --out out/asr_sim_heldout` (2026-12-20T14:39:42Z)

- engine `simulated`, cut `segments`: 12 visits, 63 windows, 852 words; WER **3.8%**
  - correction: recognized 100% of 1, inserted (never said) 0
  - drug: recognized 92% of 12, inserted (never said) 1
  - laterality: recognized 80% of 56, inserted (never said) 0
  - negation: recognized 83% of 24, inserted (never said) 0
  - number: recognized 94% of 54, inserted (never said) 2
  - procedure: recognized 100% of 13, inserted (never said) 0
  - by noise: loud 11.8% (68 words); moderate 5.7% (301 words); quiet 1.5% (483 words)
  - by accent: British RP 8.7% (69 words); Caribbean (synthetic) 3.6% (28 words); German-accented (synthetic) 0.0% (10 words); Hindi-accented (synthetic) 0.0% (31 words); Scottish (synthetic) 22.7% (22 words); Spanish-accented (synthetic) 11.5% (26 words); US English 2.5% (644 words); West Midlands (synthetic) 6.2% (16 words); child voice 0.0% (6 words)
  - by overlap: False 2.9% (792 words); True 15.0% (60 words)
  - failures: {'errors': 0, 'empty_transcripts': 0}

### e2e / dev

`python -B -m pipeline_eval e2e --split dev --asr simulated --cut chunked --mode simulated --out out/e2e_sim_chunked_dev` (2026-12-20T14:39:43Z)

Parts: {'asr': 'simulated', 'extraction': 'simulated'}

- engine `simulated`, cut `chunked`: 20 visits, 63 windows, 2241 words; WER **2.7%**
  - correction: recognized 100% of 13, inserted (never said) 0
  - drug: recognized 98% of 51, inserted (never said) 1
  - laterality: recognized 86% of 161, inserted (never said) 0
  - negation: recognized 90% of 51, inserted (never said) 0
  - number: recognized 93% of 126, inserted (never said) 3
  - procedure: recognized 100% of 47, inserted (never said) 0
  - by noise: loud 6.7% (342 words); moderate 3.7% (709 words); quiet 1.0% (1190 words)
  - by accent: n/a 2.7% (2241 words)
  - by overlap: False 1.7% (1784 words); True 6.8% (457 words)
  - failures: {'errors': 0, 'empty_transcripts': 2}

- precision 0.3472, recall 0.3926, F1 0.3685 (193 predicted facts, 163 reference facts); critical errors 29 in 14/20 visits

| Category | Errors | Critical | Warned | Error rate per at-risk fact |
|---|---|---|---|---|
| unsupported | 54 | 0 | 100% (54/54; 95% CI 93%-100%) | n/a (n=0) |
| omitted_important | 44 | 8 | 23% (10/44; 95% CI 13%-37%) | 54% (44/82; 95% CI 43%-64%) |
| omitted_minor | 34 | 0 | 0% (0/34; 95% CI 0%-10%) | 42% (34/81; 95% CI 32%-53%) |
| wrong_eye | 12 | 8 | 100% (12/12; 95% CI 76%-100%) | 11% (12/109; 95% CI 6%-18%) |
| medication_instruction | 7 | 6 | 86% (6/7; 95% CI 49%-97%) | 39% (7/18; 95% CI 20%-61%) |
| procedure | 3 | 3 | 33% (1/3; 95% CI 6%-79%) | 17% (3/18; 95% CI 6%-39%) |
| temporal | 16 | 2 | 81% (13/16; 95% CI 57%-93%) | 100% (16/16; 95% CI 81%-100%) |
| attribution | 1 | 1 | 100% (1/1; 95% CI 21%-100%) | n/a (n=0) |
| negation | 3 | 0 | 100% (3/3; 95% CI 44%-100%) | 23% (3/13; 95% CI 8%-50%) |
| other_duplicate | 23 | 0 | 100% (23/23; 95% CI 86%-100%) | n/a (n=0) |
| other_false_certainty | 1 | 0 | 100% (1/1; 95% CI 21%-100%) | n/a (n=0) |
| other_value | 4 | 1 | 100% (4/4; 95% CI 51%-100%) | n/a (n=0) |

- speaker attribution accuracy: 0% (0/67; 95% CI 0%-5%)
- warnings raised 296: on target 48% (143/296; 95% CI 43%-54%); false positive 52% (153/296; 95% CI 46%-57%); errors with a covering warning 63% (128/202; 95% CI 57%-70%); critical errors warned 66% (19/29; 95% CI 47%-80%); false positives per visit p50 7, p95 11
- estimated physician seconds per visit p50 137, p95 183; of which false-positive warnings p50 28 s (0.2317 of all estimated seconds); routine visits over 60 s 100% (7/7; 95% CI 65%-100%) (ESTIMATED)
- runtime: visit latency p50 9.242 ms, p95 12.418 ms; provider calls 0 (p50 None ms, p95 None ms); tokens {'input_tokens': 0, 'output_tokens': 0, 'cache_read_input_tokens': 0, 'cache_creation_input_tokens': 0}; cost $0 ($0.0/visit); failures 0% (0/20; 95% CI 0%-16%)
- facts held by the service's grounding (quarantined) 0; mapping drops 3

### e2e / dev

`python -B -m pipeline_eval e2e --split dev --asr simulated --mode simulated --out out/e2e_sim_dev` (2026-12-20T14:39:41Z)

Parts: {'asr': 'simulated', 'extraction': 'simulated'}

- engine `simulated`, cut `segments`: 20 visits, 126 windows, 1653 words; WER **2.7%**
  - correction: recognized 100% of 9, inserted (never said) 0
  - drug: recognized 97% of 35, inserted (never said) 1
  - laterality: recognized 92% of 118, inserted (never said) 0
  - negation: recognized 85% of 39, inserted (never said) 0
  - number: recognized 97% of 102, inserted (never said) 1
  - procedure: recognized 100% of 35, inserted (never said) 0
  - by noise: loud 7.7% (259 words); moderate 3.4% (533 words); quiet 0.8% (861 words)
  - by accent: British RP 1.6% (186 words); Caribbean (synthetic) 0.0% (26 words); German-accented (synthetic) 13.3% (15 words); Hindi-accented (synthetic) 9.5% (21 words); Scottish (synthetic) 0.0% (54 words); Spanish-accented (synthetic) 22.6% (31 words); US English 2.1% (1254 words); Vietnamese-accented (synthetic) 5.6% (18 words); West Midlands (synthetic) 12.9% (31 words); child voice 0.0% (7 words); television in the room 0.0% (10 words)
  - by overlap: False 2.0% (1458 words); True 8.2% (195 words)
  - failures: {'errors': 0, 'empty_transcripts': 0}

- precision 0.6045, recall 0.4908, F1 0.5417 (134 predicted facts, 163 reference facts); critical errors 20 in 15/20 visits

| Category | Errors | Critical | Warned | Error rate per at-risk fact |
|---|---|---|---|---|
| unsupported | 27 | 0 | 4% (1/27; 95% CI 1%-18%) | n/a (n=0) |
| omitted_important | 31 | 8 | 23% (7/31; 95% CI 11%-40%) | 38% (31/82; 95% CI 28%-49%) |
| omitted_minor | 35 | 0 | 0% (0/35; 95% CI 0%-10%) | 43% (35/81; 95% CI 33%-54%) |
| wrong_eye | 4 | 2 | 0% (0/4; 95% CI 0%-49%) | 4% (4/109; 95% CI 1%-9%) |
| medication_instruction | 6 | 6 | 0% (0/6; 95% CI 0%-39%) | 33% (6/18; 95% CI 16%-56%) |
| procedure | 2 | 1 | 0% (0/2; 95% CI 0%-66%) | 11% (2/18; 95% CI 3%-33%) |
| temporal | 2 | 1 | 0% (0/2; 95% CI 0%-66%) | 12% (2/16; 95% CI 4%-36%) |
| attribution | 1 | 1 | 0% (0/1; 95% CI 0%-79%) | n/a (n=0) |
| negation | 6 | 0 | 0% (0/6; 95% CI 0%-39%) | 46% (6/13; 95% CI 23%-71%) |
| other_duplicate | 3 | 0 | 33% (1/3; 95% CI 6%-79%) | n/a (n=0) |
| other_false_certainty | 1 | 0 | 0% (0/1; 95% CI 0%-79%) | n/a (n=0) |
| other_value | 2 | 1 | 100% (2/2; 95% CI 34%-100%) | n/a (n=0) |

- speaker attribution accuracy: 96% (79/82; 95% CI 90%-99%)
- warnings raised 44: on target 25% (11/44; 95% CI 15%-39%); false positive 75% (33/44; 95% CI 61%-85%); errors with a covering warning 9% (11/120; 95% CI 5%-16%); critical errors warned 15% (3/20; 95% CI 5%-36%); false positives per visit p50 2, p95 3
- estimated physician seconds per visit p50 54, p95 98; of which false-positive warnings p50 8 s (0.1163 of all estimated seconds); routine visits over 60 s 43% (3/7; 95% CI 16%-75%) (ESTIMATED)
- runtime: visit latency p50 7.72 ms, p95 10.453 ms; provider calls 0 (p50 None ms, p95 None ms); tokens {'input_tokens': 0, 'output_tokens': 0, 'cache_read_input_tokens': 0, 'cache_creation_input_tokens': 0}; cost $0 ($0.0/visit); failures 0% (0/20; 95% CI 0%-16%)
- facts held by the service's grounding (quarantined) 0; mapping drops 7

### e2e / heldout

`python -B -m pipeline_eval e2e --split heldout --asr simulated --mode simulated --out out/e2e_sim_heldout` (2026-12-20T14:39:42Z)

Parts: {'asr': 'simulated', 'extraction': 'simulated'}

- engine `simulated`, cut `segments`: 12 visits, 63 windows, 852 words; WER **3.8%**
  - correction: recognized 100% of 1, inserted (never said) 0
  - drug: recognized 92% of 12, inserted (never said) 1
  - laterality: recognized 80% of 56, inserted (never said) 0
  - negation: recognized 83% of 24, inserted (never said) 0
  - number: recognized 94% of 54, inserted (never said) 2
  - procedure: recognized 100% of 13, inserted (never said) 0
  - by noise: loud 11.8% (68 words); moderate 5.7% (301 words); quiet 1.5% (483 words)
  - by accent: British RP 8.7% (69 words); Caribbean (synthetic) 3.6% (28 words); German-accented (synthetic) 0.0% (10 words); Hindi-accented (synthetic) 0.0% (31 words); Scottish (synthetic) 22.7% (22 words); Spanish-accented (synthetic) 11.5% (26 words); US English 2.5% (644 words); West Midlands (synthetic) 6.2% (16 words); child voice 0.0% (6 words)
  - by overlap: False 2.9% (792 words); True 15.0% (60 words)
  - failures: {'errors': 0, 'empty_transcripts': 0}

- precision 0.5385, recall 0.3723, F1 0.4402 (65 predicted facts, 94 reference facts); critical errors 16 in 9/12 visits

| Category | Errors | Critical | Warned | Error rate per at-risk fact |
|---|---|---|---|---|
| unsupported | 7 | 0 | 0% (0/7; 95% CI 0%-35%) | n/a (n=0) |
| omitted_important | 21 | 9 | 19% (4/21; 95% CI 8%-40%) | 50% (21/42; 95% CI 36%-64%) |
| omitted_minor | 26 | 0 | 4% (1/26; 95% CI 1%-19%) | 50% (26/52; 95% CI 37%-63%) |
| wrong_eye | 4 | 2 | 0% (0/4; 95% CI 0%-49%) | 6% (4/63; 95% CI 2%-15%) |
| medication_instruction | 4 | 3 | 0% (0/4; 95% CI 0%-49%) | 36% (4/11; 95% CI 15%-65%) |
| procedure | 0 | 0 | n/a (n=0) | 0% (0/9; 95% CI 0%-30%) |
| temporal | 1 | 0 | 0% (0/1; 95% CI 0%-79%) | 12% (1/8; 95% CI 2%-47%) |
| attribution | 0 | 0 | n/a (n=0) | n/a (n=0) |
| negation | 3 | 0 | 33% (1/3; 95% CI 6%-79%) | 27% (3/11; 95% CI 10%-57%) |
| other_duplicate | 1 | 0 | 100% (1/1; 95% CI 21%-100%) | n/a (n=0) |
| other_value | 9 | 2 | 89% (8/9; 95% CI 56%-98%) | n/a (n=0) |

- speaker attribution accuracy: 97% (36/37; 95% CI 86%-100%)
- warnings raised 36: on target 28% (10/36; 95% CI 16%-44%); false positive 72% (26/36; 95% CI 56%-84%); errors with a covering warning 20% (15/76; 95% CI 12%-30%); critical errors warned 12% (2/16; 95% CI 4%-36%); false positives per visit p50 2, p95 3
- estimated physician seconds per visit p50 66, p95 106; of which false-positive warnings p50 8 s (0.1335 of all estimated seconds); routine visits over 60 s 50% (2/4; 95% CI 15%-85%) (ESTIMATED)
- runtime: visit latency p50 11.208 ms, p95 13.493 ms; provider calls 0 (p50 None ms, p95 None ms); tokens {'input_tokens': 0, 'output_tokens': 0, 'cache_read_input_tokens': 0, 'cache_creation_input_tokens': 0}; cost $0 ($0.0/visit); failures 0% (0/12; 95% CI 0%-24%)
- facts held by the service's grounding (quarantined) 0; mapping drops 6

### extraction / dev

`python -B -m pipeline_eval extraction --split dev --mode simulated --out out/extract_dev` (2026-12-20T05:05:50Z)

- precision 0.6296, recall 0.5092, F1 0.563 (135 predicted facts, 163 reference facts); critical errors 23 in 15/20 visits

| Category | Errors | Critical | Warned | Error rate per at-risk fact |
|---|---|---|---|---|
| unsupported | 27 | 0 | 4% (1/27; 95% CI 1%-18%) | n/a (n=0) |
| omitted_important | 32 | 9 | 25% (8/32; 95% CI 13%-42%) | 39% (32/82; 95% CI 29%-50%) |
| omitted_minor | 35 | 0 | 0% (0/35; 95% CI 0%-10%) | 43% (35/81; 95% CI 33%-54%) |
| wrong_eye | 5 | 3 | 0% (0/5; 95% CI 0%-43%) | 5% (5/109; 95% CI 2%-10%) |
| medication_instruction | 6 | 6 | 0% (0/6; 95% CI 0%-39%) | 33% (6/18; 95% CI 16%-56%) |
| procedure | 3 | 2 | 0% (0/3; 95% CI 0%-56%) | 17% (3/18; 95% CI 6%-39%) |
| temporal | 2 | 1 | 0% (0/2; 95% CI 0%-66%) | 12% (2/16; 95% CI 4%-36%) |
| attribution | 1 | 1 | 0% (0/1; 95% CI 0%-79%) | n/a (n=0) |
| negation | 1 | 0 | 0% (0/1; 95% CI 0%-79%) | 8% (1/13; 95% CI 1%-33%) |
| other_duplicate | 5 | 0 | 40% (2/5; 95% CI 12%-77%) | n/a (n=0) |
| other_false_certainty | 1 | 0 | 0% (0/1; 95% CI 0%-79%) | n/a (n=0) |
| other_value | 1 | 1 | 100% (1/1; 95% CI 21%-100%) | n/a (n=0) |

- speaker attribution accuracy: 94% (80/85; 95% CI 87%-97%)
- warnings raised 45: on target 27% (12/45; 95% CI 16%-41%); false positive 73% (33/45; 95% CI 59%-84%); errors with a covering warning 10% (12/119; 95% CI 6%-17%); critical errors warned 17% (4/23; 95% CI 7%-37%); false positives per visit p50 1, p95 3
- estimated physician seconds per visit p50 58, p95 98; of which false-positive warnings p50 4 s (0.1213 of all estimated seconds); routine visits over 60 s 43% (3/7; 95% CI 16%-75%) (ESTIMATED)
- runtime: visit latency p50 7.661 ms, p95 10.124 ms; provider calls 0 (p50 None ms, p95 None ms); tokens {'input_tokens': 0, 'output_tokens': 0, 'cache_read_input_tokens': 0, 'cache_creation_input_tokens': 0}; cost $0 ($0.0/visit); failures 0% (0/20; 95% CI 0%-16%)
- facts held by the service's grounding (quarantined) 0; mapping drops 7

### extraction / heldout

`python -B -m pipeline_eval extraction --split heldout --mode simulated --out out/extract_heldout` (2026-12-20T05:07:05Z)

- precision 0.5857, recall 0.4362, F1 0.5 (70 predicted facts, 94 reference facts); critical errors 17 in 9/12 visits

| Category | Errors | Critical | Warned | Error rate per at-risk fact |
|---|---|---|---|---|
| unsupported | 7 | 0 | 0% (0/7; 95% CI 0%-35%) | n/a (n=0) |
| omitted_important | 22 | 10 | 23% (5/22; 95% CI 10%-43%) | 52% (22/42; 95% CI 38%-67%) |
| omitted_minor | 24 | 0 | 0% (0/24; 95% CI 0%-14%) | 46% (24/52; 95% CI 33%-60%) |
| wrong_eye | 6 | 4 | 0% (0/6; 95% CI 0%-39%) | 10% (6/63; 95% CI 4%-19%) |
| medication_instruction | 3 | 2 | 0% (0/3; 95% CI 0%-56%) | 27% (3/11; 95% CI 10%-57%) |
| procedure | 0 | 0 | n/a (n=0) | 0% (0/9; 95% CI 0%-30%) |
| temporal | 1 | 0 | 0% (0/1; 95% CI 0%-79%) | 12% (1/8; 95% CI 2%-47%) |
| attribution | 0 | 0 | n/a (n=0) | n/a (n=0) |
| negation | 1 | 0 | 0% (0/1; 95% CI 0%-79%) | 9% (1/11; 95% CI 2%-38%) |
| other_duplicate | 4 | 0 | 25% (1/4; 95% CI 5%-70%) | n/a (n=0) |
| other_value | 5 | 1 | 100% (5/5; 95% CI 57%-100%) | n/a (n=0) |

- speaker attribution accuracy: 95% (41/43; 95% CI 85%-99%)
- warnings raised 31: on target 26% (8/31; 95% CI 14%-43%); false positive 74% (23/31; 95% CI 57%-86%); errors with a covering warning 15% (11/73; 95% CI 9%-25%); critical errors warned 18% (3/17; 95% CI 6%-41%); false positives per visit p50 2, p95 3
- estimated physician seconds per visit p50 58, p95 86; of which false-positive warnings p50 8 s (0.1276 of all estimated seconds); routine visits over 60 s 50% (2/4; 95% CI 15%-85%) (ESTIMATED)
- runtime: visit latency p50 6.816 ms, p95 8.076 ms; provider calls 0 (p50 None ms, p95 None ms); tokens {'input_tokens': 0, 'output_tokens': 0, 'cache_read_input_tokens': 0, 'cache_creation_input_tokens': 0}; cost $0 ($0.0/visit); failures 0% (0/12; 95% CI 0%-24%)
- facts held by the service's grounding (quarantined) 0; mapping drops 6

### review / dev

`python -B -m pipeline_eval review --split dev --out out/review_dev` (2026-12-20T05:05:49Z)

- real service code path (ClaudeExtractor -> grounding -> reconcile -> review) with a FAKE client that returns reference facts (+ one injected discrepancy); no model ran
- CLEAN control (perfect facts in): recall after the service 0.6196, precision 0.8559; warnings 169 (75% (126/169; 95% CI 67%-81%) false positive); estimated seconds per visit p50 75
- correct facts held back by grounding, by reason: {'current but the words refer to the past or another provider': 10, 'measurement value not in the words': 5, 'completion at this visit is not stated': 5, 'drug name not in the words': 4, 'eye OD but the words say OU': 3, 'procedure not named in the words': 3, 'current but no stated result of a study done at this visit': 2, 'eye OS but the words say OU': 2, 'eye OS but the words say OD': 2, 'value words not in the quote': 2, 'cornea is not named in the sentence': 1, 'start but the words say stop': 1, 'eye OD but the words say OS': 1, 'vitreous is not named in the sentence': 1}

| Injected discrepancy | Measured | Caught and pointed at | Reached note unflagged | Misdirected | Outcomes |
|---|---|---|---|---|---|
| medication_instruction | 7 | 100% (7/7; 95% CI 65%-100%) | 0% (0/7; 95% CI 0%-35%) | 0% (0/7; 95% CI 0%-35%) | {'already_lost': 4, 'held': 7} |
| negation_flip | 11 | 100% (11/11; 95% CI 74%-100%) | 0% (0/11; 95% CI 0%-26%) | 0% (0/11; 95% CI 0%-26%) | {'already_lost': 6, 'held': 11} |
| omission_important | 13 | 38% (5/13; 95% CI 18%-64%) | 62% (8/13; 95% CI 36%-82%) | 23% (3/13; 95% CI 8%-50%) | {'targeted': 5, 'silent': 5, 'already_lost': 7, 'misdirected': 3} |
| omission_minor | 12 | 17% (2/12; 95% CI 5%-45%) | 83% (10/12; 95% CI 55%-95%) | 8% (1/12; 95% CI 1%-35%) | {'targeted': 2, 'silent': 9, 'already_lost': 6, 'misdirected': 1} |
| procedure_status | 5 | 100% (5/5; 95% CI 57%-100%) | 0% (0/5; 95% CI 0%-43%) | 0% (0/5; 95% CI 0%-43%) | {'held': 5, 'already_lost': 7} |
| temporal | 6 | 50% (3/6; 95% CI 19%-81%) | 0% (0/6; 95% CI 0%-39%) | 0% (0/6; 95% CI 0%-39%) | {'dropped': 3, 'held': 3, 'already_lost': 1} |
| unsupported | 20 | 100% (20/20; 95% CI 84%-100%) | 0% (0/20; 95% CI 0%-16%) | 0% (0/20; 95% CI 0%-16%) | {'held': 20} |
| wrong_eye | 12 | 67% (8/12; 95% CI 39%-86%) | 0% (0/12; 95% CI 0%-24%) | 0% (0/12; 95% CI 0%-24%) | {'dropped': 4, 'already_lost': 8, 'held': 8} |

- omission detection: important 38% (5/13; 95% CI 18%-64%), minor 17% (2/12; 95% CI 5%-45%); important omissions not pointed at, by category: {'medication': 4, 'follow_up': 3, 'exam': 1}

### review / heldout

`python -B -m pipeline_eval review --split heldout --out out/review_heldout` (2026-12-20T05:07:05Z)

- real service code path (ClaudeExtractor -> grounding -> reconcile -> review) with a FAKE client that returns reference facts (+ one injected discrepancy); no model ran
- CLEAN control (perfect facts in): recall after the service 0.5957, precision 0.8088; warnings 102 (75% (76/102; 95% CI 65%-82%) false positive); estimated seconds per visit p50 73
- correct facts held back by grounding, by reason: {'measurement value not in the words': 5, 'value words not in the quote': 3, 'current but the words refer to the past or another provider': 3, 'completion at this visit is not stated': 2, 'drug name not in the words': 2, 'eye OU but the words say OS': 1, 'procedure not named in the words': 1, 'lens is not named in the sentence': 1, 'dose/frequency not in the words': 1, 'eye OS but the words say OU': 1, 'current but no stated result of a study done at this visit': 1, 'eye OU but the words say OD': 1, 'eye OS but the words say OD': 1}

| Injected discrepancy | Measured | Caught and pointed at | Reached note unflagged | Misdirected | Outcomes |
|---|---|---|---|---|---|
| medication_instruction | 4 | 100% (4/4; 95% CI 51%-100%) | 0% (0/4; 95% CI 0%-49%) | 0% (0/4; 95% CI 0%-49%) | {'held': 4, 'already_lost': 2} |
| negation_flip | 6 | 100% (6/6; 95% CI 61%-100%) | 0% (0/6; 95% CI 0%-39%) | 0% (0/6; 95% CI 0%-39%) | {'held': 5, 'already_lost': 5, 'targeted': 1} |
| omission_important | 11 | 73% (8/11; 95% CI 43%-90%) | 27% (3/11; 95% CI 10%-57%) | 18% (2/11; 95% CI 5%-48%) | {'already_lost': 1, 'targeted': 8, 'silent': 1, 'misdirected': 2} |
| omission_minor | 6 | 0% (0/6; 95% CI 0%-39%) | 100% (6/6; 95% CI 61%-100%) | 17% (1/6; 95% CI 3%-56%) | {'already_lost': 6, 'silent': 5, 'misdirected': 1} |
| procedure_status | 6 | 100% (6/6; 95% CI 61%-100%) | 0% (0/6; 95% CI 0%-39%) | 0% (0/6; 95% CI 0%-39%) | {'already_lost': 2, 'held': 6} |
| temporal | 3 | 67% (2/3; 95% CI 21%-94%) | 0% (0/3; 95% CI 0%-56%) | 0% (0/3; 95% CI 0%-56%) | {'held': 2, 'already_lost': 3, 'dropped': 1} |
| unsupported | 12 | 100% (12/12; 95% CI 76%-100%) | 0% (0/12; 95% CI 0%-24%) | 0% (0/12; 95% CI 0%-24%) | {'held': 12} |
| wrong_eye | 9 | 56% (5/9; 95% CI 27%-81%) | 0% (0/9; 95% CI 0%-30%) | 0% (0/9; 95% CI 0%-30%) | {'dropped': 4, 'held': 5, 'already_lost': 3} |

- omission detection: important 73% (8/11; 95% CI 43%-90%), minor 0% (0/6; 95% CI 0%-39%); important omissions not pointed at, by category: {'medication': 1, 'follow_up': 2}

## Real model results

### asr / dev

`python -B -m pipeline_eval asr --split dev --engine whisper --cut chunked --out out/asr_whisper_chunked_dev` (2026-12-20T14:32:37Z)

- engine `whisper`, cut `chunked`: 20 visits, 63 windows, 2241 words; WER **48.5%**
  - correction: recognized 54% of 13, inserted (never said) 0
  - drug: recognized 25% of 51, inserted (never said) 0
  - laterality: recognized 65% of 161, inserted (never said) 1
  - negation: recognized 59% of 51, inserted (never said) 4
  - number: recognized 67% of 126, inserted (never said) 5
  - procedure: recognized 34% of 47, inserted (never said) 0
  - by noise: loud 81.9% (342 words); moderate 45.3% (709 words); quiet 40.8% (1190 words)
  - by accent: n/a 48.5% (2241 words)
  - by overlap: False 45.1% (1784 words); True 61.7% (457 words)
  - real-time factor p50 0.143, p95 0.724; latency per window p50 1534 ms, p95 1966 ms
  - failures: {'errors': 0, 'empty_transcripts': 0}

### asr / dev

`python -B -m pipeline_eval asr --split dev --engine whisper --save-transcripts --out out/asr_whisper_dev` (2026-12-20T14:29:56Z)

- engine `whisper`, cut `segments`: 20 visits, 126 windows, 1653 words; WER **57.2%**
  - correction: recognized 78% of 9, inserted (never said) 0
  - drug: recognized 37% of 35, inserted (never said) 0
  - laterality: recognized 92% of 118, inserted (never said) 2
  - negation: recognized 79% of 39, inserted (never said) 17
  - number: recognized 86% of 102, inserted (never said) 7
  - procedure: recognized 54% of 35, inserted (never said) 0
  - by noise: loud 249.0% (259 words); moderate 25.7% (533 words); quiet 19.1% (861 words)
  - by accent: British RP 21.0% (186 words); Caribbean (synthetic) 65.4% (26 words); German-accented (synthetic) 73.3% (15 words); Hindi-accented (synthetic) 4.8% (21 words); Scottish (synthetic) 22.2% (54 words); Spanish-accented (synthetic) 132.3% (31 words); US English 61.2% (1254 words); Vietnamese-accented (synthetic) 105.6% (18 words); West Midlands (synthetic) 71.0% (31 words); child voice 100.0% (7 words); television in the room 100.0% (10 words)
  - by overlap: False 56.2% (1458 words); True 64.6% (195 words)
  - real-time factor p50 0.209, p95 0.36; latency per window p50 1052 ms, p95 1444 ms
  - failures: {'errors': 0, 'empty_transcripts': 0}

### asr / heldout

`python -B -m pipeline_eval asr --split heldout --engine whisper --out out/asr_whisper_heldout` (2026-12-20T14:31:06Z)

- engine `whisper`, cut `segments`: 12 visits, 63 windows, 852 words; WER **25.9%**
  - correction: recognized 100% of 1, inserted (never said) 1
  - drug: recognized 25% of 12, inserted (never said) 0
  - laterality: recognized 93% of 56, inserted (never said) 0
  - negation: recognized 62% of 24, inserted (never said) 5
  - number: recognized 98% of 54, inserted (never said) 1
  - procedure: recognized 77% of 13, inserted (never said) 0
  - by noise: loud 51.5% (68 words); moderate 24.2% (301 words); quiet 23.4% (483 words)
  - by accent: British RP 26.1% (69 words); Caribbean (synthetic) 71.4% (28 words); German-accented (synthetic) 50.0% (10 words); Hindi-accented (synthetic) 29.0% (31 words); Scottish (synthetic) 59.1% (22 words); Spanish-accented (synthetic) 92.3% (26 words); US English 19.9% (644 words); West Midlands (synthetic) 12.5% (16 words); child voice 33.3% (6 words)
  - by overlap: False 21.0% (792 words); True 91.7% (60 words)
  - real-time factor p50 0.206, p95 0.328; latency per window p50 1087 ms, p95 1383 ms
  - failures: {'errors': 0, 'empty_transcripts': 0}

### e2e / dev

`python -B -m pipeline_eval e2e --split dev --asr whisper --cut chunked --mode simulated --out out/e2e_whisper_chunked_dev` (2026-12-20T14:37:39Z)

Parts: {'asr': 'real', 'extraction': 'simulated'}

- engine `whisper`, cut `chunked`: 20 visits, 63 windows, 2241 words; WER **48.5%**
  - correction: recognized 54% of 13, inserted (never said) 0
  - drug: recognized 25% of 51, inserted (never said) 0
  - laterality: recognized 65% of 161, inserted (never said) 1
  - negation: recognized 59% of 51, inserted (never said) 4
  - number: recognized 67% of 126, inserted (never said) 5
  - procedure: recognized 34% of 47, inserted (never said) 0
  - by noise: loud 81.9% (342 words); moderate 45.3% (709 words); quiet 40.8% (1190 words)
  - by accent: n/a 48.5% (2241 words)
  - by overlap: False 45.1% (1784 words); True 61.7% (457 words)
  - real-time factor p50 0.141, p95 0.609; latency per window p50 1600 ms, p95 1882 ms
  - failures: {'errors': 0, 'empty_transcripts': 0}

- precision 0.4211, recall 0.1902, F1 0.262 (76 predicted facts, 163 reference facts); critical errors 22 in 14/20 visits

| Category | Errors | Critical | Warned | Error rate per at-risk fact |
|---|---|---|---|---|
| unsupported | 28 | 0 | 100% (28/28; 95% CI 88%-100%) | n/a (n=0) |
| omitted_important | 71 | 17 | 58% (41/71; 95% CI 46%-69%) | 87% (71/82; 95% CI 78%-92%) |
| omitted_minor | 50 | 0 | 18% (9/50; 95% CI 10%-31%) | 62% (50/81; 95% CI 51%-72%) |
| wrong_eye | 3 | 2 | 100% (3/3; 95% CI 44%-100%) | 3% (3/109; 95% CI 1%-8%) |
| medication_instruction | 0 | 0 | n/a (n=0) | 0% (0/18; 95% CI 0%-18%) |
| procedure | 1 | 1 | 100% (1/1; 95% CI 21%-100%) | 6% (1/18; 95% CI 1%-26%) |
| temporal | 1 | 0 | 100% (1/1; 95% CI 21%-100%) | 6% (1/16; 95% CI 1%-28%) |
| attribution | 0 | 0 | n/a (n=0) | n/a (n=0) |
| negation | 2 | 0 | 100% (2/2; 95% CI 34%-100%) | 15% (2/13; 95% CI 4%-42%) |
| other_duplicate | 1 | 0 | 100% (1/1; 95% CI 21%-100%) | n/a (n=0) |
| other_value | 7 | 2 | 100% (7/7; 95% CI 65%-100%) | n/a (n=0) |

- speaker attribution accuracy: 0% (0/33; 95% CI 0%-10%)
- warnings raised 201: on target 46% (93/201; 95% CI 40%-53%); false positive 54% (108/201; 95% CI 47%-60%); errors with a covering warning 57% (93/164; 95% CI 49%-64%); critical errors warned 64% (14/22; 95% CI 43%-80%); false positives per visit p50 5, p95 11
- estimated physician seconds per visit p50 110, p95 147; of which false-positive warnings p50 20 s (0.2027 of all estimated seconds); routine visits over 60 s 100% (7/7; 95% CI 65%-100%) (ESTIMATED)
- runtime: visit latency p50 5.852 ms, p95 9.957 ms; provider calls 0 (p50 None ms, p95 None ms); tokens {'input_tokens': 0, 'output_tokens': 0, 'cache_read_input_tokens': 0, 'cache_creation_input_tokens': 0}; cost $0 ($0.0/visit); failures 0% (0/20; 95% CI 0%-16%)
- facts held by the service's grounding (quarantined) 0; mapping drops 2

### e2e / dev

`python -B -m pipeline_eval e2e --split dev --asr whisper --mode simulated --out out/e2e_whisper_dev` (2026-12-20T14:35:02Z)

Parts: {'asr': 'real', 'extraction': 'simulated'}

- engine `whisper`, cut `segments`: 20 visits, 126 windows, 1653 words; WER **57.2%**
  - correction: recognized 78% of 9, inserted (never said) 0
  - drug: recognized 37% of 35, inserted (never said) 0
  - laterality: recognized 92% of 118, inserted (never said) 2
  - negation: recognized 79% of 39, inserted (never said) 17
  - number: recognized 86% of 102, inserted (never said) 7
  - procedure: recognized 54% of 35, inserted (never said) 0
  - by noise: loud 249.0% (259 words); moderate 25.7% (533 words); quiet 19.1% (861 words)
  - by accent: British RP 21.0% (186 words); Caribbean (synthetic) 65.4% (26 words); German-accented (synthetic) 73.3% (15 words); Hindi-accented (synthetic) 4.8% (21 words); Scottish (synthetic) 22.2% (54 words); Spanish-accented (synthetic) 132.3% (31 words); US English 61.2% (1254 words); Vietnamese-accented (synthetic) 105.6% (18 words); West Midlands (synthetic) 71.0% (31 words); child voice 100.0% (7 words); television in the room 100.0% (10 words)
  - by overlap: False 56.2% (1458 words); True 64.6% (195 words)
  - real-time factor p50 0.204, p95 0.353; latency per window p50 1013 ms, p95 1362 ms
  - failures: {'errors': 0, 'empty_transcripts': 0}

- precision 0.5316, recall 0.2577, F1 0.3471 (79 predicted facts, 163 reference facts); critical errors 23 in 15/20 visits

| Category | Errors | Critical | Warned | Error rate per at-risk fact |
|---|---|---|---|---|
| unsupported | 20 | 0 | 10% (2/20; 95% CI 3%-30%) | n/a (n=0) |
| omitted_important | 55 | 17 | 25% (14/55; 95% CI 16%-38%) | 67% (55/82; 95% CI 56%-76%) |
| omitted_minor | 54 | 0 | 6% (3/54; 95% CI 2%-15%) | 67% (54/81; 95% CI 56%-76%) |
| wrong_eye | 3 | 2 | 0% (0/3; 95% CI 0%-56%) | 3% (3/109; 95% CI 1%-8%) |
| medication_instruction | 1 | 1 | 100% (1/1; 95% CI 21%-100%) | 6% (1/18; 95% CI 1%-26%) |
| procedure | 0 | 0 | n/a (n=0) | 0% (0/18; 95% CI 0%-18%) |
| temporal | 1 | 1 | 0% (0/1; 95% CI 0%-79%) | 6% (1/16; 95% CI 1%-28%) |
| attribution | 0 | 0 | n/a (n=0) | n/a (n=0) |
| negation | 1 | 0 | 0% (0/1; 95% CI 0%-79%) | 8% (1/13; 95% CI 1%-33%) |
| other_duplicate | 4 | 0 | 50% (2/4; 95% CI 15%-85%) | n/a (n=0) |
| other_value | 7 | 2 | 43% (3/7; 95% CI 16%-75%) | n/a (n=0) |

- speaker attribution accuracy: 93% (40/43; 95% CI 81%-98%)
- warnings raised 52: on target 38% (20/52; 95% CI 26%-52%); false positive 62% (32/52; 95% CI 48%-74%); errors with a covering warning 17% (25/146; 95% CI 12%-24%); critical errors warned 17% (4/23; 95% CI 7%-37%); false positives per visit p50 2, p95 3
- estimated physician seconds per visit p50 67, p95 98; of which false-positive warnings p50 8 s (0.0971 of all estimated seconds); routine visits over 60 s 43% (3/7; 95% CI 16%-75%) (ESTIMATED)
- runtime: visit latency p50 8.39 ms, p95 15.844 ms; provider calls 0 (p50 None ms, p95 None ms); tokens {'input_tokens': 0, 'output_tokens': 0, 'cache_read_input_tokens': 0, 'cache_creation_input_tokens': 0}; cost $0 ($0.0/visit); failures 0% (0/20; 95% CI 0%-16%)
- facts held by the service's grounding (quarantined) 0; mapping drops 7

### e2e / heldout

`python -B -m pipeline_eval e2e --split heldout --asr whisper --mode simulated --out out/e2e_whisper_heldout` (2026-12-20T14:36:08Z)

Parts: {'asr': 'real', 'extraction': 'simulated'}

- engine `whisper`, cut `segments`: 12 visits, 63 windows, 852 words; WER **25.9%**
  - correction: recognized 100% of 1, inserted (never said) 1
  - drug: recognized 25% of 12, inserted (never said) 0
  - laterality: recognized 93% of 56, inserted (never said) 0
  - negation: recognized 62% of 24, inserted (never said) 5
  - number: recognized 98% of 54, inserted (never said) 1
  - procedure: recognized 77% of 13, inserted (never said) 0
  - by noise: loud 51.5% (68 words); moderate 24.2% (301 words); quiet 23.4% (483 words)
  - by accent: British RP 26.1% (69 words); Caribbean (synthetic) 71.4% (28 words); German-accented (synthetic) 50.0% (10 words); Hindi-accented (synthetic) 29.0% (31 words); Scottish (synthetic) 59.1% (22 words); Spanish-accented (synthetic) 92.3% (26 words); US English 19.9% (644 words); West Midlands (synthetic) 12.5% (16 words); child voice 33.3% (6 words)
  - by overlap: False 21.0% (792 words); True 91.7% (60 words)
  - real-time factor p50 0.194, p95 0.333; latency per window p50 1002 ms, p95 1387 ms
  - failures: {'errors': 0, 'empty_transcripts': 0}

- precision 0.4857, recall 0.2021, F1 0.2854 (35 predicted facts, 94 reference facts); critical errors 15 in 8/12 visits

| Category | Errors | Critical | Warned | Error rate per at-risk fact |
|---|---|---|---|---|
| unsupported | 4 | 0 | 0% (0/4; 95% CI 0%-49%) | n/a (n=0) |
| omitted_important | 31 | 12 | 48% (15/31; 95% CI 32%-65%) | 74% (31/42; 95% CI 59%-85%) |
| omitted_minor | 37 | 0 | 5% (2/37; 95% CI 2%-18%) | 71% (37/52; 95% CI 58%-82%) |
| wrong_eye | 3 | 2 | 0% (0/3; 95% CI 0%-56%) | 5% (3/63; 95% CI 2%-13%) |
| medication_instruction | 1 | 0 | 0% (0/1; 95% CI 0%-79%) | 9% (1/11; 95% CI 2%-38%) |
| procedure | 0 | 0 | n/a (n=0) | 0% (0/9; 95% CI 0%-30%) |
| temporal | 0 | 0 | n/a (n=0) | 0% (0/8; 95% CI 0%-32%) |
| attribution | 0 | 0 | n/a (n=0) | n/a (n=0) |
| negation | 1 | 0 | 0% (0/1; 95% CI 0%-79%) | 9% (1/11; 95% CI 2%-38%) |
| other_duplicate | 1 | 0 | 100% (1/1; 95% CI 21%-100%) | n/a (n=0) |
| other_value | 5 | 1 | 20% (1/5; 95% CI 4%-62%) | n/a (n=0) |

- speaker attribution accuracy: 100% (19/19; 95% CI 83%-100%)
- warnings raised 37: on target 38% (14/37; 95% CI 24%-54%); false positive 62% (23/37; 95% CI 46%-76%); errors with a covering warning 23% (19/83; 95% CI 15%-33%); critical errors warned 40% (6/15; 95% CI 20%-64%); false positives per visit p50 2, p95 3
- estimated physician seconds per visit p50 72, p95 83; of which false-positive warnings p50 8 s (0.1151 of all estimated seconds); routine visits over 60 s 50% (2/4; 95% CI 15%-85%) (ESTIMATED)
- runtime: visit latency p50 6.896 ms, p95 8.691 ms; provider calls 0 (p50 None ms, p95 None ms); tokens {'input_tokens': 0, 'output_tokens': 0, 'cache_read_input_tokens': 0, 'cache_creation_input_tokens': 0}; cost $0 ($0.0/visit); failures 0% (0/12; 95% CI 0%-24%)
- facts held by the service's grounding (quarantined) 0; mapping drops 7

### extraction / dev

`python -B -m pipeline_eval extraction --split dev --mode anthropic --allow-paid-api --max-cost-usd 2 --out out/claude_dev` (2026-12-20T05:05:51Z)

**BLOCKED, not measured:** blocked: ANTHROPIC_API_KEY is not set in this shell (no real model credentials)
