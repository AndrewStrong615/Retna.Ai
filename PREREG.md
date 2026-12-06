# Pre-registration: label-free clinic set-up at real disease rates

Written 2026-11-26, committed BEFORE any real photo is scored by `site_sim.py`; the git date of this file is
the registration time. A rule written here is not changed after its experiment starts. If something must
change, the change is added below as a dated amendment with its reason, and the result is reported both ways
where possible.

Full plan (phases, datasets, paper): Claude Doc "Plan: the self-calibrating DR screener".

## Question

On IDRiD, AdaBN (BatchNorm statistics re-measured on the clinic's ungraded photos) raised specificity at the
EyePACS cutoff from 39.9% to 75.1%, at 96.3% sensitivity. But 63% of IDRiD's photos are sick; screening clinics
see 5-20%. Does AdaBN still put a clinic on the right operating point at real disease rates, or does part of
its effect come from the disease rate of the set-up photos rather than from the camera?

## Standing choices (apply to every experiment)

1. **Knobs** (any setting a method has: blending weights, an unsure band, quality limits) are set only on EyePACS
   validation and on "fake cameras" (validation photos passed through a fixed camera change). No real external
   set, fresh or used, ever sets a knob. (Plan question 2; andrew gave no answer, so this recommended default
   applies.)
2. **Used external sets** (APTOS, Messidor-2) may be scored again for the disease-rate grid (E2) as REPORT ONLY,
   with every method and knob frozen first; they choose nothing. IDRiD is not rescored. (Plan question 3; no
   answer, recommended default.)
3. No science fair (andrew, 2026-11-26), so no fair forms gate the work.
4. The EyePACS test set is not touched by any experiment here.

## E0: disease rate alone, no camera change (EyePACS validation only)

Script: `site_sim.py`. Model: **exp15** (`runs/exp15/best.pt`), the base recipe that was scored on IDRiD.

Design, fixed now:
- Validation patients (5,268 eyes) split into two halves with `external_test.two_halves` (seed 0), both eyes
  of a patient together. Half 0 = set-up pool; half 1 = scored clinic (all its sick eyes + a fixed random 1,000
  of its healthy eyes, seed 0).
- Pretend clinic: a set-up batch of **N = 200** pool eyes with sick share **p = 5, 10, 20, 40, 60%**
  (sick = grade >= 2), drawn without replacement; **20 draws** per p. Grades only build the batch.
- **Plain view** (no TTA) on CPU, fp32. The cutoff is the plain-view 90%-sensitivity cutoff, recomputed on all
  5,268 validation eyes from this CPU's scores. Self-check before anything else: validation AUC within 0.002 of
  the run's `val_predictions.csv` and score correlation >= 0.999, else the run stops.
- Methods: M0 nothing; **M1 AdaBN** (all BatchNorm layers, cumulative average, as `external_test.adapt_batchnorm`);
  M3 score reset (scores shifted and scaled so the set-up batch's mean and spread match all validation eyes').
- Fake camera, fixed now: gamma 1.3, then Gaussian blur sigma 1.0, then JPEG quality 40, applied to set-up and
  scored photos; p = 20%, 20 draws.
- Readouts per draw: sensitivity, specificity, AUC, share referred on the scored clinic at the fixed cutoff;
  shifts are measured against M0 on the same scored clinic.

Deviations from the plan doc, decided now for cost on a 4-core CPU (about 20 photos/s): 20 draws instead of 50,
N = 200 only (the N curve is E3), plain view instead of 8-view TTA, a 1,000-eye healthy sample in the scored
clinic. M3 is added because it costs nothing extra.

Hypotheses and rules (computed by `site_sim.verdicts`, exactly as below):
- **H0a**: at p = 20% (the training mix), AdaBN changes the median sensitivity and the median specificity by less
  than 2 points each (|median shift| < 0.02).
- **H0b**: as p rises, AdaBN's sensitivity falls and specificity rises: Spearman rho(p, shift) < 0 for
  sensitivity and > 0 for specificity over all 100 draws, AND the median sensitivity shift at 60% is at least
  2 points below that at 5%, AND the median specificity shift at 60% at least 2 points above that at 5%.
- **H0c**: with the fake camera, AdaBN at least halves the distance from the clean operating point
  (|sens shift| + |spec shift|, median over draws, vs M0 on fake photos). Not testable if the fake camera moves
  M0 by less than 5 points.
- **Stop rule**: if AdaBN's median sensitivity at any p <= 20% is below 85%, plain AdaBN is called UNSAFE for
  screening, and blended AdaBN (M2) and AdaBN + disease-rate estimate (M5) become the main methods of E1-E4.
- Secondary, no verdict: M3's numbers; spread between draws (5th-95th percentile); share of draws with
  sensitivity >= 90% and >= 85%.

What a result means: H0b passing says part of IDRiD's gain (and its 3.7-point sensitivity loss) can come from
its 63% sick share alone, so AdaBN must be judged at realistic rates (E2). H0b failing says the disease rate of
the set-up photos does not matter at N = 200, which makes AdaBN simpler to recommend.

## E1-E4, S1-S7

Registered in full in the plan doc before their data is downloaded; copied here, with any E0-driven change marked
as an amendment, before each one starts.

## Amendments

**1 (2026-11-26, before any real photo was scored).** The laptop, the only place exp15's weights exist, is out
of reach. If E0 is run on Kaggle (`kaggle_e0.ipynb`) instead, the model is **kexp8**: a fresh run of the exp8
recipe (512 px, enhance + tight mask, 60 epochs, GeM, ResNet-18, ordinal target, random start, no pretraining
and no extra labels; laptop exp8 reached val AUC 0.896), trained on Kaggle's EyePACS copy with the same split.
Everything else (design, hypotheses, rules, fake camera) is unchanged. It runs on the GPU in fp32 instead of the
CPU, so the self-check compares with kexp8's own val_predictions.csv. Consequence for the reading: kexp8 is not
the model scored on IDRiD, so E0 then speaks about AdaBN on this project's recipe, not about S15 itself; if the
laptop comes back, E0 on exp15 can be run as registered and both are reported.

**2 (2026-12-01, before any real clinic photo was scored by exp15 or kexp8).** Two bugs found in the
2026-11-26 cloud PILOT (a practice model, pilot_dd; its numbers are not results), fixed in `site_study.py` /
`screening.py` before any registered run:
- **M2 (blended AdaBN)** re-measured all BatchNorm layers at once (plain AdaBN) and only then mixed each layer
  with EyePACS's statistics, so each layer's clinic statistics had been measured behind FULLY adapted earlier
  layers. In the pilot it referred more photos than both M0 and M1. Now measured layer by layer, each layer
  behind the already-blended earlier ones (`screening.blended_adabn`); the mixing rule and `--prior-n` 64 are
  unchanged.
- **M5 (disease-rate estimate)** ran the EM estimate on post-AdaBN scores. AdaBN re-centres every batch on
  itself, so the estimate sat near ~60% at every true rate. It now runs on the UNADAPTED model's set-up scores,
  the model its Platt fit was made on. M5's sensitivity/specificity rows are M1's, as before.
Three methods added (none reads a grade; knobs are published defaults, not tuned on any clinic):
- **M6 TENT** (Wang et al. 2021), as a one-off set-up: from M1, train only the BatchNorm scale/shift for one
  pass over the set-up photos (Adam, lr 1e-3, 16 photos per step) to lower the entropy of the predicted grade
  distribution, re-measure the statistics, freeze, judge at the EyePACS cutoff.
- **M7** estimated-rate cutoff: M4 with the M5 estimate in place of a stated rate, network untouched.
- **M8** M1's scores with the M7-style cutoff placed on the adapted set-up scores.
M6-M8 are secondary (no verdicts) until a hypothesis about them is registered here before the run.
Run plan: `clinic_suite.py` runs every method on the three open clinics (DeepDRiD train+eval, SUSTech-SYSU,
Paraguay) at p = 5, 10, 20% with 20 draws (N = 200; Paraguay N = 50, its pool has only ~95 non-referable photos).

**3 (2026-12-02, before any real clinic photo was scored by exp15 or kexp8; proposed in a pull request, registered
when merged).** Additions only: no earlier hypothesis, rule or knob changes. Developed on a CPU stand-in model
(trained on SUSTech-SYSU + Paraguay, 256 px; its numbers are not results) judged against the quality labels of
DeepDRiD's OPEN part, so DeepDRiD's open part cannot confirm anything below.
- **Three answers ("conformal tiers"), secondary readout of E1-E4** (`site_study.py` `tier_*` columns,
  `screen.py --unsure-rule conformal`): "clear" if the score is below t_sick, "refer" if above t_healthy, "unsure"
  otherwise; t_sick = the k-th lowest sick EyePACS validation score with k = floor(0.05 (n_sick + 1)), t_healthy the
  same from the top of the healthy scores (alpha_sick = alpha_healthy = 0.05, fixed now). Methods that move the
  cutoff (M4, M7, M8, REF) move both tier cutoffs by the same amount. Reported per cell, no verdict: share of sick
  photos told "clear" (the promise: <= 5% on EyePACS-like photos, at any disease rate), share of all photos cleared
  and unsure, and the share of draws keeping the promise. Expectation stated now: a camera that pushes scores up
  (the Messidor-2 / APTOS / IDRiD pattern) keeps the promise but clears few photos; whatever pulls scores down
  (AdaBN at low disease rates in the pilot) can break it. The tiers do not fix a camera shift; they inherit it.
- **Quality gate version 2** (`quality_check.py`, `screen.py`), knobs fixed now and set on EyePACS only:
  picture checks at the 0.5% tails of validation photos (broken photos only); a quality score = ridge logistic
  regression (l2 10, standardized inputs) on the 512 pooled features + eye area + detail, fitted on EyeQ photos of
  exp15's TRAINING patients ("Reject" vs the rest), limit = 95th percentile of VALIDATION-patient "Good" photos,
  EyeQ photos of TEST patients never opened; "unfamiliar" = Mahalanobis distance to the nearer of two training
  centres (not referable / referable), 1% tail. At a clinic (`screen.py setup` defaults): the gate reads the
  UNADAPTED network's features, and the quality-score and unfamiliar limits are placed on the set-up photos so each
  flags the same share as on EyePACS validation (`--gate-limits site`). Why these defaults (stand-in, development):
  limits fixed on the training cameras flagged 16-41% of DeepDRiD's photos, good ones included, and 99% when fed
  AdaBN-adapted features; with site limits 6%, low-quality photos twice as often as good ones (8.1% vs 4.1%), sick
  photos less often than healthy ones (4.1% vs 7.8%).
- **Gate hypotheses for the final screener run on DeepDRiD's SEALED part (S5)**, registered now (photos with
  DeepDRiD "Overall quality" 0 = low, 1 = good; patient-bootstrap 95% ranges; exp15 with the gate as above):
  - **G1** the gate flags low-quality photos more often than good ones: flag rate(low) - flag rate(good) has a
    95% range above 0.
  - **G2** the gate is not a disease detector: flag rate(sick) - flag rate(healthy) has a 95% upper bound below
    +0.05.
  - Secondary, no verdict: AUC of the quality score for low quality and for sick; the same with "clarity <= 4" as
    the low-quality label; DR AUC on passed vs flagged photos. Caveat stated now: DeepDRiD calls 53% of its photos
    low quality and the stand-in's DR AUC was NOT lower on them, so its label means "not ideal" more than
    "unreadable"; EyeQ's "Reject" on validation patients is the closer test of "cannot read" (reported when the
    gate is fitted, before S5).

**4 (2026-12-02, before exp18 exists and before any stand-in result was read; proposed in a pull request,
registered when merged).** A separate TRAINING arm, "quality and camera mixing". Additions only: E0-E4, S5, G1/G2 and
every registered knob stay on exp15, unchanged; exp18 does not replace exp15 in any registered run.
- **The change**: exp18 = the exp15 recipe + `--mixstyle 0.5 --quality-mix 0.3`, one bundle (its parts are not run
  one by one on the laptop). MixStyle (model.py): the published defaults (chance 0.5 per batch, Beta(0.1, 0.1), after
  the stem and stages 1-2). Quality mix (quality_mix.py): 30% of every batch, one fault each, ranges as in the code.
  All fixed now, from the literature and the code, not tuned on any photo; CPU stand-ins ran only after this.
- **Readout A (gate)**: EyePACS validation, `analyze.py runs\exp15 runs\exp18 --noise-floor 0.007`: must be NOT
  WORSE (95% range lower bound > -0.007). If it fails, exp18 is scored on nothing else.
- **Readout B (the question)**: `robustness.py score` on exp15 and exp18 with the EyeQ labels, then `robustness.py
  compare`: AUC on validation photos EyeQ rates "usable" or "reject" (real poorer photos), exp18 - exp15. Called
  "more robust to real poor photos" if the 95% range is above 0 AND the gain exceeds 0.007 (seed noise, as check 2).
- **Secondary, no verdict**: AUC lost and specificity at the clean cutoff under each fixed fault and the E0 camera.
  Caveat stated now: exp18 was trained on the same fault TYPES, so those numbers are partly in-distribution; the E0
  camera (gamma is not in the fault list) and EyeQ are the fairer ones.
- **Clinic arm, report only**: after exp15's registered `clinic_suite.py` run, the same suite with exp18 (same
  clinics, draws and seeds). Prediction stated now: exp18's M0 (no set-up) specificity at the EyePACS cutoff is higher
  than exp15's M0 on DeepDRiD and SUSTech-SYSU (a smaller camera shift), the M0-to-M1 (AdaBN) gap is smaller, and its
  AUC is about the same. A training change that shrinks the shift and a set-up step that removes it are
  complementary answers to the paper's question; neither result changes E1-E4's verdicts.
- The label-free `quality_check.py --degrade` probe uses the same fault family, so a gate for exp18 uses the EyeQ probe.

**4b (2026-12-03, AFTER the CPU stand-in results of 2026-12-02 were read, before exp18 exists and before any exp15
robustness number; same pull request as 4).** Stated openly: this revision was made BECAUSE of the stand-ins
(SUSTech + Paraguay, 256 px; recorded in CLAUDE.md "exp18 plan"): there MixStyle cost 0.009 clean validation AUC
(range below 0) and hurt the fake E0 camera, and no arm ranked DeepDRiD's open part better than the baseline.
The stand-ins read DeepDRiD's open part, the clinic study's development clinic, so every exp18 number on DeepDRiD
is marked "not independent". The user chose this order on 2026-12-03.
- **Step 1, no training (decides whether exp18 is trained)**: `robustness.py score` on exp15 with the EyeQ labels
  reports exp15's own quality gap: AUC on validation photos EyeQ rates "good" minus AUC on "usable" + "reject",
  95% range by patient bootstrap (2,000 resamples, seed 0). exp18 is trained ONLY if the range is above 0 AND the gap
  is at least 0.015. Why 0.015: readout B can only call a gain above 0.007, so a smaller gap leaves too little to close.
  If the gap does not reach that, the training arm stops: exp15 is reported as already about as good on real poorer
  photos as on good ones (itself a finding), and exp18 is not trained.
- **Report only, alongside step 1**: `gate_study.py` on exp15 (the quality-gate laptop step) gives exp15's DR AUC on
  DeepDRiD's good vs low-quality photos. No rule (DeepDRiD's quality label is soft, see amendment 3).
- **If trained, the change is now**: exp18 = the exp15 recipe + `--quality-mix 0.3` only. MixStyle is dropped (stays
  in the code, off by default). Readouts A and B and the secondary readouts are unchanged from 4.
- **Clinic arm**: unchanged and report only. The prediction in 4 stays as written; stated now that the stand-ins
  pointed the other way (scores ran HIGHER on DeepDRiD, more photos referred), so it is an open test, not an expectation.

**5 (2026-12-06, before any photo of DeepDRiD's SEALED part is opened; proposed in a pull request, registered when
merged).** One knob of the quality gate (amendment 3) changes: where the quality-score limit sits. Everything else
(E0-E4, S5, G1/G2, the picture checks, the unfamiliar check, site limits, the tiers) is unchanged.
- **What was seen first, stated openly**: the exp15 gate fit (2026-12-05, cloud) flagged 34.1% of EyePACS validation
  photos while its own design said "up to ~6.5%", because a limit at the 95th percentile of EyeQ "Good" photos also
  caught 54% of "Usable" and 96% of "Reject" ones (probe_flag_share 0.30). Site limits copy that share, so every
  clinic would get "cannot read" for ~30% of its photos. The development report on DeepDRiD's OPEN part showed the
  same (29.7% flagged). The DeepDRiD number only confirmed what EyePACS validation already showed; the new rule
  below is chosen on EyePACS validation alone (standing choice 1).
- **The change**: the limit is the 95th percentile of ALL validation-patient EyeQ photos (Good, Usable and Reject
  together; `quality_check.py fit --probe-limit-on all`, the new default; `--probe-quantile` stays 0.05). So the
  worst 5% of normal EyePACS photos are flagged, the share the gate was designed for, and site limits place the
  clinic's limit at 5%. Why 5% and not another share: it is the design's own stated rate (amendment 3 and the code),
  not a value tuned on a table. Evidence it is safe (exp15, 1,876 validation-patient EyeQ photos, grades of
  VALIDATION eyes read, cutoff = exp15's 90%-sensitivity validation cutoff): exp15 reads photos near the old limit
  well (DR AUC 0.93 on all flagged photos at 30%; 0.90 on the worst 5%; sensitivity 96-100% on flagged photos), so
  the old limit sent readable photos away. At 5% the flagged photos are 25% of Reject and 0% of Good or Usable.
- **Stated now, a risk for G2**: on EyePACS validation the quality score flags referable photos about twice as often
  as non-referable ones at every limit (old rule 44% vs 27%, +17 points; new rule 8.7% vs 4.1%, +4.6 points), close
  to G2's +0.05 bound. G1 and G2 are unchanged and judged on the sealed part as registered; no new hypothesis.
- **Prediction stated now** (for the sealed S5 run): "cannot read" falls from ~30% to ~6-8% of photos (5% quality
  score + up to 1.5% picture and unfamiliar checks, with overlap).
- The new DeepDRiD OPEN-part gate report (`gate_study.py`, development clinic) is run after this text is written
  and is report only: it cannot change this rule.
