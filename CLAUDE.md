# Retina-from-scratch

A from-scratch deep learning project to detect eye disease from retinal images.
**Stage 1 (done, see "Stage 1 result"):** classify referable diabetic retinopathy (grade >= 2) from
color fundus photos in the Kaggle EyePACS dataset (`trainLabels.csv`: columns `image,level`).

## Hard rules

- **No outside pretrained weights, ever.** No `pretrained=True`, no timm/torchvision/Hugging Face weights,
  no RETFound, no ImageNet checkpoints. PyTorch building blocks (Conv2d, BatchNorm, etc.) are fine.
  The one exception (Stage 2 on): weights this project pretrained itself, starting from random initialization,
  on this project's own photos (e.g. `pretrain.py`). Self-supervised pretraining must never use the labeled
  validation or test patients, so the comparison with Stage 1 stays fair.
- **Split by patient, not by image.** Images are named `{patient}_{left|right}`.
  Both eyes of a patient must land in the same split (see `split_by_patient` in `data.py`).
- **The test set is touched once**, at the end of a run. Model selection and the
  decision threshold are chosen on validation data only.
- Never commit dataset images or checkpoints to git. Follow each dataset's license terms.

## Files

- `preprocess.py`: crop black border, pad to square, resize, optional local-average-color enhancement. Run once.
  `--tight-mask` (off by default) uses each photo's real eye outline instead of a fixed circle, trims
  `--mask-margin` (2% of the size) at the edge, and with `--enhance` blurs only inside the eye, so no bright rim
  or dark crescents (seen where heat maps drifted on missed eyes). `--src` takes several folders (e.g. DDR's train,
  valid, test) into one output folder and refuses duplicate names. Writes `preprocess.json` into the output folder;
  train.py copies it into each run's config.json.
- `model.py`: ResNet-18-style network written from scratch. `python model.py` prints shapes per stage.
  `build_model(depth, pool, dropout)` builds it: depth 18 (default) or 34 (ResNet-34, 21.3M weights); pool `avg`
  (default) or `gem` (hand-written generalized-mean pooling with learned p, computed in fp32).
- `data.py`: label loading, patient-level split, normalization stats, augmentation, Dataset class.
- `train.py`: training loop (AdamW, warmup + cosine LR, mixed precision), validation AUC and specificity at a
  target sensitivity, best-checkpoint saving, final test evaluation. `--target ordinal` (default) learns the full
  0-4 grade with a cumulative-logit loss; `--target binary` is the original yes/no target with pos_weight.
  `--target binary --rotate-interp nearest --rotate-fill black` is the exp2 recipe (checked bit-for-bit against
  commit 284aabb on CPU with `--workers 0`; with loader workers the augmentation order differs from epoch 2 on,
  so expect run-to-run noise, not identical numbers). Each run's `--out` folder gets config.json, history.json (per-epoch
  diagnostics), best.pt, val/test_predictions.csv and test_results.json; it refuses a folder that already holds
  results unless `--overwrite`. Architecture switches (defaults = exp1-exp6 behavior, checked bit-for-bit):
  `--depth 18|34`, `--pool avg|gem`, `--dropout` (0.2); the architecture is saved in best.pt as `arch`.
  `--accum N` (gradient accumulation): each batch goes through the GPU in N pieces, same recipe with less GPU
  memory (BatchNorm statistics per piece); `--accum 1` (default) is bit-identical to the old loop (checked on CPU).
  `--extra-labels CSV --extra-images DIR`: more labeled photos added to the TRAINING split only (validation/test
  eyes unchanged, so runs stay paired); refuses any validation/test patient and a folder preprocessed differently
  (preprocess.json); mean/std and background stay measured on the original training photos; recorded in config.json
  (`extra`) and `extra_split.csv`. Without the flags, training is bit-identical to before (checked on CPU).
  Several extra datasets at once: `--extra-labels A.csv B.csv --extra-images dirA dirB` (same order); with one
  extra dataset the training table is identical to before (checked on CPU against the old code's run).
  `--source-mix A B ...` (off by default = plain shuffling, bit-identical to before: checked on CPU with an extra
  dataset): share of every batch from each training source (`--images` first, then each `--extra-labels` in order),
  via the hand-written `SourceMixSampler` in data.py: same epoch length (same steps and LR schedule), each batch
  within one photo of the shares, each source's photos all used before any repeats. Recorded as `source_mix` in
  config.json (shares, natural shares, how often each photo is seen per epoch). The "balanced batches" camera idea:
  EyePACS validation cannot judge it, so it needs a new untouched external set, like exp17. Note: the no-skill loss
  and the cutpoints' starting values still follow the natural grade mix.
  `--ema D` (e.g. 0.9998; 0 = off, the old code path): a running average of the weights (hand-written
  `WeightAverage`, BatchNorm statistics and the loss's cutpoints included) is what gets validated, saved as best.pt
  and tested; training itself is unchanged. The live weights are validated too (`val_auc_live` in history.json)
  and their best epoch is written to `<out>/live/val_predictions.csv`, so `analyze.py <out>/live <out>` compares
  averaged vs live within ONE run (no seed noise).
  `--aug strong` (exp17; default `standard` = the old augmentation, same random numbers): adds camera differences to
  the training photos only: blur (p 0.3), down-up resize to 50-100% (p 0.3), colour jitter 0.4/0.4/0.3/hue 0.02,
  gamma 0.7-1.4 (p 0.5), JPEG quality 30-90 (p 0.3). The random gamma, down-up and JPEG steps are hand-written in data.py.
  Checked: `--aug standard` gives byte-identical val/test predictions and train losses to the old code on CPU
  (`CUDA_VISIBLE_DEVICES=-1`, `--workers 0`, 3 synthetic epochs; on the GPU even the old code differs run to run).
  bench.py at 512 px, 8 helpers: loading 229 img/s standard vs 151 strong (GPU alone ~175-180), so strong makes
  loading the limit, close to exp16's real 147 img/s. If exp17 shows data waits, try `--workers 12` (16 threads).
  `--mixstyle P` (off = 0, the old network; checked: byte-identical predictions on CPU with both switches off): with
  chance P per batch, each photo's feature-map means and spreads (its "look": camera, brightness, sharpness) are
  blended with another photo's of the batch, after the stem and stages 1-2 (hand-written `MixStyle` in model.py,
  Zhou et al. 2021, Beta(0.1, 0.1) weights). No weights, so best.pt and every tool are unchanged; off in eval mode.
  `--quality-mix S` (off = 0): in every batch, round(S x batch) photos get ONE made-up camera fault on the GPU
  (quality_mix.py), the rest stay clean. Both recorded in config.json.
- `quality_mix.py`: made-up camera faults on preprocessed photos, hand-written in torch (GPU): blur, low resolution,
  haze + noise, glare, bright rim crescent, dark shadow, JPEG (8x8 cosine transform + the standard tables, checked
  against Pillow). `QualityMix` (training, random milder strengths than quality_check.degrade) and `FIXED` (middle
  strengths for robustness.py). Background outside the eye restored. `python quality_mix.py` = CPU checks (selftest).
- `robustness.py` (validation only): `score --run R --images <its photos> [--eyeq-labels ...] --out R_robust` scores
  the run's validation eyes clean and under each FIXED fault + the E0 camera (AUC, AUC lost, sens/spec/referred at
  the clean 90%-sensitivity cutoff) and, with EyeQ labels, splits the clean scores by real EyeQ quality (good /
  usable / reject / lower = usable + reject), plus the run's own quality gap (AUC good - lower, patient-bootstrap
  95% range; decides whether exp18 is trained, PREREG 4b). Self-check: clean AUC = val_predictions.csv within 0.002. `compare A B`:
  patient bootstrap of B - A for every readout. Faults are in-distribution for a --quality-mix run, so EyeQ is the
  fair quality test.
- `compare_external.py A B`: paired comparison of two `external_test.py` folders scored on the SAME photos (patient
  bootstrap of the differences in AUC, sensitivity and specificity, each system at its own cutoffs). Self-check:
  recomputes each folder's own numbers with the same resamples and refuses if they differ from its
  external_results.json. Reads finished outputs only, so it adds no look at a set.
- `adapt_site.py`: AdaBN as a deployment step for a NEW clinic (the IDRiD check S15 vs S15a showed it works).
  `adapt --tta-runs <run>_tta... --images <ungraded calibration photos> --out runs\site_X`: each model's 20
  BatchNorm layers re-measure their mean/variance on the clinic's photos (no grades, no weight trained; refuses fewer
  than `--min-photos` 200 and a second calibration into the same folder); saves `model_<i>.pt` (best.pt layout +
  `adapted`), `calibration_photos.csv` and `site.json` with the score scales and BOTH cutoffs exactly as fixed on
  EyePACS validation (no both-eyes, as external_test.py without `--pairs`). `score --site runs\site_X --images
  <photos> --out file.csv`: 8-view TTA with the adapted copies, standardized like validation, referred at both
  cutoffs. Reports nothing about accuracy (no grades): measuring AdaBN stays `external_test.py --adapt-bn`'s job.
- `site_sim.py` (E0 of `PREREG.md`): pretend clinics from EyePACS VALIDATION eyes, to see whether AdaBN's effect
  depends on the clinic's disease rate. Validation patients split in halves (seed 0): a set-up pool and a scored
  clinic (its sick eyes + 1,000 healthy). Each draw: N ungraded set-up photos at sick share p (grades only build
  the batch), then M1 AdaBN and M3 score reset are judged at the plain-view 90%-sensitivity cutoff (recomputed on
  all validation eyes; self-check: AUC = the run's val_predictions.csv). Plus a fixed fake camera (gamma 1.3,
  blur 1.0, JPEG 40). Plain view, CPU-friendly (~20 photos/s on 4 cores); resumable (draws.csv); writes
  e0_results.json with the registered verdicts; refuses a finished folder.
- `site_study.py` (E1-E4 of the plan): pretend clinics on ANOTHER clinic's graded photos (halves by patient; set-up
  batches at sick share p and size N, grades only build the batch). Methods: M1 AdaBN, M2 blended AdaBN
  (`--prior-n`, measured layer by layer since 2026-12-01), M3 score reset, M4 referral-rate reset from a stated rate
  (`--stated-offset`), M5 AdaBN + EM estimate of the batch's disease rate (from the UNADAPTED scores since
  2026-12-01), M6 TENT (BatchNorm scale/shift trained on entropy, `--tent-epochs/lr/batch`, then frozen), M7 cutoff
  from the estimated rate (network untouched), M8 AdaBN + that cutoff, REF graded reset (yardstick, not label-free);
  every row also has the "unsure, refer" readouts (band, and since 2026-12-02 the conformal three answers as `tier_*`
  columns: sick told clear, cleared, unsure; PREREG amendment 3). Reference (cutoff, scale, Platt fit, tier cutoffs)
  from EyePACS validation only.
  Refuses `--sealed` photos; resumable; writes draws.csv + results.json (no verdicts: those are registered before
  each run). The M2/M5 fixes and M6-M8 are PREREG amendment 2 (the 2026-11-26 pilot had both bugs).
- `clinic_suite.py`: the whole clinic study in one command: unpacks the open clinics' tars (DeepDRiD train+eval,
  SUSTech-SYSU, Paraguay; never a SEALED tar), checks their preprocess.json against the run, runs site_study.py
  per clinic at 5/10/20% sick (20 draws; N 200, Paraguay 50) with ONE shared validation pass, and writes
  summary.csv + summary.md (per clinic, plus the worst clinic per method; since 2026-12-02 also a
  three-answer table per clinic: sick told clear / cleared / unsure). `--quick` = 2 draws at 5% and 20% into
  `<out>_quick`; `--add NAME LABELS IMAGES N` adds a used set as report only; `--summarize-only` rebuilds the
  tables. CPU end to end (2026-12-01) with a stand-in model trained on DeepDRiD, not exp15.
- `screening.py`: hand-written blocks shared by site_study.py and screen.py: blended BatchNorm (layer by layer), Platt fit + EM
  disease-rate estimate (Saerens 2002), rate cutoff, unsure band (share of validation eyes near the cutoff) and
  8-view disagreement; conformal three answers (`conformal_cutoffs`, `tiers`, `tier_readouts`: per-class split
  conformal, "clear" only if "sick" is implausible, a promise per class that does not depend on the disease rate);
  ridge logistic regression (`fit_logistic`) and nearest-centre Mahalanobis clouds (`fit_class_clouds`) for the gate.
  `python screening.py` runs its CPU checks (also in selftest).
- `screen.py`: the screener as one tool. `setup` (ungraded clinic photos): AdaBN; with a version-2 `quality_ref.pt`
  in the run, the gate reads the unadapted features (`--gate-features plain`, default) and its quality-score and
  unfamiliar limits are re-placed on the set-up photos at the EyePACS flag shares (`--gate-limits site`, default;
  `eyepacs` keeps them fixed); else the old quality reset (cloud re-measured on the clinic's photos). "Unsure" rule `--unsure-rule conformal` (default since 2026-12-02;
  `--alpha-sick` / `--alpha-healthy` 0.05) or `band` (old), both from EyePACS validation; 8-view disagreement also
  makes a photo unsure. `screen`: one answer per photo: cannot_read (+ `reason`) / clear / refer / unsure_refer.
  Measures nothing (no grades).
- `convert_deepdrid.py`: DeepDRiD (CC BY-SA 4.0, Shanghai, 2,000 photos of 500 patients, 2 photos per eye, DR grade +
  quality labels) -> flat folders per part + labels CSV (`dd<patient>_<view>` names). Parts: train 1,200 + eval 400
  = the fresh clinic for E1-E3; sealed 400 (the challenge's validation part) = the final screener run only.
- `convert_paraguay.py`: the Paraguay set (Zenodo 4647952 v0.2, CC BY 4.0, 757 photos, Zeiss Visucam) 7-step
  grade folders -> 0-4 labels CSV; each photo its own patient. 187 grade 0 only: E1 only.
- `convert_sustech.py`: the SUSTech-SYSU set (figshare 12570770, CC BY 4.0, Shenzhen, 1,219 photos, cite Lin et al. 2020)
  -> flat folder + labels CSV (`su<nnnn>` names); grade 5 (laser scars) replaced by the dataset's own 0-4 re-grades.
  631 grade 0, 46% referable; each photo its own patient (eye side only). Fresh clinic: E1-E3.
- `kaggle_e0.ipynb`: E0 without the laptop: on a Kaggle GPU from any browser, preprocess (512, enhance, tight
  mask), train the exp8 recipe as `kexp8` (~4.5 h), then `site_sim.py` (PREREG.md amendment 1). Save & Run All.
- `kaggle_student1.ipynb` (device plan, phase 4; "Student v1 plan" below): the first real challengers for the
  device model on a Kaggle GPU from any browser. Inputs: the EyePACS dataset + a private dataset with exp15 and rig1
  (`aetheris_student1_inputs.zip`). Links only training- and validation-patient photos (no test photo can be
  opened), preprocesses, rehearses on 64 photos, simulates the rig (training photos; validation eyes typical +
  harsh), trains `rig2a` (plain teacher) and `rig2b` (8 views + both eyes), validates, evaluates against rig1 and
  exp15, applies the written rule and packs `student1_results.zip`. ~6-7 h. The `S1_*` environment variables only
  serve a dry run on made-up photos (done on CPU, end to end).
- `PREREG.md`: the registered hypotheses and rules of the clinic set-up study, committed before each run.
- `convert_airogs.py` (glaucoma arm, `GLAUCOMA_PLAN.md`; separate from the DR paper): the JustRAIGS/AIROGS
  training set (Zenodo 10035093, 101,423 EyePACS eyes, 3,270 referable glaucoma; CC BY-NC-ND 4.0) -> labels CSV +
  flat photo folder, each eye joined with its "Fellow Eye ID" into one patient and renamed `ag<patient>_<eye>`, so
  train.py's patient split works unchanged (55,262 people). RG = level 2, NRG = 0: train with `--target binary`.
  `check` = CPU checks (also in selftest).
- `glaucoma_probe.py` (glaucoma arm, step 1): a frozen DR run's 512 pooled features + a hand-written ridge
  logistic regression (screening.fit_logistic, strength chosen on held-out TRAINING patients) learn glaucoma on the
  training patients of train.py's split; validation only (no test option): AUC and sensitivity at 95%
  specificity with patient-bootstrap ranges, and the run's own DR score as a glaucoma ranking. Writes
  val_predictions.csv that analyze.py reads, so a glaucoma network compares with it paired. `check` (also in selftest).
  `train.py --init` now also takes a finished run's best.pt (stem + stages; pooling and head start fresh).
- `duplicate_check.py` (glaucoma arm, step 4): finds AIROGS validation/test photos that are the same photo as a
  Kaggle 2015 EyePACS one (both from EyePACS): nearest EyePACS photo by cosine of a run's features, cutoff = 99.9th
  percentile of fellow-eye similarities (floor `--min-cos` 0.97), confirmed by 64x64 pixel correlation over the 8
  turns/flips (>= 0.97). Writes candidates.csv / duplicates.csv / check.json; `--move-to` moves the duplicates'
  preprocessed files away, so they drop out while every other eye keeps its split. `check` (also in selftest).
- `convert_ddr.py`: DDR's grading labels (`DR_grading/{train,valid,test}.txt`, lines `<file> <grade>`) -> one CSV
  `image,level` for `--extra-labels`; drops grade 5 (ungradable) and label lines without a photo; refuses duplicate
  names and grades outside 0-5. All of DDR is training data (our validation/test stay pure EyePACS).
- `pretrain.py` (Stage 2): SimMIM-style masked image modeling, written from scratch, for the SAME network as
  Stage 1: hide 60% of the image in 32x32 squares (learned mask color), the ResNet stem+stages encode, a 1x1 conv
  + PixelShuffle redraws the pixels, L1 loss on hidden pixels only. Leaves out every image of the labeled
  validation/test patients (`--exclude-labels`, same `--split-seed` as train.py). Saves `encoder.pt` and
  `last.pt` every epoch (`--resume`), reconstruction pictures every `--example-every` epochs. `train.py --init
  <encoder.pt>` starts disease training from it (same `--depth`/`--pool` required; recorded in config.json).
- `vit.py` (Stage 2b building blocks, not yet wired into pretrain.py/train.py, never trained on real photos): a
  Vision Transformer (patch 16, 2-D sine/cosine positions, pre-norm blocks with hand-written multi-head attention,
  mean-pooled one-score head; ViT-Small default: dim 384, depth 12, 6 heads, 21.6M weights) and an MAE around it
  (75% of patches hidden and dropped from the encoder, 4-block decoder with a learned mask token, per-patch
  normalized pixel MSE on hidden patches only). `python vit.py` prints shapes and runs CPU checks (also in selftest):
  patchify round trip, 75% masking, attention equal to PyTorch's reference, MAE loss falling on a few images.
- `tta.py`: test-time augmentation for a finished run: scores each eye in the 8 exact orientations of a square
  (flips, 90/180/270 turns) and averages. Writes a run-like folder (`<run>_tta`) that analyze.py reads unchanged.
  Validation first (new 90%-sensitivity cutoff chosen there); `--split test` only once, after deciding; refuses
  to redo either. Its self-check: view 1 reproduces the run's own val AUC. `--eval-size N` scores the photos
  resized to N px instead of the training size (same weights; default folder `<run>_tta_s<N>`); the size is stored
  in tta.json, and the test pass and `external_test.py` reuse it (folders without it used the training size).
- `grade_report.py <run or run_tta>`: the 0-4 grade read off an ordinal run's learned cutpoints (median of the
  predicted grade distribution: how many boundaries have P(grade > k) >= 0.5), against the true grade: confusion
  table, exact / within-one agreement, quadratic weighted kappa (hand-written, the 2015 Kaggle metric) with a patient
  bootstrap range. Nothing chosen (cutpoints come from training); validation by default. Not for ensembles/both-eyes
  (standardized scores). train.py now also writes `predicted_grade` into ordinal runs' predictions CSVs
  (`CumulativeLogitLoss.predicted_grade` / `grade_probs`); every other column is unchanged.
- `quality_check.py` (the quality gate, version 2 since 2026-12-02: "is this a photo I know how to read?"): `fit --run R
  --images <its photos>` writes `R\quality_ref.pt` with three checks, all limits set on R's own photos, no checked
  photo's grade read: (1) picture checks for BROKEN photos only (eye area two-sided, detail low; 0.5% tails of
  validation photos; on SUSTech these two track disease, AUC 0.25-0.30, which is why the pilot's gate sent sick photos
  to cannot_read); (2) a learned quality score: ridge logistic regression on the 512 pooled features, fitted on EyeQ
  (`--eyeq-labels Label_EyeQ_train.csv Label_EyeQ_test.csv --eyeq-images <EyePACS folders>`: "Reject" vs the rest on
  TRAINING-patient photos, limit = 95th percentile of ALL VALIDATION-patient EyeQ photos (PREREG amendment 5; `--probe-limit-on good` = the
  old rule, 95th percentile of "Good" photos only, which flagged 30%), test-patient photos refused and
  never opened) or label-free (`--degrade`: clean vs made-up camera faults: blur, haze + noise, glare, bright/dark rim
  crescent, JPEG); (3) "unfamiliar photo": Mahalanobis distance to the NEAREST of two training-photo centres (not
  referable / referable, shared covariance shrunk 10%; Lee et al. 2018), 1% tail. The v1 single-cloud distance and v1
  limits are still stored for comparison. `check --run R --images <folder> --out q.csv`: every measure, every flag,
  `ok` and the first `reason`.
- `gate_study.py`: judges the gate on a clinic with human quality labels (DeepDRiD open part, `quality` 0 = low;
  sealed part refused): per measure AUC for low quality (want high) and for sick (want 0.5), the gate's flag rates by
  quality and by disease (v2 and v1), DR AUC / sens / spec on passed vs flagged and good vs low quality photos, and
  the screener's four answers; each "plain" (run as trained) and "adabn" (two patient halves, each adapted on the
  other), plus clinic-refit clouds for adabn. Patient-bootstrap ranges. Nothing fitted on the clinic.
- `rescore.py --run R --labels L --images I`: validation-only re-scorer: rebuilds the run's validation eyes as
  train.py does (`--split-after-drop` for the pre-revamp order of exp1/exp2), scores them once (plain view) and writes
  `<run>_rescored/val_predictions.csv` + rescore.json, so a run without predictions files (exp2) pairs with later
  runs in analyze.py. Reads old checkpoints (no arch/target/val_auc). Self-check: reproduces the run's own best val
  AUC (best.pt or history.json). No test option, on purpose; refuses to rescore twice.
- `check_labels.py`: authenticity check for a labels file from elsewhere: a finished run scores a random sample
  of its photos (plain view) and reports the AUC against the file's grades and the mean score per grade. Genuine
  labels land near the run's own val AUC; shuffled or mismatched ones near 0.5. Refuses validation/test patients.
- `external_test.py` (Stage 4): scores an external dataset ONCE with a frozen system (its `<run>_tta` folders), every
  choice re-derived from validation exactly as analyze.py does (shared `validation_choices`/`apply_choices`). Reports
  AUC with patient-bootstrap ranges at two cutoffs fixed on validation: standard (90% of sick validation eyes) and
  cautious (>= 90% sensitivity in 95% of validation bootstrap resamples). Messidor-2 formats: adjudicated grades CSV
  (`image_id, adjudicated_dr_grade, adjudicated_dme, adjudicated_gradable`; ungradable photos left out) and the
  pairing file (`left;right`, one row per patient: the patient comes from it, not from the file name). Refuses a
  second scoring into the same `--out`, and photos preprocessed differently from the runs' training photos.
  Grade formats are detected from the columns: Messidor-2, APTOS (`id_code,diagnosis`) or plain (`image,level`).
  `--pairs` is optional: without it (APTOS) each photo is its own patient and the both-eyes blend is OFF, with
  the cutoffs then chosen on unblended validation scores (the Messidor-2 path is byte-identical to before).
  `--adapt-bn` (AdaBN, off by default): the photos are split by patient into 2 halves (seed 0); each half is scored
  by a model copy whose 20 BatchNorm layers re-measured their mean/variance on the OTHER half's images (plain view,
  no grades, no weights trained). Recorded as `adapt_bn` in external_results.json.
- `rig/crop.py` (bench rig, hardware plan): turns Raspberry Pi rig frames (camera through a 20 D lens at a model eye)
  into photos preprocess.py reads like any fundus photo. A raw rig frame has the lens rim and LED glints around the
  floating aerial image, and crop_black_border counts every pixel > 10 as eye, so the crop would be too wide and differ
  per photo. `calibrate --image <one frame> --out rig_calib.json` finds the bright disc once (hand-written Otsu cut,
  erosion to drop thin rims/glints, largest connected group, radius from its area; or `--center X Y --radius R`) and
  writes a `_preview.png` to look at; `crop --calib ... --src frames --dst cropped` cuts that same circle from every
  frame (3% edge margin, black outside, near-black inside lifted to 13 so preprocess.py finds the full circle, turned
  180 degrees since the indirect image is inverted), PNG, refuses a frame of another size; then `preprocess.py --size
  512 --enhance --tight-mask` as for training photos. `check` = CPU checks on made-up rig frames (also in selftest).
- `rig/capture.py` (on the Pi; picamera2 + gpiozero; v1 wiring: ONE white LED via a PN2222 on GPIO12 (GPIO27 until
  2026-12-07: the handheld's LCD needs it for its reset line), `--white-pin`;
  no IR LED unless `--ir-pin` is given; every command takes `--fake <folder>|synthetic` = a pretend camera from saved
  pictures + pretend lights, for the laptop; `Camera(size, lores=AIM_LORES)`, `preview_rgb()`, `aim_controls()` and
  `Lights(dimmable=True).dim()` serve the handheld's aiming preview): `focus` sweeps LensPosition (clipped to the camera's own reported range)
  (dioptres, coarse 0.5 then fine 0.1, sharpness = hand-written variance of the Laplacian on the centre), `settings`
  lets auto exposure/white balance settle once under the white LED and saves the numbers in rig_settings.json, `shoot
  --name printNN [--repeat N]` takes full-resolution lossless PNGs with everything automatic OFF and those numbers,
  white LED on only for the shot, logs asked vs reported settings to capture_log.csv (warns past 5%), never
  overwrites a photo. `check` tests the logic with a pretend camera (also in selftest). Model eye only.
  Since 2026-12-08 every command's lights go through `light_safety.SafeLights` (`open_lights`); `focus` sweeps under the
  dim aiming light, `settings` settles auto exposure over <= 5 flashes of 0.6 s; `--aim-pin 13` = the light-safety board.
- `rig/device_test.py` (rig arm, 2026-12-26; on the Pi): the one command that tries the REAL parts: `python rig/device_test.py
  [camera screen ui flash]` (the v1 bench rig, also the default; `buttons halo buzzer` = the handheld's, only when named). Takes a photo, shows a test picture and the device's own screens (the
  aiming one live), fires the flash twice through `capture.do_shoot` / `SafeLights` and measures it from photos at locked
  exposure (off / on / off / on, 9 x 16 blocks, so room light or movement does not pass for it). What it
  cannot see it asks. WORKS / BROKEN / NOT CONNECTED / NOT SURE + what to check; exit 0 only if all WORKS; report in
  `~/aetheris_tests/`. Light only after Enter, never at an eye. `check` = pretend parts (also in selftest). NOT yet run on real parts.
- `rig/light_safety.py` (rig arm, 2026-12-08; MODEL EYE ONLY, clears nothing for human use): `estimate` = retinal exposure of
  the flash, the aiming light and the all-transistors-shorted fault against ISO 15004-2 / ANSI Z80.36 limits (quoted from
  secondary sources, lower value where they differ: Group 1 photochemical 220 uW/cm2, thermal 0.7 W/cm2, dose ceiling
  2.2 J/cm2): an upper bound for any optics (radiance conserved: tau L pi (d/2f)^2, 7 mm pupil) from the Adafruit 754
  LED's catalogue values at worst case, a modelled cool-white spectrum, A(lambda)/R(lambda) weights; `--measured-*`
  replace guesses. Worst case on the board: flash 131 mW/cm2 A-weighted (ceiling after ~17 s of flash), aiming 5.8.
  `SafeLights`: per-eye (print id) budget 20% of the ceiling per 24 h (never > 50%), 3 photos reserved from aiming,
  flash watchdog 0.7 s, aiming 60 s, light_log.csv + ~/.aetheris/light_ledger.csv (budgets survive restarts), IR refused,
  focus/settings logged but not budgeted (model eye). `hwtest` (Pi): the board's dual-555 timer (A: max on 1.1 s even with
  GPIO12 held high; B: 2.0 s lock-out) read back on GPIO26; with the board the flash is refused without a pass in 24 h.
  Board (rig/PI_SETUP.md section 10): 2-transistor constant-current sink ~9 mA (68 Ohm) + 47 Ohm backstop (<= 20 mA with
  every transistor shorted), TLC556, separate aiming path GPIO13 via 10 kOhm (~0.25 mA). `check` (also in selftest).
- `rig_sim.py` (bench rig, separate arm, NOT part of PREREG.md): simulates what the low-cost rig sees when it
  photographs a matte PRINT of a fundus photo in a model eye, on the RAW photo, in the order light travels: print
  (tones squeezed between ink black and paper white, colour lost, paper fibre texture, ink grain), one warm-white
  LED (uneven, warm cast with locked white balance), cheap 20D lens (sharp centre, softer edge, vignetting, colour
  fringes), residual reflections the polarizer missed (1-3 glare spots, often an axial reflex, plus veiling haze),
  sensor shot noise, then rig/crop.py's field-of-view circle (slightly off-centre, near-black lifted to 13); then
  preprocess.py's OWN functions (512, enhance, tight mask). `make --src <raw folders> --dst D --variants K
  --strength random|mild|typical|harsh --seed S [--names CSV]` writes `<name>__r<k>.jpg` + rig_sim.json +
  rig_params.csv; `preview --image P --out sheet.png`; `check` (also in selftest). Ranges are educated guesses
  until real rig photos exist; numpy + Pillow only (hand-written separable Gaussian blur).
  `frames --src <raw> --names key.csv --dst D [--strength typical --seed 1000]`: full-size pretend CAMERA frames
  (4608x2592 JPEG, the disc at a fixed place turned 180 degrees, lens-rim arc and LED glints around it) named from the
  key's `frame` column (e.g. S001_1), so the Pi's own chain (rig/crop.py calibrate, pi_screen.py setup/screen,
  capture.py `--fake <folder>`) runs on real retina pictures before the camera exists.
- `rig_finetune.py` (separate arm): a COPY of a finished run learns to give, on rig photos, the score the frozen
  original (teacher) gives on the clean photo (self-distillation): loss = (student(clean) - teacher(clean))^2 +
  (student(rig) - teacher(clean))^2 [+ `--labels`: the ordinal grade loss on the rig view, cutpoints frozen]. Label-free,
  so photos outside the clinic study can be used. BatchNorm statistics frozen (AdaBN re-measures them at the rig),
  lr 1e-4 with warm-up + cosine, fixed epochs, LAST epoch saved (nothing chosen on evaluation photos); 10% dev slice
  only for watching. best.pt in train.py's layout + `rig_finetune`, cutoff = the teacher's, marked "not re-chosen".
  `eval --models BASE OTHER --labels CSV --clean D --rig D1 D2 [--adabn] [--views 8]`: AUC clean and per rig set,
  score shift/spread/correlation rig vs clean, sens/spec at each model's clean 90%-sens cutoff, AdaBN by halves,
  paired patient bootstrap (OTHER - BASE; rig cost per model); refuses a finished folder. `validate --run R --labels
  runs\exp15\val_predictions.csv --images <EyePACS processed>`: EyePACS validation only, picks the cutoff there and
  writes val_predictions.csv so analyze.py / tta.py / screen.py work. `check` (also in selftest).
  A stronger teacher (2026-12-22, both off by default = the old targets): `--teacher-views 8` (the target is the
  teacher's 8-view average) and `--teacher-both-eyes W` (target = (1 - W) x own + W x the same person's other eye,
  names `<patient>_left/_right`; `blend_fellow`). Fixed the same day: training with `--labels` crashed on its first
  step (the grade loss was handed a column of scores); no check had run that path, one does now.
- `rig/aetheris_ui.py` + `rig/aetheris/` (rig arm, handheld "Aetheris"): the device screen UI on top of rig/pi_screen.py.
  A 2-inch 240x320 ST7789 SPI LCD mounted landscape (UI drawn 320x240, 2x supersampled with Pillow, turned for the
  panel; hand-written SPI driver: spidev + gpiozero) and two buttons (TRIGGER GPIO5 = shoot / next print, FOCUS GPIO6
  = retake / summary, held = menu with skip, summary, shut down). Screens: boot, ready, analysing (photo + steps,
  worker thread), result CLEAR / REFER / UNSURE / RETAKE (plain reason, score on the conformal tier gauge, "bench demo
  on a print, not a diagnosis"), menu, summary, messages. `demo` (no model or camera, drawn cartoon retinas, real
  timing), `run --site --settings [--fake frames]` (pi_screen's measure_frame / answer_rows / finish: same answers,
  answers.csv and rig_log.csv as `live`), `render [--gif]` (previews), `check` (also in selftest: screens, LCD bytes on a
  pretend SPI bus, button flow, the whole chain with a pretend model and camera). With a bundle heat-map file the
  result screen shows the photo with its Grad-CAM map ("where it looked"; menu "Heat map: on/off", `run --no-heatmap`). Displays: window (Tk), lcd, png.
  Lesion marks and both eyes on the result screen (2026-12-22): `run --marks` (off by default: without it nothing
  changes) loads the bundle's marks model (`pi_bundle.py marks`; same answers, more model time, not timed on the Pi)
  and shows the photo with rings 2 cells wide and a named colour dot per kind found; `--mark-kinds` (default HE EX:
  on simulated rig prints SE and MA marks also fired on glare and noise); menu "Lesion marks: on/off" (off = the heat
  map again); `demo --marks` = pretend rings on the cartoons. When the bundle has a `both_eyes` block and this
  person's other eye was read earlier in the session (print ids `21_left`/`21_right`, `P012-L`/`-R`, or the eye
  picked on the results page), the result screen adds "Both eyes <ANSWER>" (pi_screen.pair_up, as `live`).
  Look (restyled 2026-12-08, "clinical instrument"; theme.py): status bar (mark, AETHERIS, DEMO tag) / content / soft-key
  bar naming what FOCUS (left) and TRIGGER (right) do on each screen; neutral greys, no glows, colour only for meaning;
  an icon per answer; square photo tile; segmented Clear | Unsure | Refer score scale. Behaviour and CSVs unchanged.
  Pins: LCD DC 25 / RST 27 / BL 18 / CE0; LED GPIO12. Wiring: rig/PI_SETUP.md section 7; autostart unit
  rig/aetheris/aetheris-ui.service. `pi_screen.measure_frame(on_prepared=)` shows the processed photo early.
- `rig/esp32_screens.py` + `rig/esp32/aetheris_screens/` (Alejandro): the handheld's screens played on an ESP32 driving
  the same ST7789 LCD (landscape, MADCTL 0x60, built-in SPI only). `export` renders every `aetheris_ui.py render` screen
  at 320x240 and packs them (RGB565, run-length: n < 0x8000 = n copies, else n - 0x8000 literals) into screens.h
  (generated, gitignored, ~0.8 MB of data); the .ino plays them in a loop. Pictures only: no camera, model or buttons.
  `check` (also in selftest): lossless packing, colours, header index.
- `rig/results_web.py` + `src/screenings.html` (rig arm; the page is Alejandro's): the answers live in a browser on the
  home network. `pi_screen.py live --web [PORT]` and `aetheris_ui.py run|demo --web [PORT]` (default 8080) write
  `<session>/web/latest.json` after each step (idle / scanning / the answer with its processed photo) and serve the page
  from the Pi with Python's own http.server (only the page, latest.json, /eye and photos/<frame>.jpg; no password: home
  network only). Open http://<Pi>:8080/ (= screenings.html?poll=latest.json&report=eye). The eye picked on the page
  (POST /eye, kept in eye.json) goes into the next answer: answers.csv/rig_log.csv now end with `views_same_side`
  ("8/8") and `eye`; write_rows adds new columns to an older rig_log.csv once, keeping its rows. `check` (also in selftest).
  Halo (`rig/aetheris/halo.py`, `--halo spi|preview|off`, default off): the lit ring shows the state: cyan breathing
  (ready), OFF while the photo is taken, cyan spinning (analysing), green steady CLEAR, red heartbeat REFER, amber
  rocking UNSURE, blue blinks RETAKE (motion differs per answer, for colour blindness). WS2812B-2020 strip (~24 LEDs)
  on SPI1 (data GPIO20, pin 38; `dtoverlay=spi1-1cs,cs0_pin=16`, `core_freq_min=500`), hand-written encoder (6.4 MHz,
  one SPI byte per LED bit), 30% brightness, 400 mA cap. `aetheris_ui.py halo --gif/--sheet` previews; `halo --halo
  spi` tests the strip. Wiring: rig/PI_SETUP.md section 9.
  Live aiming preview (`rig/aetheris/aim.py`, 2026-12-07): with a camera the "aim" screen replaces "ready": a zoomed
  square of capture.py's small `lores` stream (640x360 YUV420 next to the full-res photo mode, so the shot is unchanged)
  around the calibrated circle, READY when the image is centred (<= 8% of the radius), 90-110% of its size, 85% of the
  ring lit and glare <= 0.5% (guessed limits, `aim.AIM_LIMITS`); FOCUS bar = sharpness / best on this print. White LED
  dimmed by PWM to 5% while aiming (25% until 2026-12-08; `--aim-light`; `capture.Lights(dimmable=True)`), off after 30 s without a press
  (`--aim-timeout`) and on every other screen; full only for the shot. FOCUS on the aim screen = light off/on (summary
  moved to the menu); `--no-aim` = the old screen. The LCD gets only the 184x184 camera window per frame (partial
  CASET/RASET update); `bench` times each step. Model eye only. Not yet run on the Pi's camera, LED or panel.
  Point-and-shoot (`rig/aetheris/autocapture.py`, 2026-12-08, `--auto on` default): on the aim screen ONE cue at a time
  (centre with arrow, size with chevrons, glare, focus = within 90% of the sharpest seen on this print (glare-free
  frames only), steadiness = centre/size moving < 4% of the ring over 0.4 s), then a 0.5 s countdown arc and the
  device shoots itself: `capture.do_burst` (LED full + locked settings together, frames dropped until the camera
  reports them, `--burst` 3 full-res frames, sharpest kept by `rig/fast_sharpness.py` = Alejandro's src/sharpness.cpp
  via ctypes when built, else numpy; `burst_log.csv`). TRIGGER always shoots by hand; menu "Auto-capture: on/off";
  the next print is armed only after the old one is taken out (picture dark 0.4 s), a RETAKE answer re-aims the same
  print armed. Optional beeps (`beeper.py`, `--beep buzzer` = passive piezo on GPIO23 pin 16, or `audio`). Limits and
  direction words are guesses (`autocapture.LOCK`, `GUIDE_WORDS`, `SIZE_CLOSER`). The burst's flash goes through
  light_safety.SafeLights like every shot (counted against the print's budget, refused once it is used) and is kept
  within `BURST_FLASH_SHARE` (60%) of the 0.7 s flash watchdog. Checked on simulated frames only. PI_SETUP section 11.
- `rig/rig_screen.py` (rig arm, laptop): raw rig frames in, one answer per photo out. `setup --calib rig_calib.json
  --frames <>= 200 frames of DISTINCT set-up prints> --tta-run runs\rig1_tta --out runs\rig_site1` and `screen --site
  runs\rig_site1 --frames <session> --out <new folder>` chain the project's own tools as separate printed commands:
  rig/crop.py crop -> preprocess.py (512, enhance, tight mask) -> screen.py. Answers: retake (the gate's cannot_read,
  with `reason`) / clear / refer / unsure_refer, plus `print_id` (frame name before the last `_<n>`) and a plain
  message ("bench demo on a print, not a diagnosis"); answers.csv per session and a running `<site>\rig_log.csv`.
  `--adabn off` by default (rig1 loses AUC with AdaBN); the set-up frames still place the gate's limits.
  `screen.py setup --adabn on|off` (default on = the old behaviour) is the switch it uses.
- `rig/pi_screen.py` (rig arm, ON the Pi, no PyTorch: numpy + Pillow + ONNX Runtime): raw frames in, one answer each.
  In memory, exactly the laptop chain: rig/crop.py's `crop_circle` -> preprocess.py's `preprocess_image` (factored out of
  process_one, same steps) -> the same JPEG q95 step -> model.onnx (score + 512 features; 8 views by numpy flips/turns
  if the bundle says so) -> the version-2 gate and screen.py's conformal rule, re-written in numpy. `setup --bundle B
  --calib C --frames <>= 200 DISTINCT set-up prints> --out SITE` (gate limits placed on these frames, no AdaBN; the
  quality score flags the worst `--quality-share` of them, default 0.05 since 2026-12-06, was the EyePACS ~0.30),
  `screen --site --frames --out`, `live --site --settings rig_settings.json --out` (shoot with capture.py and answer at
  once; `--fake` on the laptop). Answers retake / clear / refer / unsure_refer, answers.csv + processed photos per
  session, running `<site>/rig_log.csv`. `check` (no torch, pretend model; also in selftest).
  Both eyes (2026-12-22; only when bundle.json has a `both_eyes` block): a readable photo of each eye of one person in a
  session (print ids `21_left`/`21_right` or `P012-L`/`P012-R`, or the eye picked on the results page) also gets a pair
  answer, `pair_up`: view scores blended 60% own / 40% other eye's mean, judged by `decide` with the blended cutoffs;
  last readable shot per eye, a retake photo never blended. Single-photo columns unchanged; answers.csv/rig_log.csv end
  with `person`, `pair_with`, `pair_score`, `pair_answer`, `pair_fellow_answer`. On the Aetheris result screen since 2026-12-22 ("Both eyes REFER").
  `bench --site --frames`: median seconds per step of one photo (load, crop, preprocess, jpeg, model, picture checks,
  gate + answer; `measure_frame` now returns `timing`), writes nothing; run it on the Pi. `--also other.onnx` times
  another copy of the network (e.g. an 8-bit one) on the same photos and prints how far its scores are.
  Lesion marks (2026-12-22; only with the bundle's marks file, `pi_bundle.py marks`): `screen --marks` writes
  `<out>/marks/<frame>.png` (the processed photo with rings: MA cyan, HE red, EX yellow, SE pink; `heat_overlay.mark_rings`)
  and prints the kinds found; `open_marks_model` reads model_marks.onnx (model.onnx's network + `cam` + `marks`, one
  pass; the lesion head runs on the plain view only). Answers and CSVs unchanged. On the Aetheris screen with `aetheris_ui.py run --marks`.
- `rig/compare_answers.py --answers <answers.csv> --grades <scored_grades.csv>` (rig arm, Pi or laptop, csv module only):
  answers per true class (referable = level >= 2), referable prints sent on / told clear, not-referable prints
  cleared, retake by class, seconds per photo. `check` (also in selftest).
- `rig/improve_loop.py` (device arm, plan phase 3, 2026-12-22; outside PREREG.md; trains nothing, changes nothing on the
  device): the retrain loop's books and gates. The device runs a frozen champion bundle; a challenger trained offline
  replaces it only through here. `intake --ledger L --answers <answers.csv / rig_log.csv>`: every new person (print)
  gets ONE split for good, from a sha256 hash of the id (train 70 / gate 15 / sealed 15), or `--assign gate --reason`
  for a whole batch (the first print sheets are EyePACS VALIDATION eyes: never training); moving anyone later is
  refused. `correct` (true grades, append-only corrections.csv, newest row counts), `pick` (what to grade next: train
  split = unsure, views disagree, unfamiliar, `--near N` the cutoff, plus a hash-random 10%; gate and sealed = all;
  to_label.csv is blind), `export` (graded TRAIN prints only), `challenge` (champion and challenger answers.csv on
  the SAME frames; graded gate-split prints only; seven gates: clean = EyePACS validation paired AUC range above
  -0.007 (analyze.py's patient bootstrap), gain = paired AUC range above 0 on the gate prints both could read,
  safety = referable told clear <= 5%, fair gate = retake gap referable - not referable not wider than the
  champion's, pi path = bundle check passed, speed <= 2 s on the Pi (`--pi-seconds`), code = selftest log; a gate not
  checked is not passed; one verdict per folder and per challenger, where a bundle = network + views + scale +
  cutoff + tiers; challenges.csv keeps the history), `promote --signed-by` (records a person's sign-off for an
  eligible verdict; copies nothing), `sealed` (once per bundle, report only). intake/correct/pick/export/promote use
  Python's own modules only (run on the Pi). `check` (also in selftest). Steps: rig/PI_SETUP.md section 12.
- `rig/pi_bundle.py` (rig arm, laptop/cloud, needs PyTorch): `both-eyes --bundle B --val <the run, or its _tta folder
  for an 8-view bundle>` (2026-12-22) writes a `both_eyes` block into an EXISTING bundle.json: w, the 90%-sensitivity
  cutoff and conformal tiers of the blended score, chosen as `analyze.py --both-eyes` does on the validation scores the
  bundle's own cutoff came from (another folder is refused); model.onnx and gate.npz untouched (no new rig setup);
  check: pi_screen.pair_up = analyze.py's blended score on every validation eye. `marks --bundle B --head <lesion_head.py
  train folder> --data <its prepared photos>` (2026-12-22) adds model_marks.onnx + marks.json (kinds, words, mark
  cutoffs) to an EXISTING bundle without changing it; checks on 32 of the head's validation photos: score/features =
  model.onnx's, maps = the PyTorch head's, same marked cells; refuses a head trained on another network. `heatmap --bundle B --run R --images <EyePACS val
  processed>` adds model_cam.onnx (model.onnx + a third output `cam`, heatmap.analytic_cam, same pass) + heatmap.json
  (colour floor/scale from R's validation eyes) to an EXISTING bundle without changing it (no new rig setup); checks
  on 32 photos: score/features = model.onnx's, maps = PyTorch Grad-CAM (1 and 8 views). rig1 (2026-12-07, cloud):
  score diff 0, map diff 8e-7 of full heat, ~5% more model time. pi_screen.py uses it via `open_heat_model`
  (`screen --heatmaps` -> <out>/heatmaps/*.png). `build --run R [--tta-run R_tta] --images <EyePACS val
  processed> --out B` packs model.onnx (outputs score + features), gate.npz (R's OWN version-2 quality_ref.pt, refused
  otherwise) and bundle.json (prep flags from config.json, validation scale, 90%-sens cutoff, conformal tiers; views 1
  from val_predictions.csv or 8 from the tta folder, never mixed), then checks the Pi path against the PyTorch tools
  (tta.eight_views, quality_check measures/gate, screen.py rule) on real photos and exits 1 on any difference past
  `--tol`. `check` (random net + toy gate; also in selftest). Setup steps for the Pi: `rig/PI_SETUP.md`.
- `rig/print_sheets.py` (rig arm): true-size print sheets (default letter, 21 mm fundus disc for the 30 D lens (`--diameter 18`-19 with a 20 D), 300 dpi; also a4, 8x10,
  5x7, 4x6) of RAW photos for the model eye, with a 50 mm ruler to check "actual size", print ids under each disc,
  manifest.csv (print id, role, photo, sheet, row, col, centre in mm) and the scored prints' grades ONLY in
  scored_grades.csv (blind photographing). One eye per patient; set-up (U001...) and scored (S001..., fixed
  referable share) patients never overlap; `--exclude` CSVs (column image) are refused. `check` (also in selftest).
- `rig/export_model.py` (rig arm, handheld): a checkpoint -> `model.ts` (TorchScript) + `model.onnx` (ONNX Runtime),
  input RGB 0..1 (N, 3, S, S) after preprocessing, normalization inside, output the raw score; `--views 8` puts the
  8-view average inside. Checks PyTorch vs both files on `--n-check` real photos (max difference, same refer/clear
  answer, CPU time per photo) and exits 1 above `--tol` 0.001; export.json holds the input spec, cutoff, cutpoints
  and checkpoint hash. `check` (also in selftest).
- `hardware/handheld_case.py` (rig arm, handheld v2, model eye only): parametric pistol-style case written in build123d
  (`pip install build123d`, not in requirements.txt). One sculpted body: a loft through `BODY_SLICES` (superellipse
  cross-sections: round barrel swelling at the lens, slim waist, squircle head), cut by an angled back "visor" covered by
  2 mm smoked black acrylic (laser-cut, `visor_glass_2mm.dxf`; LCD right behind it, no window); a halo ring in a groove,
  lit by a 5 mm addressable LED strip in a channel under it (wires in a 3 mm channel on the seam to the head); fading hexagon vents; two-tone (white halves; black lens hatch, trigger and
  grip pads set flush into the grip's sides, added 2026-12-07); a
  magnetic lens hatch (felt-lined slot, never glue the lens); eyecup; crossed polarizers hidden on the camera wall
  (keyed LED cap + camera ring turned until glare is darkest, clamped by one M2 screw; replaced the filter card 2026-12-07). Hollowed and cut at y = 0
  into left/right halves (all M3 screw heads on the left, each under a flush white plug; 1 mm V-groove along the seam: each half's outside edge chamfered 0.5 mm).
  Also (2026-12-07, "premium" pass): metal-look accent ring behind the eyecup, "AETHERIS" (the product name) inlaid in black on the head's right side (logo_inlay),
  "30 D" on the hatch; eyecup and grip pads meant for black TPU. Head: Camera Module 3 on the camera wall, Pi 4 upright behind
  it, 2-inch LCD + focus button on the visor; grip: slim power bank + a sculpted black trigger (since 2026-12-08: curved finger rest
  with grip grooves sweeping into a 13.5 mm lip, `TRIGGER_PROFILE`; pressed in, tips on a hidden 3 mm pin; its tab clicks a KW11-size lever microswitch at ~3 degrees; ledge = rest
  stop; the loop handle was removed 2026-12-07 at Andrew's request). Every size is a named variable (MEASURE
  ones first); `--params my_case.json` replaces any of them and `derive()` recomputes the derived sizes (2026-12-08). `hardware/case_sizer.html`:
  a three.js page with sliders over the same numbers, the bought parts inside, 17 fit checks (about 1 mm) and Copy JSON/Python for `--params`. `python hardware/handheld_case.py` writes print-ready STL + STEP per part and an assembly STEP to
  `hardware/out/` (~7 min). Seams of the lofts must not lie on y = 0 (the halves' cut fails). Halves ~240 x 241 mm
  (~256 mm bed); whole case ~245 x 72 x 241 mm since the 2026-12-07 slim-down (head hugs the upright Pi 4). v0 (boxes) and v1 (revolved barrel + rounded box) are in git history.
- `ehr/` (2026-12-10; replaced `dashboard/`, the mock clinic dashboard, and its GitHub Pages deploy; both are in git
  history; SYNTHETIC patients only): ophthalmology EHR + practice management. `ehr/backend` (FastAPI + Postgres 16):
  schema (patients, encounters, clinical_findings OD/OS incl. anterior chamber, billing_claims, audit_logs), row-level
  security per clinic (API connects as `ehr_app`, clinic set per transaction from the JWT), writes audited by triggers
  and reads by `audit.read()`, audit log append-only even for the owner, argon2 + forced TOTP MFA + 15-min JWTs.
  45-second visit: technician vitals -> `POST /encounters/{id}/process` (deid.py masks name/DOB/phones/dates/IDs, then
  scribe.py: `SCRIBE_PROVIDER=mock` offline keyword parser or `anthropic` = Claude structured outputs with the
  blueprint's prompt, default model claude-sonnet-5-5) -> `scribe.check` re-applies laterality (-RT/-LT/-50), visit-code
  and a demo NCCI pair table in code -> `POST /sign` saves findings + billing_claims, locks the note. `ehr/web`: Next.js
  PWA (sign-in + MFA, worklist, visit screen; in-browser Whisper `onnx-community/whisper-base.en` via transformers.js in
  a worker, WebGPU or WASM). Billing: sign -> Redis queue (after commit) -> `app.worker`
  -> `x12.py` 837P -> `clearinghouse.py` (stub writes outbox/*.837; Waystar slot raises until contracted) -> claim status
  on the Claims page. 2026-12-10 lifecycle (migrations 003-004, `ehr/PLAN.md` = capability matrix): front desk role,
  schedule + check-in (270/271 stub), technician intake (a different value on file -> 409 unless confirmed), prepared
  encounter context (`context()`: chart lists, previous visits, tasks, eligibility, `cds.py` alerts, each with source +
  date, no AI), `scribe.review()` (evidence quote must be in the dictation, quote's eye must match the field, hedged words
  -> uncertain, dictated vs tech IOP), blocking items + stop alerts re-checked at `/sign`, append-only `notes` versions
  (ai_draft / signed / amendment, original dictation kept), sign -> problems, medications (`erx.py`: not live, never
  'sent'), tasks, recall, claim (one per encounter; NCCI or clinic policy -> 'review' for the biller), 999/277CA,
  `/reports/metrics` (physician seconds, % under 60 s). `tests/test_lifecycle.py` = the brief's 24-step scenario +
  failure cases. `pytest` runs against a real Postgres (`EHR_TEST_ADMIN_URL`). Public demo: `NEXT_PUBLIC_DEMO=1`
  builds ehr/web as a static site with a fake backend in the browser (`lib/demo.ts`), deployed to GitHub Pages by
  `.github/workflows/pages.yml`; the visit page is `/visit?id=` (static hosting has no `[id]` routes). Not HIPAA-compliant by code alone: see ehr/README.md.
  Hardening (2026-12-10, migration 005): `/sign` needs the latest `draft_version` and the server re-reviews the final
  note itself (`signing.py`: only acks of open items count, edits never clear warnings, provenance + corrections
  stored); DB triggers lock signed visits; `/tasks` queue from the identity; biller/front-desk chart sections;
  `APP_MODE` (production refuses mock AI, stub clearinghouse, demo coding); `ScribeError` per failure, never a mock
  fallback; provisional drafts (`?provisional=true`) never stored; coding rules versioned in `app/coding_data/`;
  failures become owned tasks; browser telemetry; psycopg_pool; `bench.py`; CI `.github/workflows/ehr-ci.yml`
  (pytest, tsc + build, `ehr/web/e2e/demo.js`).
  Recall fix (2026-12-10, migration 007): `/sign` completes only the recalls named in `fulfilled_recalls` (open recalls
  of that patient; the visit screen pre-ticks the one the appointment was booked from), recording the visit, who and
  when; a completed recall cannot change. Before, signing closed every due recall of the patient. `tests/test_recalls.py`; `ehr/web/e2e/recalls_real.js` (run by
  `e2e/real_stack.sh`, CI job "EHR real-stack e2e") drives the real `next start` app against FastAPI + Postgres.
  Follow-up list (2026-12-22, migration 018): the recall itself is the front desk's work item (no "Book follow-up" task any
  more). 'due' = to book (`GET /recalls`, Tasks page, `components/FollowUps.tsx`), 'scheduled' = has a live appointment.
  No-show, cancel, or a visit signed without ticking it -> 'due' again; a missed/cancelled appointment booked without a
  recall gets one; past appointments never checked in are asked about (`GET /appointments?unresolved=true`); it ends only
  as 'done' or 'closed' (`POST /recalls/{id}/close`, reason required; a doctor-ordered one becomes a provider task).
  `tests/test_follow_ups.py`, `ehr/web/e2e/followups_real.js`.
  Task outcomes (2026-12-22): `POST /tasks/{id}/done` needs `resolution` and takes `outcome` done | waiting (stays open, note
  added to `detail`, `check_on` = new due date, <= 180 days) | not-done ('cancelled'; an order, referral, Rx or clinical question goes to the providers
  as a 'clinical' task). A referral's `done` = its report is back (sent = waiting): it makes
  a provider task "Read the report: …"; not-done = "No report: …". The chart lists closed ones. Orders whose words want them
  within 3 days (`order_due`: "today", "urgent", "within 48 hours") are `tasks.urgent` (migration 021), first in the queue; each `waiting` on one is <= 7 days
  ahead and makes a provider task "Still waiting: …" (so does any order/referral put off again after 90 days). `next_day_return`: "return
  tomorrow" is its own dated recall beside a later one. An order, referral or Rx the staff still have open past its time is on the
  provider's Tasks page (`GET /tasks/overlooked`, derived; `overlooked_after`: urgent 0 days, Rx 2, else 14 or the title's own interval), and so is a doctor-ordered recall with no live appointment a quarter of its interval (<= 30 days) past due (kind 'recall'; `LATE_AFTER`); booking one later than that makes a provider task "Return visit booked late" (`_booked_late`), closed when that booking ends (`_late_booking_over`). Unread or outdated images filed
  outside a visit are on the provider's Tasks page until read (`GET /imaging/unread`, derived, no task rows). A referral's report
  itself (PDF or page photos; 2026-12-22, migration 026) is filed by the front desk with `POST /tasks/{id}/report`: a study of kind
  'outside_report' (`tasks.report_study_id`) on that same unread list, instead of the "Read the report" task; removing its last page opens the
  referral again. `tests/test_outside_reports.py`. A finished order is news too (2026-12-22): `done` on one makes the provider task "Read the result: …"
  (urgent if the order was), unless its report was filed the same way (technician) or `result_to_read: false` says nothing is left to read (kept in the resolution). `tests/test_task_outcomes.py`, `ehr/web/e2e/tasks_real.js`. The
  patient page must open for roles whose chart lacks sections (`CHART_SECTIONS`): missing = left out, never "none".
  Claim recovery (2026-12-10, migration 008): the claim row is the billing job (outbox); the worker polls Postgres
  (`claim_jobs_due`, owner-rights ids only) and Redis is only a wake-up nudge; lease -> submit -> record, "not sent"
  retried with back-off, anything ambiguous or a dead worker's lease -> 'error' + biller task; CLAIM audit rows.
  `tests/test_claim_outbox.py` (incl. the real worker process with Redis down/up and a kill/restart).
  Sign-in throttling (migration 010, Phase 0.3 / C-4): attempts reserved in Postgres before checking (`auth_gate` /
  `auth_finish`, SECURITY DEFINER, no table access for ehr_app); code 5 wrong / 5 min per account -> 6th refused +
  15-min lock; password 10 / 15 min per email (unknown emails alike); IP 30 / 15 min; success clears the account
  counter only; admin `POST /users/{id}/unlock`; accepted TOTP steps in `totp_used` (unique, monotonic, no codes
  stored); AUTH audit rows; `TRUSTED_PROXIES` for X-Forwarded-For (Next.js passes a client's header through: the
  TLS proxy must set it). `tests/test_auth_throttle.py`, `ehr/web/e2e/auth_real.js` (run by real_stack.sh).
  Sessions (migration 011, Phase 0.4): server-side `auth_sessions` started at the TOTP step; access JWT carries `sid`
  and every request checks it in Postgres (revoked / idle 30 min / absolute 12 h / disabled -> 401, DB down -> 503);
  refresh token in an HttpOnly SameSite=Strict cookie (Path /api/auth, only sha256 stored), rotated by `/auth/refresh`,
  a reused one revokes the session; `/auth/logout`, `/auth/logout-all`, `/auth/sessions` (+ revoke own),
  `/users/{id}/disabled`; a trigger ends sessions on a new password hash / MFA secret / disable. Web: one refresh at a
  time across tabs (`lib/tablock.ts`: Web Locks, else an IndexedDB lease taken in ONE readwrite transaction, 15 s,
  ownership re-read right before sending; refresh answer window 10 s, server rotation capped at 5 s), polls send
  `X-Aetheris-Background: 1`, Sessions page. Every page load asks `GET /auth/me` before rendering anything; only a 401
  signs out; 503 / network / timeout -> "cannot reach the server" with Try again, no page content (PR 71 review).
  Migration 013 (PR 71 final review): a refresh whose answer was lost/delayed or whose tab was suspended past its lease
  after the server rotated is recoverable: the web app sends a random op id per refresh operation (`X-Aetheris-Refresh-Op`,
  localStorage until 200/401), the new token = HMAC(server key, old token, op id), so the same old cookie + same op id
  within `REFRESH_RECOVERY_SECONDS` (120) while the new token is unused gets the SAME token again (`refresh_recovered`);
  anything else with a used token is still reuse. One cookie NAME per token (`aetheris_refresh_<16 hex>`), so a late
  answer adds a cookie instead of overwriting a newer one; the server uses the live token among those presented and
  ignores used ones only when the live one of the SAME session came with them (a used token of another session ends that session as reuse; review 4). `tests/test_refresh_recovery.py`, `ehr/web/e2e/refresh_recovery_real.js`
  (`E2E_SCRIPTS=<script> bash e2e/real_stack.sh` runs one).
  Migration 012 (PR 71 review 2): a role or clinic change ends the user's sessions (trigger, reason `role_changed`,
  audited from/to) and `session_check` also compares the token's role with the database's; admin `POST
  /users/{id}/role` (own clinic, never oneself); `session_purge()` (worker, hourly) deletes sessions ended > 30 days.
  `tests/test_sessions.py`, `tests/test_roles.py`, `tests/test_migrations.py` (upgrade from 011 = fresh schema),
  `ehr/web/e2e/sessions_real.js`, `ehr/web/e2e/refresh_real.js`.
  Imaging Center (migration 014, Phase 2A): `app/imaging.py` routes (patient/visit studies, raw-body upload, signed
  image links bound to the session, remove with reason, replace), `app/storage.py` (S3-compatible via boto3, or a local
  folder refused in production; no fallback), `app/dicom.py` (pydicom metadata, laterality from the file never
  overridden, patient name/DOB compared with the chart then dropped, PNG preview), web `components/Imaging.tsx` (chart +
  visit panels, side-by-side review) and `/imaging?id=` viewer. `tests/test_imaging.py` (incl. moto S3, 013 -> 014
  upgrade), `ehr/web/e2e/imaging_real.js`. No DICOMweb/DIMSE yet.
  PR 72 review: identity = structured PN (family + given per representation) + DOB, `match` only if all three agree,
  any conflict -> `mismatch` (409 naming the fields, confirm to store), missing -> `incomplete`; field names only in
  `identity_detail`; DICOM Patient ID unused. Removal: row 'deleted' + jobs in `imaging_object_cleanup` (same txn, durable
  outbox), tried after commit, retried by `app.worker` (`app/imaging_cleanup.py`, back-off, admin task after 3 failures,
  admin `GET/POST /imaging/storage/cleanup[/retry]`); `file_deletion` done/pending reported truthfully. Signing refused
  while an image of the visit is 'uploading' (trigger `encounter_sign_waits_for_images`; image trigger locks the
  encounter FOR SHARE). `tests/test_imaging_safety.py` (identity cases, deletion/retry/restart, 4 real-Postgres races).
  PR 72 review 2: identity compared Unicode-aware (NFKC + casefold, combining marks kept: सीता != सती), one PN
  representation at a time in the chart's script; accents-only or extra given words -> `uncertain` (needs confirming,
  never a match). Confirmation = server-signed token from the 409 (file sha256 + patient + study + user/session +
  findings) sent back as `X-Identity-Confirmation` + `X-Identity-Confirmation-Reason`; reason in `identity_detail` and
  an audit row. One successor per image (unique index); `_finish` stores a replacement only if its original went
  stored -> replaced in the same txn, else failed + cleanup + 409. Reads: `imaging_reads` history; images changing after
  a read -> `read_outdated_at` + provider task, sign refused until a new read (`read_status` none/current/outdated).
  `tests/test_imaging_review2.py`.
  PR 72 review 3: `image_revision` per study (bumped only by the image trigger) + `imaging_revisions` (what changed);
  `PUT /imaging/{id}` needs the `image_revision` the viewer showed (row locked, compared in the same txn; stale ->
  409 `images_changed` with the changes; viewer keeps the text and needs an explicit re-review box); one review event
  per revision in `imaging_reads` (`kind` read | no_images), so identical words after a re-review are allowed; all
  images removed -> `POST /imaging/{id}/resolve-no-images` (provider, reason) = `resolved_no_images`, then signing
  works. `tests/test_imaging_reads.py`.
  PR 72 final round: reads / resolution / removal / identity reasons trimmed (Unicode whitespace + zero-width, `app/textcheck.py`)
  before length checks, stored trimmed; DB `imaging_text_ok` refuses blank or untrimmed new text (pre-014 reads kept).
  `tests/test_imaging_text.py`.
  Ambient sessions (migration 016, 2026-12-20; `app/ambient_ehr.py`, contract `docs/AMBIENT_EHR_API.md` = `ambient-ehr/1.0`):
  the PR 78 engine as an encounter workflow under `/ambient/v1`, OFF unless `AMBIENT_ENABLED=1` (plain 404 first; production
  refuses the flag; `AMBIENT_SNAPSHOT_KEY` >= 32 chars). Provider + own encounter + RLS; session state = engine snapshot
  pgp_sym_encrypt'ed in `ambient_sessions` (restored per request, so restarts are invisible), holds mirrored forward-only in
  `ambient_identity_holds`; encounter FOR UPDATE then session row. consent/start, segments, pause/resume/stop, discard /
  withdraw-consent (erase snapshot + unsigned ambient AI draft via `ambient_redact_draft`), identity-resolutions (actor and
  patient from login/encounter), finalize -> next `notes` ai_draft (request_id + same-state dedup, needs
  `expected_draft_version` + `expected_working_revision`, physician edits passed as physician_entered). Engine blocking issues
  are carried into the value-bound review (`review_protocol.carried`; identity items not confirmable). Trigger
  `encounter_sign_ambient_guard`: no sign while recording/paused, with an unresolved hold, from a discarded/withdrawn or
  outdated ambient draft; signing closes sessions. Worker `ambient_purge()` after `AMBIENT_RETENTION_HOURS` (12).
  `tests/test_ambient_ehr.py` (30, real Postgres).
  Claim corrections (migration 017, 2026-12-22; audit C-2): `app/claims.py` `GET /claims/{id}` (all versions) and `POST
  /claims/{id}/correct` = a NEW claim row (`replaces_claim_id`, reason, always 'review'); the old row gets `superseded_at`
  and is frozen by trigger; one LIVE claim per encounter (partial unique index). Payer processed the old one -> CLM05-3 7 +
  REF*F8, else original; REF*G1 prior auth. Codes/sides beyond the first (signed) claim need the physician's yes before
  approval (`unsigned_codes`; provider task -> `POST /claims/{id}/answer` = amendment whose `billing_codes` are ALL of that claim's codes; the last yes replaces the signed set; free text never counts). `/resubmit` = unchanged resend, rejected/error only.
  `tests/test_claim_corrections.py`, `ehr/web/e2e/claims_real.js`.
  Unanswered claims (migration 020, 2026-12-22): `GET /claims` = EVERY unpaid live claim + the 200 paid last (before: the 200 newest
  of any status, so older unpaid ones vanished); `/claims/count` = the sidebar's number (no audited reads). `claim_overdue()` (SQL, used by the API and
  the trigger): sent and no answer for 30 days, or since `check_on`. Then `POST /claims/{id}/still-waiting` (note + date, <= 60
  days) or `/correct` (payer has no such claim, or its number); the first sending stays on file, its late 835 can still be posted
  (`/remit` on the replaced row), and then the unsent replacement is refused at approval until corrected (SQL `claim_outdated`, also
  checked at resend and by the worker right before sending). A claim not sent
  for a day is flagged (`stuck`: worker down?). `tests/test_unanswered_claims.py`.
  Closing (migration 022, 2026-12-22): `POST /claims/{id}/close` (reason) ends a claim in review, rejected, error, denied or late: status and
  history stay, `closed_at` takes it off every work list, it can never be sent again (trigger), `/correct` bills it as a new claim, a late
  835 is still posted. If an earlier version was never answered, closing makes a biller task to ask the payer in 14 days. `tests/test_close_claims.py`.
  Patient payments (migration 023, 2026-12-22): `app/payments.py` `GET /balances`, `/patients/{id}/account`, `POST /patients/{id}/payments`
  (payment or refund; the client's `payment_id` makes a repeated save one row), `/payments/{id}/void`; front desk, biller, admin. Append-only
  `patient_payments`; never more back than came in (trigger, patient row locked). Balance = SQL views `visit_shares` (per visit the
  newest claim version the payer PAID) minus payments; negative = paid ahead. Recording only, no card processing. `components/Account.tsx`,
  `/balances`, `tests/test_patient_payments.py`, `ehr/web/e2e/payments_real.js`.
  Taking back a paid claim (migration 027, 2026-12-22): `POST /claims/{id}/void` = a new row, frequency 8, codes of the paid version, 'review' first;
  processed = 'paid' with $0 (`_taken_back`). SQL `claim_cancelled` = the claim it named + what that had replaced (by payer number); other paid versions stand (`_standing`). `tests/test_void_claims.py`.
  A claim's insurer (migration 028, 2026-12-22): `billing_claims.payer_id/member_id` = where it was sent, stamped by the worker at each sending
  (before, every 837 took the insurer from today's chart, so a correction after a plan change went to the new insurer with the old one's number).
  Same insurer = the chart's member ID; another one on the chart = `/correct` needs `send_to`, `/resubmit` refuses. Numbers of another insurer
  never count (`_same_insurer`). NULL = never sent, or sent before 028. `tests/test_claim_insurer.py`.
  Second insurer (2026-12-24, migration 053, `app/insured.py` = plans and who holds them, `app/second_claims.py`, `components/Insurance.tsx`, `SecondClaims.tsx`): behind one button, so nobody with one insurer sees more boxes. WHICH INSURER IS FIRST IS THE CLINIC'S WORD, never guessed.
  When the first one has paid, the rest goes to the second by itself (837 with what the first paid) and the patient owes nothing until it answered (`visit_shares.waiting`); what Medicare passes on itself is only recorded, never sent. ONE ROW OF `second_claims` = ONE CLAIM ONE INSURER GETS: a new try is a new row,
  the old one stays so that its late answer still counts, and whether a row counts is derived (`STANDS`), never written. Only the plain case goes out alone: had this insurer anything for the visit before, as first or second (`had`), a person says what it has on file. Two rules that concluded that from numbers were broken in review: do not bring
  them back. Both plans can be with ONE insurer (both parents): compare payer AND member (`claims._plan`, `_same_plan`), a number of one plan never goes to the other. A plan entered after the first one paid makes rows in 'review' for what the patient still owes (`entered`); taken off again, they end (`gone`). Tasks in `SECOND_TASKS` are ended by a person only.
  Lock order: visit, prices, first insurer's claims, second claim, patient. Three full reviews and one of the last fixes, each with random steps of a clinic whose sums were known (`test_any_order_of_steps_leaves_the_right_balance`): use it (SEED=n) after any change. Browser stacks side by side need a tree each: the API address is baked into the build.
  BEFORE REAL CLAIMS a biller must confirm the rules. Gaps: Medicare as SECOND insurer (needs a reason code nobody asks for), everything but Medicare is called commercial, a denial by the first insurer is not passed on, eligibility only of the first one, no start or end date of a plan, three insurers, no "still waiting" for second claims, real 835 adjustment
  codes are not repeated, the holder's name is not masked before the AI, not in the demo. `tests/test_second_insurer.py`, `ehr/web/e2e/second_insurer_real.js`.
  Write-offs and self-pay (migration 037, 2026-12-22): clinic rules `clinics.writeoff_limit` (50) and `self_pay_discount` (0), `GET/PUT /clinic/billing-rules`
  (admin; Balances page). A write-off = a `patient_payments` row with kind AND method 'writeoff' (its void keeps the method), limits in the trigger; `received` is money
  only. It names the charge it forgives (`for_claim`) and stops counting when a correction replaces that claim. No insurer on the chart at signing = claim in 'review', approval refused; `POST /claims/{id}/bill-patient` closes it with `self_pay_amount`, only if no
  insurer decided any version (a failed one: `not_on_file`); worker and `/resubmit` refuse without an insurer (`claims.no_insurer`); `/correct`, or any insurer's late answer (`self_pay_stands`), ends the charge. `tests/test_writeoffs_self_pay.py`.
  Clean claims (2026-12-23, migration 041, `app/charges.py`, `app/drug_words.py`, `/claims/prices`): ordinary claims go without the biller. A code without a price HOLDS the claim (`to_do` kind price, one administrator task); 0 is a price only when an administrator says so.
  Prices are the clinic's (`clinic_prices`, dated; per unit), else the demo set's. The injected drug is a line of its own on the claim (HCPCS code, units, JZ / JW), made from the treatment the physician signed, never from the dictation. It is written without a person only if ALL of
  this holds: the chart names product, dose and eye beyond doubt (`product`), nothing in note, lot number, treatment note or amendment speaks against it (`_doubts`; `drug_words.doubt` asks about every sentence near the drug with an UNKNOWN word: add words, never relax that; `tests/drug_sentences.json` = reviewers' dictations that must be asked / must not), and
  the patient's OTHER visits allow it (`_new_here`): a person said yes for this drug and insurer on a claim that went out, and no visit speaks against it, whatever its date or what became of its claim (not billed, closed, refused, taken back, off the claim or the chart, amended, part of a dose). A line written by itself
  proves nothing. What speaks against it is over only when a person who was SHOWN it says yes at a later visit (the answer keeps its mark in `past`). "Not billed", closing, taking back and correcting without the injection also make a biller task for each later claim that went out by itself; Resend asks the same rule again, except that another claim was refused (often one wrong member ID for all). Every looser word rule tried there let a patient's own drug through within one review: harmless sentences are whitelisted whole (`_BROUGHT`, `_BACK`), and the biller is shown EVERY doubtful sentence, uncut (a yes to a harmless one billed the free sample of the next), harmless reasons word by word (`paperwork`).
  Reasons are collected from every version of the claim since the last yes (`_ended`), and from the notes of all visits (`drug_words.supply`: somebody supplies this drug, also said at a check-up). The worker holds a claim whose drug line was made for another insurer. Three reviews broke every rule that read the note for "a sample" or "from the pharmacy": whether the clinic paid is a fact nobody has to dictate, so a person says it once per patient, drug
  and insurer. Everything else is a question in the biller's "Drug..." box (`POST /claims/{id}/drug`); bevacizumab, ranibizumab and steroids always. An answer rests on `basis` (amendments, drug, odd lot, note) and, for how it is billed, on the insurer; when that changes it is asked again, and "not billed" never becomes a bill
  without a person, whatever became of that claim. `state` (the claim) and `asked` (the question, in `drug_box`) = what the person saw: a stale approve or answer is a 409. `charges.steady()` (price lock) comes BEFORE any claim row lock. A refused claim whose drug changed on the chart is corrected, not resent (`changed_since_sent`). Exam beside a procedure: 25, or 57 beside surgery
  with 90 days of follow-up (`scribe.MAJOR`, incomplete on purpose), one press by the biller when the physician says so (`/exam-separate`), never by itself. Money rules need several fresh reviewers with step sequences: ten rounds here, nine found a drug billed that nobody paid for. `tests/test_drug_history.py`, `test_drug_resend.py`, `tests/test_clean_claims.py` (its fixture `first_time`
  = the real first-time rule), `ehr/web/e2e/prices_real.js`. Never write a code because it pays more.
  Tasks without false alarms (2026-12-23, no migration, `app/scan_orders.py`): an order for the "next visit" is not late while that visit is still to come (`main.VISIT_AHEAD`: the ordering visit's nearest
  return is booked or not past `LATE_AFTER`, and nobody has seen the patient since); a return never booked, closed or missed makes it late like any other. Storing a scan closes the open order for the same test and
  every eye it names (`settle`, in a savepoint: the image is never lost over it); taking the scan off opens it again. It closes only titles whose every word is known, never urgent ones, undated scans, 10-2 fields or an
  order repeated since the scan (`_AGAIN`): when unsure the order stays open. The doctor's late list is one row per patient (`web/lib/late.ts`, also the sidebar's number). `returns._THEN_REFER`: "Return tomorrow. Refer to cornea if
  not better in two days." at the end of a plan books tomorrow only. That exact pair and nothing looser: three reviews in a row found real visits lost to wider rules. `tests/test_scan_orders.py`, `web/e2e/late_unit.mjs`.
  Clinic-day handoffs (2026-12-22): an order or referral signed again (same kind, eye and title) while the first is still open is not
  a second task: the first stays with its age, so it still turns up as overlooked, gets "Ordered again on", its hold ends, and any new urgency counts (not when the title
  names a time, `_NAMES_A_TIME`, or a report is filed). Booking says who already has that time and never refuses (`components/BookingTime.tsx`). A claim whose patient's last insurance check was not active waits for the biller. `tests/test_clinic_day_handoffs.py`.
  837P pointers (2026-12-22): a one-eye service line points at its own eye's diagnoses; `coding.eye` reads the eye from the code's official name.
  Omission check (2026-12-21, `app/coverage.py`): the other direction of review. Every prescription, order, referral, procedure,
  return visit and abnormal finding in the PHYSICIAN's words that the draft lost becomes a blocking item (code `not_in_draft`,
  kind `uncertain`), whatever made the draft; "Add to note" files the words, "Leave it out" confirms; `signing.review_submission`
  clears it only when the submitted note holds it. Pattern matching: silence is not proof. When unsure it asks (one click); `tests/coverage_floor.json` = ~680 invented sentences it must keep catching.  Referrals to two services are checked apart. `web/e2e/ambient_units.mjs` (CI, no browser): speaker cuts, lost last words, eyes. Return visits spoken in words ("six weeks") book the recall. The Claude path now files a return visit
  labelled "current" and a prescription labelled "medication" (`claude._as_instruction`; both were dropped silently). Ambient
  screen: words keep the speaker they were said under when the label changes (`WhisperTranscriber.cut`), a retry never replaces
  edits. `tests/test_coverage.py`, `ehr/web/e2e/ambient_stack_real.js` (real screen + API + DB, consent to signature, in CI; a fake
  Worker stands in for Whisper and the extractor is the simulated one).
  Lost prescriptions (2026-12-22): for one plain instruction about a KNOWN drug (`coverage._plain_rx`, a word whitelist) the button reads
  "Prescribe timolol, left eye" and files a medication line (allergy check, chart, pharmacy task); every other wording is "Add to plan text
  only". Text cannot prove an instruction stood, so the label must always say exactly what the click files. `cds.BRANDS` joins brand and generic.
  Orders and eyes (2026-12-22, `scribe_review.order_issues`): when several sentences fit an order ("Cornea clear OD. Refer to cornea OS."),
  the eye warning is dropped only if a completely plain request (`PLAIN` words only) names that eye and every other sentence is accounted
  for; any unknown word keeps the warning. After "sorry, ..." the last one counts. A "consult" is a referral (`CONSULT`), and a dropped one is asked about. An order or referral dictated for both eyes but
  filed for one is asked about by `coverage._eye_lost` (procedures are not checked this way). Compare any change here with the old version on `tests/test_order_eyes.py` plus fresh sentences.
  Fewer pointless ambient questions (2026-12-22, `ambient/reconcile._complaints`, `NOT_AN_EYE_ORDER`): AI symptoms contradict only per named complaint, and one
  unknown word restores the old comparison; blood tests, MRI and glasses need no eye. Both DROP a question, so they are whitelists of whole wordings: never widen
  one without old-vs-new on fresh sentences. Tried and left out after four reviews: keeping the AI's eye for "20/40 right, 20/25 left" (a later "Oops, right"
  was missed). `tests/ambient/test_quiet_questions.py`.
  Dictated vision (2026-12-22, `scribe_review.check_va`): a value goes to the eye named in its own part of the sentence ("20/40 right, 20/60 left" credited
  both to the right eye before); an eye named earlier that no value took is compared too, so doubt asks. HM/CF/LP/NLP, spoken or as letters, are compared
  (LP and CF only next to an eye or vision word). Ambient: they, "twenty two hundred" and a 20/x in a completely plain statement (`grounding.PLAIN_VA`,
  a whitelist) are supported; `safety.PAST_TIME` still reads "20/40" as a date on purpose (20/11 may be one). `tests/test_acuity_words.py`.
  Lost answer to `/sign` (2026-12-22): no answer or a 5xx = the screen asks the server (`adapter.afterLostAnswer`) and says signed, still open, or "not known
  yet"; never "not signed" on its own guess. Both visit pages; `ehr/web/e2e/lost_answer_real.js`. An imaging order filed without an eye is asked about
  whenever its words name any eye ("right eye, sorry, left eye" too).
  Several return visits (2026-12-22, `app/returns.py`): "Return in 1 week for pressure, then in 6 months" books BOTH (one recall each); before only the first or nearest
  was, and the other was lost in silence. `return_days` = what signing books (the follow-up field decides; the plan only when that field names no interval), `coverage.back_again`
  asks about every dictated visit it would not book. "2 weeks. Actually, 8 weeks" = 8 weeks. 4 weeks = 1 month (`same_visit`). `tests/test_returns.py`.
  Diagnoses (2026-12-22, `app/diagnoses.py`): every drafted ICD-10 code is compared with the physician's words before it can reach the claim and the
  problem list ("No glaucoma OS" was coded as glaucoma before). Asked about when the words are only possible / denied (the last time it is named) / a relative's /
  over, never said, or for another eye; judged per thing the code says (proliferative, macular edema). The question has "Remove <code>" (`model.dropDiagnosis`).
  A code the physician adds is theirs. `CONCEPTS` = how physicians say each disease: a common disease asked about for nothing needs a row there. Known gap: the
  wrong subtype (neovascular glaucoma coded as open-angle) passes. `tests/test_diagnoses.py`; compare any change with it plus fresh notes.
  A note against itself (2026-12-22, `app/agreement.py`): an exam finding that is normal in every word beside an assessment that plainly names a disease of
  that structure in that eye ("cornea OS clear", "corneal ulcer left eye"; the swapped eye) is a blocking `contradiction`, code `exam_vs_assessment`, judged on the
  note as submitted, so correcting either side clears it. Disease that treatment hides (wet AMD, DME, iritis, conjunctivitis) asks only when the other eye shows it or
  the words say new / active. An eye that cannot be attached to the disease is not guessed. Denied lists ("no tear, detachment or
  hemorrhage") and consent talk are not asked about; two mismatches on one field are one question. It only adds questions: check pointless ones on fresh ordinary notes.
  Not covered: glaucoma. `tests/test_agreement.py`.
  Things that vanished without a question (2026-12-22, `app/coverage_more.py`): weaker wordings of the omission check ("refill latanoprost", "swap timolol for brimonidine", "visual field
  next visit", a line under "Plan:" with no verb, "performed without complication"). Kept apart from `coverage.py` on purpose: they can only ADD a question about something it did not ask about,
  never answer or take one back (two reviews found lost questions when they were mixed in). New wordings go there, as a whole clause opening. A replaced drug is "to be replaced", never "stopped".
  `diagnoses.py`: E11.9 "without complications" beside a dictated diabetic eye disease is asked about. `tests/test_silent_losses.py`.
  Needless questions (2026-12-22): `tests/whole_visits.json` = 38 whole invented visits with a CORRECT draft; `tests/test_needless_questions.py` fails when a check
  asks something new on one of them (15 questions before, 7 left; the rest is listed in `ASKED` with the reason). Run it after every change of a review check, next to
  `tests/coverage_floor.json` (what must still be asked). Laser names (LPI, SLT, PRP) count only in a clause plainly done today in the billed eye. 99024 (post-op visit)
  can be signed: $0, always held for the biller; a billed visit whose assessment reads "after surgery" is held too. "Only if it comes back" books no visit (`AS_NEEDED`).
  Treatments given (2026-12-22, migration 038, `app/treatments.py` + `treatment_routes.py`): one row per injection, laser or operation and eye. Before, "Injected faricimab OD today" left only the
  billing code. `done()` derives the rows from the procedures the physician signs (name and eye always from the signed code, so chart and claim cannot disagree; a planned one has no code and is never
  stored). The drug is NEVER filled in from the dictation: two reviews of ever stricter rules still found ordinary wordings read wrongly ("She was given Avastin. ... Second dose today."), so
  the drugs that were named (`heard`) are offered in the "Done today" box, one click each, there and in the signing window. Do not bring prefilling back. Signed without a drug = a technician task, closed by `POST /treatments/{id}/fill` (empty boxes only, never overwrites; "unknown" is no answer). Earlier ones elsewhere are typed in on the chart; a wrong one is
  taken off with a reason and stays on file (a signed one by a provider only). The visit shows them per eye with the gap, vision and pressure (`components/Treatments.tsx`). Not yet: a claim's eye corrected
  after signing does not move the treatment, no J-code for the drug, no backfill from older notes. `tests/test_treatments.py`, `ehr/web/e2e/treatments_real.js` (workspace flag on).
  A treatment the draft missed (2026-12-23, `web/lib/encounter/model.addWays`, `coverage_more._dosed`, no migration): "Add to note" on "Avastin right eye today. Done without complication." filed an ORDER for an injection already given.
  Now two buttons, each naming exactly what it files: "Intravitreal injection done today, right eye" (the code with that eye; drug question, treatment history and claim follow) and "To be done: order, right eye". `looksDone` only decides which stands
  first; neither is ever highlighted (`.acts.even`: encounter.css paints the first button of the top question dark) and none is hidden (two reviews found highlighted wrong answers: "Eylea today, but she has a stye, so next week"). "Done" is a whitelist: every word of its own part of the sentence is known (`PLAIN_DONE`) and nothing beside it speaks against
  it. The server questions a billed procedure whose words are only talk, papers or another day (`scribe_review._not_today`), never one said to be done today. A correction in the next two sentences ("Tolerated well. Sorry, left eye.") leaves the eye open (`AGAIN`, `ONLY_EYE`); "patient left" is no eye (`WENT`). The item's own name picks the code, the drug wins over lid speculum and numbing;
  without a code of ours (plugs, barrier laser, lid or intracameral injections) the words go into the plan. Drugs with dosing and no verb ("Moxifloxacin and ketorolac four times a day in the left eye.") are asked about without a "Plan:" heading, but only after an
  assessment, after another drug instruction or with a course ("for one week"), and not beside "stable" or "no change": a first version asked about every drug the patient takes already. Such a question comes last, so that it never hides "Come off timolol". `planEnough`: a sentence the plan holds whole is not added again ("Keep as plan text only"). Order titles lose "Plan:" and the full
  stop; `order_issues` finds their sentence under the heading all the same, if the title names an eye (a bare "Plan: refer to retina." must not answer for the eye said before) and the earlier sentence was only a result (an earlier request for the other eye is still asked about). `e2e/ambient_units.mjs`, `tests/test_silent_losses.py`, `ehr/web/e2e/missed_treatment_real.js`.
  A drug the draft missed (2026-12-23, `app/own_words.py`, `web/lib/encounter/model.addWays`, no migration): most dictated drugs were only offered as plan text, so the signed visit had no prescription. Now two equal buttons, never highlighted: "Prescribe
  moxifloxacin, right eye: every hour around the clock" and "Add to plan text only". Nothing is prescribed without that press. The line is offered only when EVERY word around the drug is known and harmless, in its own sentence, right before it and in all that is
  said after it (`_stands`, `_plain`, `_loose`): the first version listed bad wordings and a reviewer walked past the list 60 times. To allow a wording add WORDS to `_WORDS`, never relax that rule; unsure = no line, or a line whose eye must be chosen first. Dangerous
  places, each with tests: a schedule said further on ("all for one week", "return in one week, then twice a day"), an eye borrowed from the drug before, "timolol dorzolamide" (one combined drop or two?), an earlier visit retold. "Continue latanoprost at bedtime both
  eyes" is not asked about when the chart lists exactly that line. `own_part` cuts a run-on sentence so that a card files only its item's words; `beside` = what else would be lost with the cut ("shield at night", "stop ketorolac in two weeks"), and the button says that it goes into the plan. An injection, laser
  or operation without a side shows Right / Left / Both on its card, and the bar is not green before. `scribe_final` drops "no eye in the dictation" only for an eye the physician picked and the assessment is surely about. `tests/prescribe_sentences.json` = 1,691 reviewer
  dictations with every line that may be offered: read each new one by eye before changing that file. The old visit screen and the demo have no such buttons. `tests/test_own_words.py`, `ehr/web/e2e/prescribe_real.js`.
  A drug without a sure line (2026-12-24, `own_words.as_said`, `not_prescribed`, `WriteRx.tsx`, no migration): half of the dictated drugs could only be kept as plan text, so nobody prescribed them and nobody said so. Now such a card has "Write the prescription": a form with name, eye and
  directions laid out from the words, the sentences around them beside it; the physician corrects it and presses "Prescribe" (it is a line of the note like any other: allergy check, chart, staff). And a drug the plan tells the patient to use, neither prescribed nor on the list, is one line in
  the signing window ("In the plan, not prescribed: ..."), one press writes it, it never holds the signature and never becomes a staff task. `prescription()` (the one-press line) stays as strict as it was. An open form holds the signature, and is closed with a notice when the note under it is made again. Three reviewers
  (1,278 dictations) broke every list of bad wordings for the EYE ("spare the right eye", "patch the left eye", "that is for the other one"), so the eye is filled in only when known words alone stand between drug and eye (`_BESIDE`, `_only_when`) and nothing afterwards speaks of another one: add WORDS, never
  relax that; blank = the physician chooses. Directions: what is said about time afterwards is added word for word; when it may be another drug's ("the steroid goes to twice a day", "both for one week") they stay empty. Latanoprost on the list is not Rocklatan. Small ones: a corneal scraping is asked about once, "Call her with the culture result in
  three days" is not urgent (`order_details._SAMPLE`, exact wordings). Known gaps: a drug and its tablet in one sentence is one form; some pointless lines ("Zioptan is too costly"); the old visit screen has neither. `tests/test_own_words.py`, `e2e/prescribe_real.js`.
  A drug whose name we do not know (2026-12-24, no migration, `own_words.drugs_said`, `left_out.nameless`): "Start Flubbox twice a day right eye" vanished without a word; so did misheard names and "antibiotic drops". No list is ever complete, so a word that means nothing here (`_ordinary`: KNOWN, eye words,
  diseases, `_NO_NAME`) and stands where a drug stands (a schedule, a form or strength, or behind "start" / "try" / "samples of") counts as one. It only brings a question with the form, or a line in the signing window; `prescription()` (the one-press line) reads `_drugs()`, the listed names, alone: keep it so. An ordinary English word
  (`coding_data/common_words.txt`, SCOWL, free licence) counts only with schedule AND eye ("cycle penalty twice a day left eye"). Needless question about a thing ("yoga twice a week") = add the WORD to `_NO_NAME`. A name taken for a drug never answers for a person or place to be told (`plan_lines._SENT_ON`: "Transfer to Johns
  Hopkins in the morning" lost its question once). All names of the drug check's table are known here too (`_of_the_labels`); never join two bottles said with "and" into one name ("loteprednol and tobramycin": filing one hid the other). The next drug's strength or eye never goes into this one's directions. Two reviewers: drugs lost in
  silence 356 -> 48 of 579, needless drug questions on 162 ordinary lines 0 -> 3. Known gaps: names misheard as short ordinary words ("comb again", "my bow"), a name without schedule, form or verb ("Zelotan right eye"), "Mrs. X in the morning", "same for Kormadex". The last fixes were compared old against new but not read by a third
  reviewer. Scripts, sentences: `/mnt/project-files/ehr/unknown_drugs_c161_2026-12-24/`. `tests/test_unknown_drugs.py`.
  The last two nets (2026-12-23, `app/left_out.py`, no migration): every omission check above looks for known wordings, so "at the slit lamp", "I would normally add ..." or a misheard name ("Eilia given left eye today") left a treatment or a drug out without a word. Called at the end
  of `coverage.unfiled`, these two only ADD a question about words nothing else asks about: `treatments()` = something was DONE to an eye today, whatever it was; `drugs()` = a known drug with a schedule of its own, behind the assessment or under an instruction. The field of an unknown treatment is
  `procedures[treatment]`, for which the screen has no code: nothing with an unknown name can be billed or prescribed by a press. What holds the words: a code of the same kind and eye (`_KINDS`, `_BY_CODE`; two lines may cover both eyes; a code we do not know answers for one treatment), an order, the plan (`_in_plan`: without "done"
  only for treatments that have no code of ours), another question. A misheard name may be the billed injection of that eye, never a laser when it was "given". `_NO_TREATMENT`, `_ELSEWHERE`, `_OTHER_DAY`, `_NOT_YET`, `_HAS` DROP a question: whole known wordings only. Only the drug's own part between two commas is judged ("no hypopyon, prednisolone ..."
  was silent before). Two reviewers (1,382 sentences; must-ask ones left silent: 224 -> 75 of 399 and 276 -> 142 of 381, most of these telegram style without "today" or a heading; 36 whole visits: 1 needless question). Known gaps: a treatment told without "today", eye or tool ("The chalazion was incised."), a verbless one ("Eilia left eye."), dictation
  with no punctuation at all is quoted whole. Compare any change old vs new with the scripts in `/mnt/project-files/ehr/left_out_c91_2026-12-23/`. `tests/test_left_out.py`.
  Signing window (2026-12-22, `web/components/encounter/Actions.tsx`, `signing.css`): open questions first, one line and one press each (`sign-asks`: the drug of each injection that has none, what may
  leave the medication list), never answered in advance; left open = staff are asked, and the window says so. Below them only what signing DOES (diagnoses, treatments, prescriptions, orders, follow-up, every code:
  `model.claimCodes`); assessment and plan are one press away, not repeated. A dictated stop is quoted in full ("once this bottle is empty"); only the replacement question is shortened (`ask` in `med_list.questions`; the staff task
  keeps the directions). Sign may be pressed while a drug answered there is still being saved (`savingAnswer`; `doSign` saves and has the server review first); any other edit still blocks.
  All questions appear at once, with the answer about the list (or after 5 s without it, then never late): when they came one by one, a press meant for a drug stopped a medication. A typed drug counts at Enter or when the field is left. One-line fields of the note are
  `Note.Line` (grow, never cut text off; Enter does nothing).
  Signing window, scans and stops (2026-12-22, no migration, `components/encounter/SignScans.tsx`): today's unread scans stand IN the signing window (picture, words, their source), below the
  questions; same list and same save as the page (`useReads`, handed over through `openReads`). "These are my reads" takes the words that stand there in full beside a loaded picture; words that need a
  press of their own (exam findings always, unsure eye) are buttons, and Sign saves the ones pressed and says how many (`chosenReads`; one refused = nothing is signed). Tried and taken out: exam
  findings counted as reads, and one button for all of them. "Macula flat" was stored for a scan just described as worse, and no list of scan words was ever complete. A scan of both eyes without
  certain words is read on the page. The list is frozen at opening: words or pictures that change meanwhile are not taken. So the window waits for the scans
  and the words of the newest note first (`scansHere`, <= 4 s, together with the medication list): opened right after the note was made it said "Nothing was said about this scan" for good. A medication list that comes late (over 0.3 s) ignores presses for 0.7 s.
  Above the drug buttons stands the sentence that names the drug (`treatments.drug_quotes`); its `eyes` / `given` / `past` only SORT the buttons, never hide or choose. Every stop
  keeps a press of its own: one button for all drops "the plan stops today" was built three times with ever stricter text rules and broken three times ("Stop timolol 0.25%" took the 0.5% off
  too; "all changes begin next Monday" in the assessment). Do not bring it back. A signature that is waiting for reads is over as soon as anything else is pressed or the window is closed. A due follow-up nobody ticked is one line with its date and one button.
  Drug check from labels (2026-12-23, no migration, `app/drug_labels.py` = data, `app/diseases.py`, `app/cds.py`, `app/said_risks.py`): 31 of 41 risky pairs (timolol with heart block, Keflex-type families, acetazolamide with
  dialysis, steroid drops with herpes of the cornea, atropine with narrow angles) were silent. One table of ~180 drugs (ingredients, brands, family, risk classes, what is in the bottle, the label each row was read from) is compared with
  the chart's allergies and problems (code OR words) and with those said today. "stop" = a label rules it out, holds the signature; "info" = one quiet line (cautions); a drug that is not in the table says "Not checked", a general medicine whose disease warnings were not read
  "checked for allergies only". Never let silence look like "checked". A disease warns unless it plainly is denied, a relative's or only talked about; an eye disease only for its eye; a side effect (nausea) or a treated narrow angle turns a stop into a line; the chart
  hides what was said only if it warns at least as much (`_covered`, `_holds`). A narrow angle counts as treated in a dictation only when it is SAID to be done ("LPI both eyes" may be the plan). `tests/drug_safety_cases.json` = ~2,000 reviewer cases plus `gaps` (known and still
  wrong): run them old against new after any change. `BRANDS` in cds.py is only for `med_list.py`. Not covered: doses, breast feeding, phenylephrine 10% with high blood pressure.
  Drugs given in the clinic (2026-12-24, no migration, `app/drug_check.py`): an Eylea injection was signed without a word for a patient allergic to it. `visit()` is the one check of the draft, `/check-meds`, the working copy and `/sign`: prescriptions, the drug pressed under "Done today"
  (for the treated eye only), povidone-iodine before any injection, and the short lists `PAIRS`, `TWICE`, `AGES` in drug_labels.py (each row names its label; no encyclopedia). A drug filled in after the signature is checked too and becomes an urgent task of the physician. An infection or inflammation of the eye is
  a stop, one that is surely over a quiet line (`diseases._eased`), talk about risks nothing (`said_risks._only_talk`). The rule four reviews forced: a sentence that names an eye beside the disease is NEVER passed over in silence, however much it also says "discussed", "return if worse" or "his wife noticed"; those words may
  only soften it to a line. A relative's illness is a line, never a stop and never nothing beside an eye. An allergy to contrast dye or shellfish is not one to iodine. `tests/drugs_given_cases.json` = 2,335 reviewer cases plus `gaps` (known and still wrong): run them after any change of a word list, and expect a new
  wording to be missing. A warning in the signing window must move no button (`.signfoot`). Known gaps: PEG allergy, a finding under a heading of the other eye, planned injections, treatments typed in by hand, tablets and drops of one family; labels were read through a search engine; never run with the real AI.
  Allergies said today (2026-12-22, `app/said_risks.py`): the drug checks read the chart only, so "Allergic to sulfa. Start acetazolamide" raised nothing. An allergy, asthma or COPD
  anyone names at the visit and the chart lacks now counts in every drug check (draft, check-meds, working draft, sign, ambient); the chart is not changed, signing makes a technician task to record
  the allergy. Call `said_risks.alerts(lists, masked transcript, meds)`, not `cds.alerts`, wherever a visit's drugs are checked. Known substances only (`KNOWN`). `tests/test_said_risks.py`.
  What a medication line lost (2026-12-22, `app/directions.py`): the review asked when a line said something undictated, never when it lost something ("four times a day for one week,
  then twice a day, then stop" filed as "four times a day" was silent). Now a missing schedule, length, taper step, strength or "as needed" is a blocking `directions_lost`; all lines of one drug are
  read together, so editing one has all judged again (`scribe_final._unchanged_meds`). `only_other_words` drops an old mismatch question only for exactly equal values ("BID" = "every twelve
  hours"): keep it exact. A fault inside becomes a question, never silence. `tests/test_directions.py`; compare changes old vs new on fresh sentences.
  What an exam finding lost (2026-12-22, `app/exam_details.py`): "1+ cell, 2+ flare" filed as "deep and quiet", an APD filed as "round and reactive" or two swapped grades were signed without a
  question. Each finding is compared with its own quotes (`FINDINGS` = how physicians say it | how else a note may hold it; `GROUPS` = places that exclude each other): blocking `exam_detail`. It only adds
  questions. A word in another structure counts as filed only for `MOVES`. `scribe.add_joined` joins messages of one id and `unjoined` takes them off again on re-review: a stored draft must
  never keep them. New synonyms need fresh correct sentences as well as wrong ones. `tests/test_exam_details.py`.
  "Exam normal both eyes except ..." (2026-12-22, `app/normal_exam.py`): this one sentence left the exam empty and its exception vanished without a question. Now, after any provider, the structures it
  covers get the word "normal" (slit lamp = lids to lens, anterior segment = without the lids, dilated = vitreous to periphery, fundus = without the vitreous; never pupils, movements, fields), the sentence as their
  source; an exception goes to its own structure and eye in its own words. "Unchanged" is never copied: it asks. The danger is "normal" written over something said to be abnormal, so anything else said about a structure,
  before or after, keeps it empty and asks, a sentence with an unknown word fills nothing, and `_fine`, `NO_DISEASE`, `RELATIVE` and `FILLER` (they DROP a question) hold whole known wordings only. Six reviewers each found
  real faults: after any change compare old and new on `/mnt/project-files/ehr/normal_exam_2026-12-22/` (about 3,100 sentences; `silent.py` prints those nobody is asked about). Known limit: a rare finding with
  neither an eye nor a structure ("Bergmeister's papilla."). `tests/test_normal_exam.py`.
  Findings said and missing (2026-12-23, `app/said_findings.py`): a dropped exam finding raised no question (49 of 60 abnormal findings taken out of correct notes, a horseshoe tear among them; now 1). After any provider a
  plain "structure, eye, finding" goes word for word into its EMPTY field, only when every word is known (`KNOWN`), one eye and one structure are sure, it is today's exam and nothing else said about that field speaks against it; every other finding
  the note lacks is ONE blocking question that quotes them and closes when the note holds them. A field that holds something is never touched. Known gaps: visual field results ("superior arcuate defect"), rare findings without an eye. To allow a
  wording add words, never relax "every word known". Speech without commas is filed only while every structure has its own words behind it ("disc pink swollen macula vessels normal" became macula "normal"): `_run_on`; else nothing is cut and all is asked. "Left eye: same" is asked about, never copied. "Trace cell left in the chamber" names no eye (`NO_SIDE`); "the left one is cloudy, vision 20/50" takes the certainty from what was called normal (`_remark`). Seven reviewers (about 6,000 sentences) each found wrong eyes, other days' or relatives' exams, or a "flat" beside a doubt: compare old and new on
  `/mnt/project-files/ehr/said_findings_2026-12-23/` after any change. `tests/test_said_findings.py`.
  Lines in that question (2026-12-23, `said_findings.lines`, `Note.tsx` ExamLines, no migration): spoken visits left the exam empty (22 of 100 fields, typed 96) and nothing filed the rest. Now the question shows what was understood (structure, eye, words); one press
  puts exactly those into EMPTY fields; no sure eye = Right / Left / Both first; what could not be placed is quoted (`rest`). `Finding.line` = sure | ask | "": looser than `sure`, which alone files without a press and may only get stricter. No line beside a doubt: two eyes run into one sentence (`_tangled`), a correction said later
  (`SAID_WRONG`, `REVERSED`), a "no" before a list ("no cell, flare, or KP" once became "KP"), a sentence that begins with another day, a goal or a risk (`NOT_THIS_DAY`), a lone free eye for words without an eye. The lines are not part of the answer's fingerprint. After a change run old against new, and the two-eye
  generators in `/mnt/project-files/ehr/exam_lines_c61_2026-12-23/`. The old visit screen and the demo show the question without lines. `ehr/web/e2e/exam_lines_real.js`.
  An eye that was named (2026-12-23, no migration): the exam question chooses it ("both eyes" said once at the end of a sentence with no other eye, too), and a dictated lesion ("macular edema OD") is one of its lines instead of a question of its own
  (`coverage.unfiled` leaves what `lost` quotes to it, except beside an instruction nobody else asks about: `CARE_BESIDE`). It asks when two eyes compete ("right eye and left eye edema", "right eye scar, macular hole, left eye": `whose`, `mixed` in `_grouped`), and only quotes what is taken back in the next words
  (`AGAINST`, `_taken_back`: "I don't see it", "OCT shows none"; a denial of something else, "B scan shows no detachment", must not count). `scribe.review` keeps ONE item per kind and field: put several findings into one message, or all but the first are lost without a word (`findings[other eye]` was). Before a change here run
  `/mnt/project-files/ehr/exam_eyes_c72_2026-12-23/` (about 10,000 dictations old against new, two reviewers' generators).
  History and exam in one breath (2026-12-23, `said_findings._history`, `_treatment`, no migration): "Painful right eye since yesterday, contact lens wearer, conjunctiva OD injected, ..." offered no line, because the past day took them from
  the whole sentence. For the lines only (nothing new is filed without a press), the sentence is read as if a full stop stood before the exam and before the orders at its end. Both are whitelists of whole wordings (`TOLD`, `ORDERS`: add words, never relax). An earlier
  exam told in the same breath must give itself away, else its findings are offered as today's: a structure named twice, another place, an unknown word, an old episode, a bare finding or "No stain." after it, "moxifloxacin hourly at urgent care", "back in January" (four
  reviewers, about 3,200 dictations, each found real faults with the version before). "Flush" is redness of the conjunctiva only. "The right macula is flat, there is a tear in the periphery" is an exam, no small talk (the tear raised nothing before). After any change run the
  scripts in `/mnt/project-files/ehr/red_eye_c83_2026-12-23/` old against new.
  Two eyes in one sentence (2026-12-23, `said_findings.several`, `_not_heard`, `exam_details` "said of the other eye", no migration): "Lens OD 3 plus nuclear sclerosis, lens OS clear." was filed whole into the right lens, and with only commas one finding in eight was in neither the note nor a question. Now the
  offline note maker leaves every sentence with two eyes, two structures or somebody else's exam to `fill()`, which files plain parts only; the rest is a line to press or a quote, and a box that holds words said of the other eye is a question. A part about sugar, pressure or vision is blanked (`_no_exam`), an exam behind a test is read as if a full stop
  stood before it (`_after_test`), visual field results have words of their own (`FIELD_LOSS`), and `_not_heard` quotes every part with an eye that nobody understood. Four reviewers each found wrong eyes, always at the same places, so try these first: a test or a pressure between "right eye, ..." and "left eye, ..."; eye movements told eye by eye (one
  box: each part keeps its eye, `of_movements`); "Dr. X's exam noted ..., left eye ...", "outside field", "field from last year" (`hearsay`: it holds for BOTH eyes, never offered); "visual field done today, ...". After any change run old against new with the generators in `/mnt/project-files/ehr/exam_commas_c92_2026-12-23/`. A sentence that only reads an OCT out loud is no exam finding (`only_a_scan`): its words stand beside the scan. It counts as one only when every word is in
  `SCAN_WORDS`; the first version asked which structures were named and hid "OCT macula OD no fluid, OS abrasion". Never add a word there that is seen at the eye itself. Known gaps: speech without any commas still mixes two
  eyes in about 1 of 25 long made-up exams (as before), "Old disc swollen OD, 0.3 OS" offers the second eye, results of OCT, gonioscopy and topography have no box, never run with the real AI. `tests/test_two_eyes.py`.
  What an order or a billed code lost (2026-12-22, `app/order_details.py`; `order_due` lives there now): "OCT macula" filed as "OCT optic nerve", retina as cornea, "in six months" as "in two weeks", or
  "urgently" in neither the order nor the plan, went through without a question; so did a code for another procedure (`CODES`) or a wrong side on a laser whose official name was not said. Orders are
  compared only inside `GROUPS` their title belongs to, and only with clauses that ask for something (`_asks`); judged on the draft AND on every submitted list with the submitted plan, so fixing either
  answers it. Never tell the physician "was not dictated" about a self-correction. Not seen: surgeon's name, "with contrast", "by Friday". `tests/test_order_details.py`.
  Under "Plan" (2026-12-22): a test or injection named only under a dictated "Plan:" heading, without a word that it was done, asks before it is billed
  (`scribe_review.in_plan`; it only adds questions). Orders the note maker files may keep the heading in their title; `order_issues` finds the sentence with or without it. `model.MEASURED` = the
  technician's numbers (vision without / with correction, pressure) shown above the exam and in the signed note.
  Chart refresh (2026-12-22): an open visit reads the chart again on return to the window, with a new draft and at the signing dialog (`refreshChart`,
  `lib/useReturn.ts`); never on a timer (each look is audited), never touching the note; ticked follow-ups stay visible (`model.newerChart`).
  Visit page (2026-12-22, `components/encounter/`, DESIGN.md): before a note the middle holds the last visit, treatments and scans, afterwards the note; each fact stands on the page
  once. `EncounterImaging` keeps ONE place in the tree (never remounted by a draft or by signing). Problem names are shown whole (cutting at the comma lost the eye and the stage).
  Which visit screen (2026-12-22): `/visit` has two, the new workspace and the old page (`app/visit/legacy.tsx`). `DEFAULT` in `web/lib/encounter/flag.ts` says which one a normal build
  opens: the NEW one since andrew's yes of 2026-12-22 ("The switch" in ENCOUNTER_WORKSPACE.md; the old one is one press away). Every GitHub group builds the new screen, "old visit screen" the old one; a browser script
  that opens a visit works on both through `e2e/visit.js`. Scans are added on the technician's page ("Add scans" on the visit opens it), not on the visit itself.
  Words dictated after the note was made were signed over in silence on both screens; now they hold the signature until the note is made again or they are left out (`model.saidSince`), and leaving asks.
  Spoken dictation (2026-12-23, `web/lib/speech/`, `components/Heard.tsx`, no migration): the page cut speech every 12 s and Whisper then wrote NOTHING for whole sentences (3 of 10 spoken visits, once the plan).
  Now `cut.ts` cuts at pauses, `engine.ts` asks the model at which moment it heard each word, and `hear.ts` finds speech without words, hears it again (without the word list, then in halves) and reports the rest: `[words missing
  hh:mm:ss]` stands in the text and no note is made before it is typed in or waved off. `prompt.ts` tells the model eye terms and the chart's drugs (its answer REPEATS that list: `engine.ts` cuts it off, `echoes` checks). `names.ts` finds misheard
  drugs by sound: written by itself only a spelling slip (one word, same first letter, at most two letters off, `edits`) of a name on this patient's chart, where a drug is spoken of, with ordinary words beside it and no other known name near (`other.ts` = 1,700 real names
  it must leave alone; a missing one gets asked about: add it there), with "Put back"; all others are buttons. Looser rules wrote wrong drugs in three reviews in a row (Demerol -> timolol): do not bring them back. Never write a drug that is not on the chart. Hearing again must bring every word of the first hearing back (`keepsWords`: "415" cut in half came back as "450. 15"), names that sound like a phrase stay out of
  the word list ("She is" became "Xiidra is"), a low voice is not a pause (`faintLevel`), an engine that fails leaves one mark per piece, and `/process` and `/add-words` refuse a text with a mark (`main.all_written`). Previews end in a pause so that their words can be kept (no second
  pass, ~5 s after Stop instead of 10-22). Model and engine come from `public/speech/` (`speech_files.mjs`, not in git; a new model needs a new folder name, browsers keep the old file); COOP/COEP headers give the engine several cores, so a page of ours may
  not embed anything from another site. Whisper hears drug names badly (about 1 in 3 even when told): change limits only after measuring with voices. `e2e/speech_unit.mjs` (no browser), `speech_real.js` (a recording spoken into the real page), `speech_questions_real.js`.
  Short words before a pause (2026-12-25, `hear.ts` `orphans`, no migration): "Left eye.", three seconds, "The macula is flat." came back without its eye and without a mark (19 of 408 recordings). Speech that stands alone (0.3 s, 0.8 s of silence on both sides) needs a word of its own; else ONLY that sound is heard once more.
  What was heard before is never replaced (a first version took the whole new hearing: "Plan" became "planned"), only `KNOWN` words are put back, and only at the very beginning or end of a piece: in the middle the model's moments are too rough, and a reviewer got "Left eye" beside the wrong finding.
  Everything else that may matter ("No.", "15", half known words) is a mark with its sound; a cough by itself comes out as "Bap, bap" or "You can see the video" and stays silent. Never relax these two. Gaps: a click inside the pause, a word under 0.3 s, a misheard one ("Steen" for sixteen).
  Tidying it (2026-12-22, `web/lib/speech/tidy.ts`, no migration): the engine writes the right words in an odd form ("nerve point, 3", "OS2 plus", "timolol.5%", ", assessment, dry eye"), which cost 23 needless questions on 14 correct spoken visits (typed 2; now 9). Each new passage is tidied
  once before names are looked at: form only, never a word, value, eye or drug, and only in listed places. Three reviewers each found a full stop that cut something off, so: no full stop between findings or behind pressures (both tried, both hid a wrong eye or a corrected number: do not bring them back), and one before a
  heading only if an eye named in front of it is named again behind it. "0." is written only for drugs never sold at ten times that strength. Left untidied costs a question, a wrong tidy could hide one: measure a change on spoken visits AND on wrong drafts (raw against tidied). `e2e/speech_unit.mjs` holds the promise.
  Misheard eye words (2026-12-23, `web/lib/speech/eyewords.ts`, `near.ts`, no migration): about 1 dictated eye word in 5 came back wrong ("dreusen", "without retinal tier"). A word that is no real word and is close to exactly ONE eye word, by sound and by letters, is written
  correctly by the page, listed under the text, one press puts it back; nothing is asked. Real words in the wrong place ("macula flap") only as the whole phrases in `PHRASES`. When unsure it stays as heard. `RIVALS` = words that compete but are never written (add a disease there when a misspelling of it
  became another one), `near.ts` = real words that would be written over: after a change of a list or limit run `speech_near.mjs` over dictionaries. Two reviewers found the opposite meaning ("retachment" became detachment), a lost eye ("corneos" = cornea OS, "peripherio, D-flat"), "quite" before a pause, papules as pupils and "Put
  back" hitting the other eye: each is a guard and a test, do not loosen them. esotropia / exotropia, entropion / ectropion and (non)proliferative are never written. In `scribe_review.dictated_iop` a grade up to 4 ("lens 1 plus") is no pressure, but it still takes its own eye, or the next pressure would.
  Words that are no words (2026-12-23, `web/lib/speech/unknown.ts`, no migration): "earthermice and ointment" stood in signed plans without a hint. One quiet line under the dictated text, "Not sure I heard: earthermice"; a press goes to the word (in the
  note once it stands there; correct it there and the line is gone). It writes, asks and blocks nothing. The list = npm `an-array-of-english-words` (MIT, 3 MB, its own chunk, fetched after the first dictation, when the microphone is off: reading it blocks a tablet for a third of a second and would lose sound) + `TERMS` and the words of
  `lib/speech/`. Staying quiet on correct text comes first: 0 of about 20,000 typed sentences and 582 recordings had a correct word named; a correct word that is named goes into `TERMS`. About half of the misheard words are found; the rest are real words ("odds vitamins") or
  capitals inside a sentence that sound like no eye word (names). "DR" and "MS" are diseases, not titles; `NEAR` is no list of correct words. No drug or eye word is offered there.
  The first note makes itself (2026-12-23, `Workspace.stopped`, `model.saidAll`, no migration): after Stop, once an assessment was said as a heading and behind it what happens next (plan, return, start ...); everywhere else the button is pressed as before: a pause in the exam, a question about
  the words, a dead engine, the cursor or typing in the box, a recorded conversation, the old screen. Another window's note is loaded, never replaced (`structure(..., first)`). While a note is made the box is read-only, not disabled: letters typed into a disabled box became shortcuts (K = the next patient). A cup ("nerve 0.4") or a count of laser
  spots at the end of a pressure sentence is no pressure only when both eyes have one and nothing in that or the next sentence sounds like a correction (`dictated_iop`). "Day" and "night" as a time offer no blindness code (`diagnosis_search._times`). Tried and taken out: one press that files the exam lines and also answers a leftover that only says "normal".
  The server leaves such words over because the next sentence speaks against them ("Lens clear both eyes. The left one is cloudy."): do not bring it back. 38 spoken visits, old and new side by side: median 10 presses to a signed note, now 9; 97 questions, now 94.
  "Make the note again" keeps corrections (2026-12-27, `additions.keep`, `changed_words`, `_file`, no migration): making the note again brought a corrected eye, a stopped drop or an old return visit back, in 5 of 11 recorded sessions without a word. Now, once
  the physician has changed, pressed, answered or confirmed anything, `/process` gets `working_revision` and the note stays as they have it: ONLY what was said after the END of the old dictation is read, the way of "Add to the note". Every other difference (reworded, moved, taken out, put in, said twice, a sign or "?" in front) is ONE blocking
  question that quotes all of them ("the dictated text was changed, the note was not"), and nothing of it is filed. Three versions that filed "plainly new" sentences from inside the text were each broken by a reviewer (a merge of old and new draft; "Drops needed. Begin Timoptic OU"; "cataract vs. glaucoma"; a finding whose next sentence takes it back): do
  not bring that back. An untouched note is made anew as before; so is one made from a recording that was taken back (`redacted`: the physician's copy still holds the conversation, it must never be kept). Since 2026-12-28 the old visit screen does the same (it sends `working_revision` and shows the kept copy). Also: "Start timolol OD. Sorry, left eye." is asked about (`_THEN_EYE`; "not the left
  eye" names the other one: `_NOT_THAT`; it only ever ADDS a question: letting it answer one hid a wrong eye behind "No, that's right."). "The rest of the exam is normal" at the end fills a structure only if the old text AND the changed one leave it free. Gaps: the exact words of an old open choice that were edited away are not offered any more, its question stays;
  a long insertion is quoted in full; an instruction pressed while the first note is being made is asked about again; a corrected note cannot be made from scratch any more; a corrected word in the text must be corrected in the note by hand and costs one press; changing the text back leaves both questions open; "Add to the note" reads a last sentence that goes on without a full stop as a fragment ("cataract OD" + " and macular
  hole OD", older). `tests/test_kept.py` (random orders of steps: `SEED=`, `KEPT_N=`), `ehr/web/e2e/correct_note_real.js`.
  Adding them (2026-12-22, `app/additions.py`, `POST /encounters/{id}/add-words`, new screen only, no migration): only the NEW words are structured, and they go into free places of a new draft version AND of the
  physician's working copy, so corrections and answers stay. Whatever stands in the note is never overwritten: one blocking question with both values (`added.choices`, "Use the new one" / "Keep"). A sentence that
  points back ("sorry, the left eye"), names something the note holds or found no place is asked about in its own words (`doubts`; it only adds questions). "The rest of the exam is normal", said afterwards, fills only structures nothing was said about, read with the whole dictation (`compare`, `probe`). An open question ends only when it is answered, its value stands in the note, or later words say another value for the same thing; never because the note changed otherwise (`merge.over`). An answer is carried only if the server still accepts it
  for the same value and message, so never change the wording of an answered item on a re-review. `doubts` is silent only when it can account for every word of a sentence
  (what was filed, or `SMALL`): new wordings go into those lists only with old-vs-new on fresh sentences. A choice also names the plan sentence that says the old value. `tests/test_additions.py`, `ehr/web/e2e/add_words_real.js`.
  Leaving a page with something unsaved: register the question with `keys.askBeforeLeaving(() => question or "")`; it is then asked once by every way out (links, J / K, search, sign out, closing). Never add a `beforeunload` handler
  of your own. Dictation: `useDictation().pending` = words may still arrive (they come AFTER Stop); anything that signs, makes the note or leaves waits for it. `model.carry` = what the box keeps when the note is replaced. A note made from a recorded conversation (`model.recordingOf`)
  is never made again from the dictation box: `/process` would copy the conversation into a draft that the server cannot erase when the recording is discarded or consent is withdrawn.
  The physician's chart (2026-12-23, `web/components/DoctorChart.tsx`, no migration): for the role provider only, `/patient` shows the medical story first (allergies, medications, problems; eye cards of the last measured
  signed visit with their lines; last visit with its plan; treatments; follow-ups; open work), then ONE row per visit with its treatments, scans and reads inside. Pieces are the visit page's own (`Measurements chart`, `LastVisit`, `FollowUps`,
  `TreatmentHistory`), so change them there. Rare buttons stand behind one "Edit" per box (`ChartLists edit`), images behind "Images", and claims, insurance, contact, closed orders and the old timeline behind the last fold: nothing may
  leave the chart without a place there. Days are counted from `p.today` (the clinic's day); every visit prints its own assessment, and a scan its own day when that is not the visit's. Every other role keeps the old layout in `app/patient/page.tsx`. On the visit, last time's scans that stand beside today's are folded under "Earlier scans (n) · n not read". `e2e/chart_real.js`.
  Spoken headings (2026-12-23, `app/spoken_headings.py`, no migration): "both eyes, assessment, dry eye" has no full stop, so half of the spoken visits had no assessment and no diagnosis was offered. After any provider an EMPTY
  assessment or plan is filled word for word from behind its own spoken heading, up to the next one; the transcript is never changed. In the middle of a sentence the word is a heading only between two stops or right behind an eye; talk about a
  plan, another day's or person's (`NOT_TODAY`: it must introduce the heading, a mere mention of an MRI or a doctor does not count), an exam finding said after the assessment (`EXAMINED`: then it was another visit retold; four reviews got past every word list, so keep this rule of order), a heading said twice with a correction and per-eye headings fill nothing. A guard here must never drop only the plan: the assessment
  then stands and nobody is asked. No heading spoken = no plan: orders after an assessment are not moved there. The follow-up box keeps only the return visit when the note holds the rest and `return_days` stays the same. A plan that
  holds only a drug course ("ointment for two weeks") books a visit then, as a typed one always did: leaving such intervals out lost real visits ("then reassess", "observe for 3 months"). `coverage._added`: only words the draft's plan had not count as typed by the physician (before, correcting one misheard word closed every question about a lost drug or order).
  Compare any change old vs new on `/mnt/project-files/ehr/headings_c62_2026-12-23/` (142 recordings, about 1,150 reviewer dictations). `tests/test_spoken_headings.py`.
  Redness or needle (2026-12-23, `app/redness.py`, no migration): "Conjunctiva OD 3 plus injection" was filed and billed as an intravitreal injection (67028), sometimes without a question. One module now answers two questions that must stay apart:
  `without(text)` / `within(clause, sentence)` blank what is SURELY redness (only these may silence a question), `plain(text)` / `into_the_eye(text)` = said so plainly that a bill may rest on it. A bare "Injection OD" is neither: it bills nothing and is asked about ("redness or a treatment").
  `coverage_more.injections` asks about every "injection" the note holds neither as a red eye nor as a treatment, by its own sentence, whatever is said about the next one; `now_given` lets words that say it was given today win over every reason to stay silent. In a recorded conversation one treated and one red
  eye in a sentence leave the eye open (`redness.beside`): both were billed once. Three reviewers (about 3,700 dictations) each broke word lists that looked complete ("injection OD, dilation done" was a treatment, "2 plus injection with topical brimonidine" too): after any change run old against new with the scripts and sentences in
  `/mnt/project-files/ehr/redness_c81_2026-12-23/`. `tests/test_redness.py`. Known gaps: rare wordings of a treatment ("Avastin OD.", "injxn"), other needle treatments are asked about as intravitreal ones, never run with the real AI.
  Diagnosis box (2026-12-23, `app/diagnosis_search.py`, `components/encounter/Codes.tsx`, no migration): a note without a diagnosis used to need a code, its name and an eye typed from memory. `POST
  /diagnosis-codes` offers the matches for today's assessment (eye and stage included) or for typed words / the start of a code; the press files it, nothing else does. The list is `coding_data/icd10cm-2026-eye.tsv`
  (CDC, April 2026 release, 3,816 eye clinic codes; `build_icd10.py` makes it: rerun it for each October's release). It is NOT merged into `demo-2026.json`: that would change claim warnings and `diagnoses.name`. `WORDINGS`
  = how physicians say it -> the list's words, first line that fits wins; a code that is not found needs a line there, checked against `tests/test_diagnosis_search.py` (38 whole visits, 82 fresh assessments, and ~1,140 sentences two reviewers wrote to break it: `diagnosis_sentences.json`, floors that may only rise). `_spoken` / `_cuts` / `_parts` decide which words belong to which eye;
  compare any change there old vs new. Denied, only
  possible, a relative's or the other eye's disease is not offered (`_OUT`, `diagnoses.issues`); no eye said = every eye offered. `GET /billing-codes` = the visit codes, procedures and tests that can be chosen by hand, in our own words:
  never paste the AMA's descriptions. The words go in the body, never in the address. `ehr/web/e2e/codes_real.js`; `lib/demo_codes.ts` = the demo's short list.
  Trend lines (2026-12-22, `web/lib/encounter/trend.ts`, `components/encounter/Trend.tsx`, no migration): under each number at the door a tiny line of that eye's last signed visits (`context()["trend"]`,
  numbers of the last 8, audited; the notes stay the last 3) up to this visit, a hairline where that eye was treated. At least 3 values, else no line; not measured = a gap, never joined; vision with and without
  correction never mixed (one line: with correction, unless only the other was measured today); a full height is at least 10 mmHg / 5 lines of letters, so +1 looks small; the highest and lowest get their number unless the card already
  prints it (this visit's, the one it is compared with, or "last 45 · Nov 22" when today is blank, the newest of either kind of vision: `under`); a visit measured only with the other kind is a gap that names it when clearly
  worse than its neighbours ("sc HM"); when the last visit measured vision the other way, that number stands below too ("last sc HM · Dec 10", `also`), line or no line; note amended later = hollow dot, and a star on that number everywhere at the door. 20/00 to 20/09 are refused at entry (`main._va`). It judges
  nothing (no target, no colour for "bad"). The chart page keeps its own drawing. `ehr/web/e2e/trend_unit.mjs`, `trends_real.js`.
  Clinic day (2026-12-22, migration 024): `clinics.time_zone` (Area/City, required for a new clinic; existing ones stay UTC until set). `db.scoped` sets the
  transaction's TimeZone from it, so SQL `current_date` / `::date` are the clinic's day; in Python use `db.today(conn)`, never `dt.date.today()`. Before, a
  visit after 6 pm in Chicago got tomorrow's date of service, on the claim too. Tests' demo clinics are UTC (`tests/conftest.py`). `tests/test_clinic_day.py`.
  Late reads (2026-12-22, migration 025): a visit can be signed with unread images; `GET /imaging/unread` then lists them (`signed_visit`) and the DB allows
  exactly one first read after signing (`study_locked`), shown as "after signing" (`read_after_signing`); all else of the signed visit stays frozen.
  Technician intake (2026-12-22, `app/intake`): what is typed is never lost or silently changed. A reload keeps boxes typed into and not saved
  (`saved` ref), leaving asks first, an allergy half typed below holds "send to doctor". Values go to the server AS TYPED and it reads or
  refuses them by name (never `Number()` in the page: NaN became null and erased the pressure). Vision keeps letters missed and distance in one
  form ("20/25 -2", "CF 3 FT": `main._va`; the line is the first word, which the reviews compare). `ehr/web/e2e/intake_real.js`.
  The page also writes the visit's reason (`chief_complaint` in the same PUT: kept on the encounter, 409 if someone changed it meanwhile), confrontation
  fields and the time of the dilating drops.
  Letters to other doctors (2026-12-23, migration 039, `app/letters.py`, `/letter?id=`): "letter to primary care" used to do nothing. Now signing writes it: when the note asks for one (`why` 'note'), when only the dictation does ('dictation'; just
  offered, `off`, if the note speaks of other letters or the physician took the words out), and once for a referring doctor who is new on file ('new'). "If the A1c is over 9" is an offer too. The signing window has one line per letter
  (`letters: {shown, on}`; other letters than shown = 409). One front desk task (kind 'letter'): they check the name, print it and say how it went (`POST /letters/{id}/sent`), which closes the task; the app sends nothing. The text is only what
  was signed (note, the technician's numbers in it, treatments still on the chart): no codes, no answers about billing, no reason for the visit (staff type it). It is made anew at every opening until it has gone, then `content` is what was printed;
  `version` is a hash of its words, so one printed before a correction is refused. An amendment, or a treatment taken off as wrong, after it went makes a corrected letter to the same address (`note_corrected`, letters locked first). A doctor is one
  person by `same_doctor` (surname, no two different first names): never put one doctor's address under another's name. `read()` = the wordings, judged sentence by sentence and clause by clause (`_sure`): a missed one is silent, a wrong one is a line the physician can take off, so when unsure make it an offer. A
  letter that is mentioned while nobody was understood is a line too (key 'letter'); one to a school, DMV or insurer is a line without a button ('other letter': the visit note is not written to them). `only_a_letter` drops an order, so it
  may only say yes when nothing else can be in the title. An amendment can ask for a letter or take one back. In a
  correction nobody sees a line, so it leaves the letters alone only if EVERY word of it is an eye word (`_EYE_WORDS`, `_SMALL_WORDS`: "Glaucoma OD is severe, not moderate."). Two exact wordings are understood, as the whole correction and for a doctor who is
  known: `_ONE_MORE` "Letter to PCP too.", `_NOT_THIS` "No letter to PCP.". Everything else HOLDS every letter of the visit: "Ask the physician first: ...". Eight reviews broke every list of ways to say "do not send it": never add a word that can be said of a letter or a person. A word that is also a recipient of this visit holds too ("Not retina."), and a
  name counts as known only from the chart or the signed note, never from an earlier correction ("Letter to Dr. Kim cancelled." said twice). The public demo has none. `tests/test_letters.py`, `ehr/web/e2e/letters_real.js`.
  Work notes and insurer sheets (2026-12-27, migration 061, `app/paper_words.py` = the words that ask, `app/papers.py`, `/paper?id=`, `components/encounter/Papers.tsx`): "work note for two days" and "do the prior auth for Eylea, right eye" were bare tasks and somebody wrote the paper by hand. Now signing writes it, with one line in the signing window and one
  front desk task to print it; the app sends nothing, "given" closes it. (1) Note for work or school: seen here on this day, excused from / to, limits word for word. NOTHING MEDICAL IS EVER READ FOR IT: only the name, the day and what the closed forms of paper_words hold; a word it does not know leaves the days open. Days nobody said are asked (window, or the front desk asks the
  physician), never guessed. (2) Facts for the insurer about ONE drug or treatment and one eye: rows of the signed chart with their days (diagnoses, vision, pressure, treatments, drugs of the same kind with the reason written, scan reads that count), no argument; what the record lacks is named beside the paper, not on it. A part of a sentence counts as asked for only if the
  WHOLE sentence is read as a request (`covers`): "note for work" out of "No surgery today, note for work" once silenced the plan question while no paper was written. `without` takes these requests out before return visits are read ("for two days" is no visit). What its first reviewer (13 faults) forced: only the words that were understood are taken out (`spans`), so a return visit or order in the same sentence still counts; one paper per place, or per drug AND eye (`same`);
  whatever is said behind a request and is not surely about something else (`papers._calm`, whole known kinds of sentences: add kinds, never relax) leaves the days or the eye open with those words beside it (`doubt`: "Sorry, three days."); a request in words we do not understand is asked about (`plan_lines.PAPER`), only one that is
  surely over ("Work note printed.") is silent. On the sheet: sentences for better AND worse, "(names no eye)" where they name none; another form of a substance is another medicine (`_ONLY`, `_NOT`: a cortisone cream, Chantix, Lumify); a drug whose use we do not know lists no other medicines; a diagnosis taken off as a mistake is
  left out and named beside it. An amendment that may touch a paper (`_touches`) holds it, or, once it has gone, asks the physician whether a new one is needed; an insurer's sheet whose rows are not true any more (`look`) gets a corrected one. A chart two people share gets no sheet. DMV, disability, jury and court papers are NOT written: named as such, they stay a task. BEFORE REAL USE a biller must say whether the sheet holds what insurers ask for, a lawyer or privacy officer must read the work note (the clinic's own name, "Eye Clinic", stands on it).
  Second reviewer (19 faults): a sentence that begins like a visit or a drug may end with the paper ("Return Friday, he can go back then."), so every part between its commas must be a known kind in every word (`_calm_part`); "one week light duty" is work with light duty for a week, no leave, and a "return to work note for today" says so; each product is counted by its own
  name (Eylea, Eylea HD and a biosimilar are not one drug); quotes only of this patient's own eye, no relatives, no "if"; a corrected name or birthday, and a note given out while two people shared a chart, make a corrected paper; a corrected sheet the desk declined is offered again only for a new reason (`because`); the desk cannot change what the physician said (409).
  Third reviewer (12 faults): "Work note, 1 month return." is a visit: a length without "for" belongs to the note only if nothing is named behind it (`_ALONE_THEN`); a duty or limit in the next sentence counts as one said behind the comma; a length said BEFORE the request ("He is off until Monday. Work note for two days.") leaves the days open (`_OFF_BEFORE`);
  each change of a name or birthday is a mark of its own ("old -> new"), so a declined correction never covers the next one; "PA for SLT" is no dictated procedure (`paper_words.left` in coverage.unfiled), one done today beside it still is.
  Wordings both sides read: `tests/paper_wordings.json`. Gaps: speech with no stop at all is often only asked about; "until noon", "two days a week", "avoid lifting for two weeks" ask for the days; English only; the insurer's own form is filled in by hand; free wordings ("he can't be at work till Friday") stay as plan text or a question; not in the public demo. `tests/test_papers.py`, `ehr/web/e2e/papers_real.js`.
  Papers beside an exam, and corrected papers (2026-12-28, no migration): one harmless sentence of the exam or the plan beside a paper left a work note's days open in 87 of 257 cases and an insurer sheet's eye in 118; now 9 and 39 (`papers._calm`, `_other_eye_is_fine`; add KINDS of sentences, never relax); whatever speaks of work, days, limits, another eye or that drug still opens it. The understood words of a paper are
  taken out before a drug is judged (`own_words._without_papers`), so "Start timolol. Work note for two days." offers its line again. "Cancel the work note.", "Make the work note until Monday." = one correction row (`corrections._papers`): only when the plan without or with the change reads back as exactly that paper; a second note in the plan is named, a day that does not exist gives no row. `tests/test_papers.py`,
  `test_own_words.py`, `test_corrections.py`.
  Take-home page (2026-12-23, migration 044, `app/summary.py`, `/summary?id=`): after signing the patient got nothing in writing. Now one page writes itself from the signed note (nobody presses anything for it; the desk prints it from the
  schedule row or the patient's page; nothing is e-mailed). Order on paper: corrections, the doctor's plan word for word, then the medicines from the chart's list, treatments, diagnoses, next visit, whom to call. Two rules that four reviews
  forced, do not loosen them: (1) no text rule can prove that a plan left a medicine alone, so the doctor's words stand first and count more, and the list never says "no change", only "On your list". (2) "Stop" only on a physician's word: stopped by a
  physician or at signing, never because the plan reads "Stop timolol." (every list of such words was broken by the next review); what the staff take off the list is "Ask us". A sentence about a line is quoted beside it unless every word is known (`_goes_on`); a plan against
  today's prescription is judged only for ONE plain sentence and ONE line of that drug (`_against`). `tell` = what the desk must do before the patient leaves, never on the paper. A change after printing (correction, list, diagnosis, treatment)
  makes the paper out of date and ONE desk task per patient (`look`: after the commit, in its own transaction; new routes that change a chart must call it). Clinic name, address and phone: `PATCH /clinic/details` (admin, Balances page).
  Gaps: English only; no page before the visit is signed; the fixed wording needs an eye doctor's yes. `tests/test_summary.py`, `ehr/web/e2e/summary_real.js`.
  Staff accounts (2026-12-23, migration 042, `app/staff.py`, `/staff`, `components/SetUp.tsx`): an administrator adds people, resets sign-ins, changes roles, closes accounts; a one-time code (one row per person in
  `signin_codes`, HMAC only, 8 hours) is handed over in person and the person sets password AND phone themselves, saved in one transaction (`setup_finish`). An account waiting for its code has `password_hash` NULL. Every rule about who may change whom is in the
  SQL functions behind `staff_admin()` (clinic-wide lock; the caller must be an active admin WITH a second factor at that moment: without that two admins could reset each other); `ehr_app` cannot insert users any more. A route that gives somebody access takes `CONFIRMED` (`auth.confirmed`: own 6-digit
  code in the last 15 minutes, else 428; the page asks and repeats the request). Never let an admin lift their own lock (`auth_unlock`): it would undo that limit. The password-step token carries a mark of the password (`auth.same_password`), so an old one opens and counts nothing after a reset. `PATCH /users/{id}` takes only the
  changed fields (an old page must not put back an NPI) and saves name, email, NPI and role together or not at all; nobody changes their own address or role (a typing mistake would lock an only administrator out). A new audit row or log line about accounts must never hold a code, password or key (`test_staff.py` checks the whole log). Validation errors on `/auth/*` do not repeat the input. `tests/test_staff.py`, `ehr/web/e2e/staff_real.js`.
  Withdrawn images (2026-12-22, migration 029): `/imaging/instances/{id}/remove` on a signed visit (provider only) sets `withdrawn`: final, no link serves it,
  file kept, note untouched, provider task; a read made on it goes out of date and is redone (or the study closed without a read) after signing.
  `released` (migration 030): a study whose last image is gone no longer holds its DICOM/accession numbers, so the file can be filed for the right patient.
  One arrival, one visit (2026-12-22): check-in joins a visit the clinical side already opened today (same patient and doctor, still open,
  no appointment of its own; answer `joined`), "Walk-in" opens the visit the patient is checked in to, a second booking on one day asks
  (409 `already_booked`, `confirm_second=true`); signed before check-in: 409 `seen_by`, `?seen=`; booked doctor's account closed: 409 `doctor_left`; and `POST /appointments/{id}/move` changes the time keeping reason and follow-up (never of
  a day that is over). The page checks in only on the day itself. `tests/test_arrivals.py`, `ehr/web/e2e/arrivals_real.js`.
  One chart per patient (2026-12-23, migration 040, `app/patients.py`): `search` takes any part of a name in any order (a former name too), a phone number and an American birthday, one box everywhere (`PatientPicker`, Ctrl K);
  every row shows birthday and phone. `loose` = something typed is on no name of that chart (`_fits`: every typed word begins a name word of its own): Enter never opens such a row. Registration asks "Is it one of these?" (`near` / `alike`: two of
  name, birthday, phone must speak for it; about 4 of 100 new patients in a clinic of 10,000), and a yes counts only for the charts that were `seen`. `POST /patients/{id}/correct` = name, birthday or sex with a reason; the old value stays in
  `patient_corrections`, and signed notes, letters that went and sent claims do not change. A draft is judged with the name it was made with: mask a stored dictation with `deid.names_then`, never with today's name (false "nobody said it", or a 409 at
  signing that never ends). `deid.mask` hides ONE word of a longer name only behind Mr. / Mrs. or beside the rest of the name: masking "Field" of "Field-Moss" everywhere lost an ordered visual field without a question, and "Dr. Garcia" is not Ms. Garcia
  Lopez. `BookingTime` fills in the first free time of the patient's own doctor and says who has a taken one; nothing can be booked before that is known (`canBook`). `plain()` in Python and `plain_name()` in SQL must stay the same. Compare any change of
  `alike` / `_name` old against new on pairs of names, both ways. Known gaps: search does not find misspelled names (registration asks); a married name with a wrong birthday and no phone is not asked about.
  `tests/test_patients.py`, `ehr/web/e2e/front_desk_real.js`, `people_unit.mjs`.
  Joining two charts (2026-12-24, migration 048, `app/join_charts.py`, `app/separate_charts.py`, `/join?a=&b=`, `components/JoinCharts.tsx`): somebody allergic to Keflex on one chart got cephalexin on the other without a word. The front desk or an administrator sees both side by side, picks the one that stays, gives a reason, presses once. ROWS MOVE: `chart_join()` sets
  `patient_id` in every table with a key to `patients` (read from the catalogue, `chart_tables()`), so no other query, list or check knows about joins; do not add aliases. The other chart stays on file, empty and hidden (`patients.joined_into`, row-level security); its number answers 409 `joined` with the chart to use (`leads_on`; the page's `api()` sends a GET or POST again to that chart, never a correction, a join or "two people"), and what still arrives for it (a request under way, the
  worker) lands on the kept one (trigger `00_chart_joined`). A NEW TABLE OF A PATIENT needs that trigger, a one-column primary key and a column named `patient_id`; a NEW OR REWRITTEN BEFORE UPDATE trigger on such a table needs the line `chart_moving(...)` (`test_every_locked_table_lets_only_the_join_pass`, `test_a_table_with_a_patient_number_is_moved` say so). Only the two functions can move a row: `ehr_app` has no
  way to forge it. Only an entry of a list that stands word for word on both is left behind; "none" / "checked with the patient" from before a join or a separation does not count. Different birthday, name or sex, "two people", an open visit on both = one yes each; two insurers = somebody chooses, and an unsent claim whose insurer changes waits for the biller; a running recording refuses. `POST
  /chart-joins/{id}/separate` takes the last join back (`chart_joins.moved` = what came, `had` = what the kept chart had): what came goes back with all that was written on its visits since (also the booking of its follow-up, the report of its referral, a refund on its claim), a follow-up the other person's visit had closed is due again.
  A note signed while two people shared a chart was checked against the wrong person's lists, so separating TELLS EVERY SUCH NOTE ONCE MORE to its own patient's lists (`_signed_again`: diagnoses, medicines, orders, reminders). Something new that signing writes only when it is not there yet needs a line there.
  WHAT NOBODY CAN DECIDE MUST NOT LEAVE THE DRUG CHECKS (`_sort_out`): an allergy or problem typed while they were joined then stands on BOTH, one taken off meanwhile is back, a medicine stopped at the other person's visit too; everything else is named, line by line, in a technician and a front desk task on both charts, and the technician's stands as `mixed_up` on visit, intake and chart until it is closed. A visit opened while they were joined (`doubtful`) goes to whose booking it was, but nobody knows who came: its problems stand on both and its claim waits. What the patient's OWN later note says about a stopped medicine comes first (`_goes_on`). A claim with the other person's prior authorization is never sent (`claims.anothers_authorization`). To check a change: random join / sign / separate sequences against the same visits on charts that were never joined (`/mnt/project-files/ehr/join_charts_c131_2026-12-24/`). A new kind of entry that is not tied to a visit needs a line there. Until joined: one line on the
  visit, the intake and the chart with the other chart's allergies, problems and medicines (`OtherChart`, `patients.one_person`, stricter than `alike`: the same birthday or one slip of it; M and F with only similar names are two, twins; also by a former name, a married name with the same phone, a chart joined before; read as `audit.a_line`, which counts as listed, not opened), a list on the Patients page (`/chart-doubles`); "These are two people" ends it (`charts_apart`). First names that only look alike (Jayden / Hayden: twins) need their own yes. The front desk is never shown the other chart's diseases.
  Every other name and birthday of a patient = view `former_identities` (never `patient_corrections` alone); a stored dictation is masked with the names of the chart its visit was on then (`deid.names_then(..., encounter_id)`). `tests/test_join_charts.py`, `test_separate_charts.py`, `ehr/web/e2e/join_charts_real.js`.
  Asked the patient (2026-12-22, migration 031): `POST /patients/{id}/asked` records who went through the allergy or medication list with the patient
  (`shown` = the entries on that screen, 409 if the list has changed). An empty list reads "none" only when `context()["asked"][list].known_none`
  (`ChartLists.saidNone`); otherwise nobody asked. "NKDA" typed as an allergy is refused. `POST /allergies/{id}/remove` (migration 032, reason) takes a mistaken one off; the row stays. `tests/test_asked.py`.
  The intake page also shows orders still open from earlier visits and files today's images on the visit (`ImagingPanel`; a photo with no date gets now;
  an upload form left open holds "send to doctor").
  Language (2026-12-22, migration 033): `patients.language` + `needs_interpreter` (NULL = not asked, never shown as English or "no"), typed at
  registration or on the chart; one chip (`components/Language.tsx`) on every screen where staff book, meet or phone the patient. Never sent to the AI.
  Schedule: "Left" on a checked-in row (an empty visit is off every list at once, a measured or photographed one stays with the physician: `main.PATIENT_LEFT`; "Still here" takes it back the same day), "seen, ready for checkout" once the visit is signed.
  Unsigned visits (2026-12-22): `GET /encounters` is one day, so a visit left unsigned overnight was on nobody's list; `GET
  /encounters/unsigned` (provider, own visits, oldest first) puts it on the physician's worklist until signed. Recalls count
  from the visit date, not a late signature. Visits of a physician who can no longer sign (disabled, or another role) are on every physician's list
  (`physician_gone`); they may only cancel them, never sign in their place. `tests/test_unsigned_visits.py`, `ehr/web/e2e/unsigned_real.js`.
  Cancelled visits (2026-12-22, migration 019): `POST /encounters/{id}/cancel` (the visit's physician, reason required) sets
  status 'cancelled': final, off every list, kept in the chart, never signed or billed; nothing can be added (triggers
  `a_not_cancelled`). 409 `has_content` names what the visit holds until the physician has seen it (`seen`). Refused during a
  running recording. Studies with images move to the patient (no visit); consent withdrawn later still erases the draft. A checked-in booking goes back to 'scheduled'. New code that asks "is this visit
  open?" should test for 'queued'/'in-progress', not for "not signed". `components/CancelVisit.tsx`, `tests/test_cancelled_visits.py`.
  Urgent measurements (2026-12-23, migration 043, `app/urgent.py`, `web/lib/urgent.ts`, `components/UrgentLine.tsx`): a pressure above 35, or vision 6 lines worse than at the newest comparable signed visit (or fingers / hand motions and nothing to compare with),
  puts the patient on top of the doctor's lists with the reason, also while the technician still has them; the technician hears it when the box is left (`/urgent-check`, saves nothing). THE LIMITS ARE OURS, taken from published ones (sources in the module): an eye doctor must confirm them before real use.
  Nothing about urgency is stored, only what the visit's OWN doctor pressed "Noted" on (`urgent_noted`); a worse value, or one that was normal in between, is news again. The comparison walks back from the newest signed visit until one settles it (`_vision`): good vision last
  week counts however it was measured, but bad vision WITHOUT glasses says nothing about today with them. An open visit hears of news about its own patient from the sidebar's list (`VISITS` event) and then reads its chart again, as a background request. A line that is put into a page by itself waits until the finger is up (`whenFree`): it moved a button away under a press, and the press was lost. A new route that returns an encounter row to the front desk must leave `urgent_noted*` out: it holds the measurement. `before_drops` = what the technician is told before
  dilating drops (narrow angles, allergy to the drops); it never refuses. `tests/test_urgent.py`, `ehr/web/e2e/urgent_real.js`.
  The words they came with (2026-12-24, no migration, same mechanism): checking in took a patient with "sudden loss of vision" off the doctors' call list and left them behind routine visits, for the technician too. Now `call_words.strongest()` (vision that went suddenly, a curtain, severe pain, pain soon after an
  operation, a chemical or a blow, a few diseases by name) read in the visit's reason and in the calls that belong to the visit (`urgent._WORDS`), or a doctor's "come today" of the last 3 days (`COME_TODAY`, calendar days), put the patient first like an urgent measurement; "Noted" or the first note ends it. Every other worrying
  word (`worrying`) only stands in colour and keeps its place ("red eye", "corneal ulcer"): the whole list is here today, so a red line on every fifth visit would soon mean nothing. THE LIST AND BOTH LIMITS ARE OURS: an eye doctor must confirm them. Nothing is stored except the "Noted" (words and eyes; the same words
  elsewhere are no news, another eye is). What a doctor answered counts: a booking answered "this week" is not judged again by its own words, but a new call behind it is. `tests/here_sentences.json` = 1,864 reasons of three reviewers with numbers that may only get better; on sentences nobody had seen 86 of 93 urgent ones went first, the
  rest stood in colour, 1 of 71 ordinary ones went first. The dangerous places are the rules that REMOVE words (denied, long ago, somebody else's: `_SAID_NO`, `_DENIED`, `_WAS`, `_THEIRS`, `_SETTLED`, `_AGAIN`): each once hid an emergency typed without commas ("sudden vision loss OD hx diabetes", "mom lost vision in left eye, wants her
  checked"). After a change run those sentences, and for the logic the random sequences in `/mnt/project-files/ehr/urgent_checkin_c162_2026-12-24/`. Gaps: unusual wordings only stand in colour; English mostly; a call taken while the patient is here stands on the call list, not on the visit; not in the public demo.
  Target pressure (2026-12-23, migration 045, `app/pressure.py`, `app/pressure_routes.py`, `components/encounter/PressureGoal.tsx`): for glaucoma patients each eye card says the target and the highest pressure measured here; above the target the number is
  marked. THE APP NEVER TAKES A TARGET OUT OF A NOTE, not even as a number on a button: the physician types it once (`iop_targets`, append-only, newest row per eye, NULL = taken away; an old visit shows the target of its own time). Below the cards stand their own
  newest signed words about it, for each eye, when they were signed after it; hidden only when every sentence repeats the target in force exactly (`_in_force`). Reading the number was built three times and broken three times ("Target 18 OU. Continue drops. Scratch that."; "worse on the left. Target 12."): do not bring it back. `said()` only
  chooses which sentences to show; check a change with `/mnt/project-files/ehr/target_c112_2026-12-23/shown.py`. `tests/test_pressure.py`, `ehr/web/e2e/trends_real.js`.
  Public demo (2026-12-24, no migration, `web/demo_engine/`, `web/demo_files.mjs`, `web/lib/demo_engine.ts`): the note maker, questions, drug checks, codes and everything `/sign` checks are `backend/app` ITSELF, run in the visitor's browser (Pyodide in a worker, about 10 MB, fetched
  and checked at build time, `public/engine/` is not in git). Before, `lib/demo.ts` held a second, simpler copy that filed 53 of 233 exam findings and asked nothing: never write a check there again. `bridge.py` calls the real routes as functions, with stand-ins for FastAPI / psycopg and a database of ONE visit (`Db`): a route that
  asks the database something new must be added there, and `tests/test_demo_engine.py` fails until it is: it sends the same requests to the real API and to the demo's whole backend (`demo_engine/in_node.mjs` = `lib/demo.ts` without a browser, Node 22.15 or newer) and compares answers, chart and next visit, 38 visits and the follow-ups of signing. A new thing signing leaves behind gets a story there. A new package used by those routes needs a wheel in `demo_files.mjs` or stays a stand-in. `e2e/demo_visits.js` (CI job "EHR demo = server") sends the 38 visits through the page.
  Voice in the demo: the speech files are its own (`public/speech/`, 94 MB, kept in the browser after the first time); `whisper.worker.ts` counts the bytes itself for ONE percentage (the library's own numbers are per file, and
  asking for them fetches every big file twice), `SpeechLoading` says what is happening, also after Stop, and `public/sw.js` adds the COOP / COEP headers that GitHub Pages cannot send (several cores).
  No voice at all in the first 8 s = "Nothing heard yet" (both apps). `e2e/demo_voice.js`
  speaks a recording into the demo on a slow line.
  What the demo leaves out stands in ONE sentence, `LEFT_OUT` in `components/Demo.tsx`: a feature without a demo part goes in there.
  Buttons look like buttons (2026-12-24, no migration, `app/globals.css`): an action is a `<button>` (small ones `mini` or `link`) or, when it opens another page, `<a className="btn">`: all with a border and room around it, 40 px high on a tablet. The class `link` is only
  a name now, it is not underlined text any more. Underlined text = a real link inside text (a visit's date, a scan's name). Every fold-out line has its triangle. `e2e/buttons_real.js` opens every page for every role plus the signing window and fails on a bare or underlined button.
  Glasses measurements (2026-12-24, migration 046, `app/refraction.py`): a dictated refraction vanished from the note without a word. Now there is one line per eye (`refraction_od/os`, "-2.25 -0.50 x 090 add +2.00 20/20"). NOTHING DICTATED IS FILED BY ITSELF: every dictated refraction is ONE
  blocking question with the lines the words hold, the words around them, and one press that files exactly those lines ("instead of ..." when another value stands there). Two versions filed "plain" numbers alone; both reviewers broke them with ordinary speech (corrected a sentence later, somebody
  else's, last year's, the target of an operation, a contact lens): do not bring that back. No line is offered when an eye is unclear, two numbers compete, a correction follows (`FIXES`), or an unknown word stands directly behind the numbers (`BEHIND` is a whitelist: add words, never relax); then the
  words are only quoted. A third
  reviewer pressed clean lines whose correction stood nowhere on the card: every sentence that may speak about them is quoted ("also said", `_may_speak`: in doubt it is), a correction among or right behind the numbers (`AT_ONCE`), two adds, or a change ("more myopic by minus 0.75") offers no line, and
  an eye or add that was named without a line (`_missing`, "left eye the same") keeps the question open after the press. Words added after the press are never answered by it (`is_shown`). A fourth found the remarks with a number in them missing ("These are from 3 years ago."): `_may_speak` errs on showing, and the sentence right
  behind the numbers is shown whatever it says, unless it names another subject. The technician's numbers close the question only if they hold ALL that was said (`_covers`), the physician's own entry if it is the same glasses (`same`: plus or minus cylinder); other numbers in the note than the ones dictated last are asked about. The model never writes
  these numbers (prompt rule 9, `clear`, `ambient/reconcile`). An impossible value (axis over 180, cylinder without axis, no 0.25 steps, 20/00) is refused by name when typed and at signing (`problems`). The sign is the meaning: never compare by words (`sr.words` drops "+" and "-"). `without(text)`
  takes the numbers out before vision and pressure are compared and leaves full stops around them: with only commas or nothing it hid a contradiction about the pressure. A fault inside becomes a question. Last signed numbers and the technician's stand under the boxes; no change is judged. Not
  noticed: rare wordings without the word refraction ("She is about a minus 3.", "Axis moved to 95 on the right."), contact lenses are quoted only. `tests/test_refraction.py`, `ehr/web/e2e/refraction_real.js`.
  Glasses prescription (2026-12-24, migration 047, `app/glasses.py`, `app/glasses_routes.py`, `components/encounter/Glasses.tsx`): when the signed note holds glasses numbers for both eyes, the signing window asks with the numbers beside it ("Write it" / "None today"), and one press writes the prescription into `prescriptions`; it prints as a second sheet with the take-home page, with a slip the patient signs
  (FTC Eyeglass Rule: handed over without being asked, the signed slip kept three years). NEVER ANSWERED IN ADVANCE: a first version wrote it by itself unless the note spoke against it (a whitelist of harmless words); its reviewer walked past that with 152 of 167 ordinary dictations ("Hold the prescription until the sugars settle."). Do not bring it back. No answer = the front desk is told to ask.
  The question says whose number is only the technician's. The answer to `/sign` carries the numbers that stood there; other ones = 409. The database stamps each row with its time and the note version it was written after. A signed row never changes: `POST /encounters/{id}/glasses` (signing physician, reason) adds a corrected one, a "still right" or a withdrawal, and other numbers become an
  amendment too; the newest row counts, also as "last time" at the next visit (`glasses.last`). ANY later amendment holds it (`held`: note versions, never clock times; `amend` and this route lock the encounter): it does not print until the physician says "Still right" or corrects it. Expired, withdrawn, replaced by a newer visit's, or measured again later = not printed, and the front
  desk is told why. Good for 365 days from the exam (our choice; some states allow two years). `POST /encounters/{id}/prescriptions` takes contact lenses only. 92015 is added to the claim only by a press; it has no sample price, so the claim waits for the administrator. `standing()` is the one answer to "does it print, and if not why"
  (page, signed note, charts). Corrected or withdrawn numbers stand on no paper: what this route adds to the note is marked `content.glasses`, and the take-home page and letters leave it out; the page and a letter that names powers (`POWERS`) say that numbers in the doctor's words do not count any more. `news(pages())` decides alone whether the front desk must call: it walks what this patient's pages said, printed or told (only a printed sheet puts numbers in their hand; held is no news, withdrawn is); check a change of it on all event sequences (`/mnt/project-files/ehr/refraction_c122_2026-12-23/`), each list of cases missed some. A row typed on an open visit before 047 (`note_version` NULL) is shown as unsigned, never printed. Lock order everywhere: visit, prices, claim (the
  worker too: it deadlocked with an amendment). Not covered: one eye only, contact lenses, pupillary distance, the public demo, a prescription of a physician who has left.
  `tests/test_glasses.py`, `ehr/web/e2e/refraction_real.js`.
  Results of tests (2026-12-24, migration 049 = one column `clinical_findings.test_results`, `app/test_results.py`): 19 of 35 dictated results (corneal thickness, angle, ultrasound, Schirmer, topography ...) were neither in the note nor in a question. Now each one is a line
  of ONE blocking question ("Test result: said, not in the note yet"): one press puts exactly those words under "Tests" (one text for both eyes; no sure eye = Right / Left first). NOTHING IS WRITTEN DOWN BY ITSELF: three versions that filed "certain" results alone were each broken by ordinary speech ("The technician
  mixed the eyes up." after the plan), and the last one asked at 62 of 70 ordinary visits anyway. Do not bring it back. Beside the lines stands every sentence that may speak against them ("Also said", `_may_speak`: in doubt it is shown), and then no answer is highlighted. The model never writes the box (`clear`). Our own OCT and photos of today
  are read beside the scan (`OURS`), visual field results stay with the visual field boxes. `TESTS` = names of tests; an unknown name is silent, add it there. A test plainly done here today is offered for the claim (`done_today`, one press, never highlighted): not one done elsewhere, on another day, cancelled or planned.
  Corneal thickness and the angle stand at the next visits beside the target pressure (`of_the_eye`): the newest per eye; a later result hides an earlier one only when it surely gives a new value for that eye; an amendment that may be about them stands beside the words, never in their place. A doubt in the assessment ("possible glaucoma")
  no longer empties the exam said before it (`scribe_review.hedged`), only a finding it may mean; a result that is asked about here is not asked about again as an exam finding (`covers`). `tests/test_result_sentences.json` = 2,632 dictations of five reviewers with floors that may only rise, and one test builds 2,376 more from parts whose truth is known: run it after every change of `_cut` / `pieces`.
  The dangerous place is a value said before its eye: "Pain left eye, gonioscopy closed 360, right eye open 360." became a right-eye line (`_alone`; when unsure the physician picks the eye). 4 of the 38 correct visits hold such a result and ask once now; before, it vanished. Known gaps: laboratory and MRI
  results, rare test names, own OCT words with no scan on file, a value typed by hand wins over a dictated one without a question, the old visit screen shows the question without lines, thickness and angle are shown only where the target pressure is, never run with the real AI. `tests/test_test_results.py`, `ehr/web/e2e/test_results_real.js`.
  Dictated words kept before the note (2026-12-24, migration 050, `app/spoken_words.py`, `web/lib/encounter/useSpokenWords.ts` for both visit screens, `components/encounter/WordsKept.tsx`): words that stood only in the page were lost with a reload, a crash or an empty battery. Now they go to our own
  server 1.5 s behind the box, encrypted, and stand in the box again when the visit is opened ("Your words from 10:42 AM"); nothing to press. One row per visit, no patient number in it; `ehr_app` cannot delete, so `words` becomes NULL and `revision` only rises. They go when a note holds them (`/process`, `/add-words`), when the box is cleared or
  the words are left out, at signing, at cancelling (which names them first), and after 24 hours (`spoken_words_purge`, worker). Never the words of a recorded conversation: the database refuses them once the visit has an ambient session. A window that knows an older revision gets the newer words offered ("Bring them in"), it never overwrites
  them, and an old revision is refused even when nothing is kept any more (a late save brought cleared words back); after a lost answer the next save always goes out. Words are dropped beside a note only where they stand in it as whole sentences (`model.stands`: "CME OD." is not in "No CME OD."); `/sign` answers 409 `words_elsewhere` while words stand there that no note holds, and the screen looks again and sends its own removal, so that this can never hold a visit for good. "Not saved" is now shown only when saving fails: a save that gets no answer in 10 s has failed, and signing or making the note never waits longer than 3 to 4 s for one. Only 403,
  404 and 409 switch saving off; a refused text is tried again once it changes. In the hook every function that outlives a render reads `now.current` (the old screen learns the visit's id only after its first render: a captured id sent the words nowhere). "Left" at the front desk does not hide a visit with kept words (`PATIENT_LEFT`). The Playwright scripts that need
  "not saved" make `/spoken-words` fail. Not covered: the last 1.5 s before a crash; words over 100,000 characters; the notice about a drug name the page corrected by itself is gone after a reload (its question comes back); a changed server secret forgets the words; "Bring them in" may repeat sentences both windows began with; words that no note ever held go after a day without a word. The demo keeps them in the browser. `tests/test_spoken_words.py`, `ehr/web/e2e/words_saved_real.js`.
  Opening hours (2026-12-24, migration 052, `app/hours.py`, `web/lib/hours.ts`, `components/BookingTime.tsx`, `ToMove.tsx`, `ClinicHours.tsx` on Balances): every booking form offered 9 to 5 on every day, Christmas Day too. An administrator enters hours per weekday, lunch, the length of a visit per doctor,
  closed days and doctors' days away once; the free time filled in respects all of it. NOTHING IS EVER REFUSED: another time can be booked and the answer says why it is unusual (`odd` in Python and `oddTime` in TypeScript say the same words: `tests/hours_cases.json` holds both to them, change it first). Patients booked before a day was closed are
  listed on the schedule ("call and move": Move / Keep this time). Who is listed: a reason that is true now and is not in `appointments.closed_ok`, which holds EVERY reason the person who booked or kept the time was told (closure ids, `weekday`, `hours 09:00-17:00`), and only what was SAID: on a closed day the hours are neither said nor stored. "Keep this time" carries the time that stood on the screen (409 if it was moved meanwhile). Never reduce that to one reason, or to words that are only a guess: the first version kept
  one, and a clinic's closed day hid that the doctor was away too. While no hours are entered (`clinics.hours` NULL) Monday to Friday 9 to 5 is assumed, said as a guess, and lists nobody; closures count all the same. US holidays are offered, never switched on, and named beside the time until they are entered. A follow-up due on a closed day goes to the nearest open
  day the doctor's limit (`late_after`) allows, before or after (`returnDay`). Nothing past that limit and no unmarked US
  holiday is ever FILLED IN while something earlier can be offered (`offers`, `dayWith`): the time stays empty and the form shows lines of one press each (another doctor in time, "in time, but that day is full", an unmarked
  holiday "Ask first", the own doctor "N days late"). A moved follow-up carries `due_on` and `late_after` (`main.RETURN_OF`): it is searched near the day it was booked for, but late is counted from the day the doctor wanted. The
  signing window says in one line when a return visit cannot be in time with this physician (`cannotBe`; `medication-list` answers `returns`); it asks nothing. "Return visit booked late" names the doctor who is away and when they are
  back (`hours.away_until`). A new holiday, closing or "full" rule belongs in `places` / `notFilled`, and into the second account in `hours_unit.mjs` (12,000 random clinics). Why a doctor is away is never asked or stored. A new route that books must call `hours.told`. Gaps: no working weekdays per doctor, no half days (a late opening on one date), one lunch for all, holidays only of the next twelve months, the demo has the
  closed days but not the settings. `tests/test_hours.py` (its random clinics compare the list with a second account of who was told what), `ehr/web/e2e/hours_unit.mjs`, `hours_real.js`.
  Every line of the plan (2026-12-24, no migration, `app/plan_lines.py`, `Note.tsx` PlanLines): "CT orbits now", "Send to the emergency room now", "Genetic testing" stayed words that nobody was told about (25 of 40 ordinary plan sentences). Now every part of the plan is accounted for: a prescription, an order, a return visit,
  a letter, a code, advice to the patient; what is none of these is a line of ONE question (`plan[tasks]`), and one press makes it an order (a technician's; the front desk's for hospitals, doctors, records and calls), "Nobody needs to be told" ends it. NOTHING IS FILED BY ITSELF, with one exception: a biopsy or culture
  taken here today gets the order "Result of the biopsy" (`taken`), open until somebody read it. Hospital words are asked about outside the plan too, and `order_details.SENDS` / `_NOW` make now, stat, tonight and the emergency room urgent. A part that names work is silent only when a known wording speaks for it (no, done, if, told to the patient);
  a short name that is no known word (`KNOWN`) is asked about. An order stands for a part only if it is the same thing: a clearance for the operation, or a result to collect, is not the operation. A sentence that corrects itself stays one line without an eye. `returns._PHONE` ("call her with the result in one week" books no visit) is one exact wording; two looser ones lost real visits.
  `tests/plan_sentences.json` = 1,406 lines of three reviewers that somebody must be told about (about 1,030 went silent before, 60 now, listed in `silent`) and 679 that need nobody (9 asked, listed); both lists may only shrink. The third reviewer's lines were new to the rules and 142 of 738 were missed at first sight, so expect about one unusual wording in five to be missed.
  Known gaps: "next visit" procedures, "if ... then ..." with a test behind it, dictation without punctuation is one long line, the old visit screen shows the question without buttons, an edited plan line is asked about again, never run with the real AI. Also: a day of the month is no eye pressure ("right eye on January 14"), a tetanus shot is no eye injection. `tests/test_plan_lines.py`, `test_plan_tasks.py`, `ehr/web/e2e/plan_tasks_real.js`.
  Patients' phone calls (2026-12-24, migration 051, `app/calls.py`, `app/call_words.py`, `components/Calls.tsx`): "right eye very painful since last night, had a shot 2 days ago" could only become a booking and reached no doctor. Whoever is on the phone writes one line on the patient's page; it stands on the doctors' lists
  (Tasks, the chart, sidebar) with number, last visit, last treatment, medicines and allergies until a doctor answers with one press (come today / this week, refill, I will call, or a line); the answer is a task of the front desk. BEFORE REAL USE an eye doctor must confirm the word list and the limits (60 minutes, 7 and 14 days: ours).
  THE DESK DECIDES whether it is an eye problem or can wait; known bad words always win. A list of harmless words that let a call wait by itself was built once and broken with 92 of 115 ordinary sentences: do not bring it back. About one fresh urgent sentence in three has no known word (`tests/call_sentences.json`: floors that may only rise). The reason of a booking goes the
  same way (`from_booking`): a known bad word by itself, and what is not surely an errand asks the desk with the same two buttons (`call_words.ordinary`: every word known, and a word that says why they come; "check right eye" is none, nor "new" or "2 days" without "follow-up"). That list only ever saves a question. Nothing is closed by silence: "come today" is not told without a booking ahead (409), and what an answer rested on may end (not reached, booking missed, cancelled or moved, charts separated): `reopen` asks the doctors again (answer 'again'). A refill is exactly a line of the medication list, checked for drugs
  (a warning is pressed past by name); an order stands until a doctor takes it back or the line is stopped, whatever else is answered. WHAT THE PATIENT HEARS ABOUT REFILLS IS ONE TASK worked out anew from the refills themselves (`med_list.refill_news`, `tasks.news`, `refill_off`), never text added to an older task: three reviews found the desk saying "is ordered" about a refill that did not come.
  A new way in which a refill ends must set `refill_off` and call `refill_news`. What the pharmacy must cancel is worked out the same way (`cancel_at_pharmacy`, `_pharmacy`: one task per line that names every bottle to cancel and every one that stands). Never append a sentence to an open task: five reviews found such notes out of date. `calls.wait` looks up with every reading of the technician's list what the chart NOW says against a refill that is not called in yet and no doctor had seen ("WAIT, ask the doctor"). Closed as sent all the same: the doctors get an urgent task (`called_in`). `med_list.stop()` is where a bottle can be forgotten: the same line listed twice, one eye and then the other, a new prescription stopped before it was sent (`_owed`). On the page: nothing moves while something is typed, a press within 0.7 s after the list changed is refused, an answer without a reply is looked up (`settle`, `GET /calls?call_id=`), never declared failed.
  Calls and bookings know of each other (2026-12-24, no migration): a booking's call is off the lists while its patient is checked in and once the visit is signed (`_AT_VISIT`), because its words then stand on the visit. Looked up at every reading, NEVER written: "left", "still here", a cancelled visit, an hour in which
  nobody began, or the next day bring it back by themselves, and what was asked anew after they came waits for its own answer. Whether the doctors "have this already" is asked of what stands on their lists NOW (`_WAITS`): a hidden call once swallowed every later booking. Checked in to a visit that was there before
  (`calls.joined`), the call is asked again instead of hidden: the doctor may have that visit on the screen, or has signed it, without the words. Both reasons are kept, also when one seems to stand in the other ("no eye pain" is not "eye pain"). A call by phone never ends by a visit, it only stands
  lower ("has come in since"): whoever is on the phone comes before patients who are here or booked for today. "Book" on "come today" opens the form filled in (`/schedule?call=&task=`, numbers only), and the booking ends that task in the same transaction (`booked`: a later day asks the doctors again, a time that is over
  books nothing). The page says "the doctors see it" only when the server says so (`called`). Sequences: `/mnt/project-files/ehr/calls_c152_2026-12-24/`.
  Compare a change with random sequences of orders, take-backs, stops, joins and answers (`/mnt/project-files/ehr/calls_c141_2026-12-24/`): lists of cases missed faults four times. Gaps: English mostly; a doctor cannot take a call; billers see none; not in the public demo; right after joining two charts there may be two refill tasks; a call on the wrong chart cannot be taken off
  after "I will call"; a line ("wait until your visit") does not come back when that visit is cancelled; an allergy written down after a prescription was SIGNED is not said to the technician. `tests/test_calls.py`, `ehr/web/e2e/calls_real.js`.
  "Exam unchanged" (2026-12-24, no migration, `app/unchanged.py`, `Unchanged.tsx`, `lib/encounter/unchanged.ts`): a returning patient's "Exam unchanged from last visit." left the exam empty. Now ONE question shows the lines of the last signed exam with its day, and one press files exactly those into EMPTY fields. NEVER FILED BY ITSELF, never
  offered without words that are surely about the eye exam (`claims`; "motility exam unchanged", "discs are identical" are none), only for the structures and eyes the words cover. What was said today wins: it stands on top or closes its field. Every sentence that is not known word by word to be harmless stands beside the lines, wherever it is said
  (`_harmless`, `_SAFE`: `rest` = in full, no button highlighted; `also` = small): four reviewers (about 3,700 dictations) walked past every list of BAD words, so add harmless WORDS, never relax the rule. An old finding is offered only when every word of it describes an eye for good (`_STANDING`); edema, cells, fluid, bleeding or staining (`_COMES_AND_GOES`) stand
  under "Not offered, please write it". Closed too: what an operation since then changes (`_OPS`, `OPERATION`; treatments, orders, later visits), a corrected visit, a chart two people shared. The signed note keeps where each line came from (`content.unchanged`: field -> the day it was really described, chained over visits; worked out on the server from the note, so a changed word is today's). A
  doubt that comes later (a treatment typed in, words added) asks again (`doubtful`, `findings[taken over]`). Every look at the last exam is audited, and only after the words were said. A fault inside offers nothing. The last exam can be opened in the "Last visit" box; "same drops" in the plan offers the listed drops by name (`sameDrops`); a diagnosis the problem list knows with its stage comes first
  (`diagnosis_search._steady`, only when today's words name no other stage or change). `tests/unchanged_sentences.json` = 2,442 dictations: run them after every change. Known gaps: a newer visit that holds one exam field hides the exam before it; speech without any punctuation gets no lines; "same as last year" is taken as the last exam (its day is shown); "maculas are the same" may mean each other; the old visit screen
  shows no last exam box; never run with the real AI. `tests/test_unchanged.py`, `ehr/web/e2e/unchanged_real.js`, `unchanged_unit.mjs`.
  "Refill all drops" (2026-12-27, no migration, `app/same_again.py`, `app/refill_directions.py`, `SameAgain.tsx`; works in every visit, assistant on or off): "Refill all drops", "same plan as last time", "same tests", "same interval" were signed with everything green, and nothing was refilled, ordered or booked. Now each is ONE blocking question with the exact rows: the ACTIVE lines
  of the medication list, the tests and the return visit of the last signed visit, and that visit's WHOLE plan with its day beside them. One press files exactly the ticked rows and answers the question; NOTHING IS FILED WITHOUT IT. Not offered, but named with the reason: a line without directions, one the plan may stop, a treatment, a chart two people shared. "Extend" is never turned into a number.
  A row is TICKED only when every word beside the order is known to be harmless (`_SMALL`, `_FREE`, `_CALM`); else it is shown, unticked, with the sentence ("Also said"). Four reviewers (about 2,900 sentences) walked past every list of bad words: add harmless WORDS or whole phrases, never relax that. A second drug that is named by its kind ("and the beta blocker") keeps the question open. Refills go the
  way of phone refills (`med_list.refill`): a second order of a line, or one beside a prescription not called in yet, says "one bottle, not two" to the technician. `refill_directions.other()` compares what else was said about a refilled drug (how often, when, eye, strength, a course, a pause) with its line and asks: the refill repeats the list word for word, so the pharmacy would hear the old directions. `returns.relative` ("extend by 2 weeks")
  books no visit in two weeks. BEFORE REAL USE an eye doctor must say what "refill" without a number means (one bottle or the usual supply): until then the technician is told to ask. After any change run `tests/test_same_again_sentences.py` and `test_same_again_second.py` (their `known` lists may only shrink) and, for the tasks, `/mnt/project-files/ehr/same_again_c211_2026-12-27/`. Gaps: about 1 plain order in 20 shows its rows
  unticked; cap colours ("the yellow top once a day"), "if the pressure is still up, ..." and a few rare wordings about new directions are not noticed; the same drug under two names is two lines; the old visit screen shows the question without rows; never run with the real AI. Told to the assistant (`AGAIN` in doing.ts), it is a ready line that only brings the words into the note: the question there still shows the rows, so two presses. `ehr/web/e2e/same_again_real.js`, `doing_real.js`.
  Weak wireless (2026-12-24, no migration, `web/lib/api.ts`, `components/TryAgain.tsx`): one lost answer left a page broken or "Loading..." for good. Now `api()` asks a READ again by itself, twice within a few seconds, when no answer or a server fault came; a try is given up after 8 s of silence, the last one after 16 s (a busy server may need its time).
  NEVER A SAVE: a request is a read only if it is a GET or stands in `LOOKS_UP` (POST routes that only look something up). A new route of that kind goes into that list only together with a case in `tests/test_asked_again.py`, which proves that it changes nothing but the access log. 401, 403, 404, 409 are answers, asked once; a refresh of the sign-in that got no answer is asked again by a person only (`signIn`).
  Every try carries the same number (`X-Aetheris-Read`), so the access log counts one look at the chart (`audit.SAME_READ_SECONDS`). A page that loads something keeps the reason of a failed load in a state of its own (`lost`, not the `msg` of a save), shows it with `<TryAgain what err again>` and never "Loading..." or "none" beside it;
  `again` loads only that part and runs on a press only: by itself it would keep the session of an unattended screen alive. With a form open it must not take away what is typed (`tasks/page.tsx`). A poll waits while its last request is under way (`running`), else each one overtakes the one before and nobody hears that the connection is silent. Code that asks again by itself passes `once`. A new page goes into `PAGES` of `ehr/web/e2e/weak_wireless_real.js` (every read fails once, then all of them; `ONLY=/tasks`; `EACH=1` = one request at a time). Gaps: a save without an answer still shows the browser's own words on some pages; the visit screen's own boxes keep their own buttons.
  Lost saves (2026-12-24, migration 055, `app/saves.py`, `save()` in `web/lib/api.ts`, `components/SaveNotice.tsx`): a save whose answer got lost could be stored twice, and "Failed to fetch" said nothing. Now EVERY save carries a number (`X-Aetheris-Save`): the page sends it again with the same number for about 20 s, and the server
  carries one number out once, in the save's own transaction, and repeats its first answer. So a new page or route needs nothing: call `api()`. The same thing pressed again is the same save ONLY for a minute and while nothing else was SENT since: later an old answer may be untrue (an allergy taken off meanwhile, a check-in taken back). Then, and when something else is saved on that route, `POST /saves/<number>/settle` first makes sure that the lost one was stored or never will be (`ARRIVED` = it was, look first). Saves of the same thing (`about`: the route, and on some routes the patient, code or eye) go ONE AFTER THE OTHER, each until its answer or until it is given up; cutting the older one short lost real saves. After any change run `e2e/save_unit.mjs` (random presses on a lossy line against what the person was told; two versions that looked right failed it).
  Never say "not saved" without an answer. `NO_NUMBER` = one-time codes, recorded conversations, files, routes with transactions of their own (the same list in both files, `tests/test_saves.py` compares them; answers are kept ten minutes, numbers seven days): these say "Look before you press again". `own: ms` = saves with an id of their own (autosave, signing, added words, kept words, calls). A new write
  route must use `_conn`, else a number on it does nothing (the test says so). The doctor's autosave: while a save has no answer the look for other windows sends that save again instead (`pending`), and a copy under one of this window's own `request_id`s is no other window's (`ownSaves`); a note asked for without an answer is fetched by the page itself (`lostMade`, `noteArrived`), but only while nothing was written into the note since. Test both sides after any change there.
  Gaps: image uploads and staff accounts are not sent again; a reload forgets the number (the page then shows what the server has). `ehr/web/e2e/lost_saves_real.js`.
  Visit assistant, step 1 (2026-12-25, no migration, `web/lib/assistant/`, `components/encounter/Assistant.tsx`): SWITCHED OFF. It needs the build flag `NEXT_PUBLIC_ASSISTANT=1` AND a choice per person and device (off | on the screen | aloud); turning it on for real doctors is andrew's decision. While dictating, "Chart, last pressure right eye?" is answered in about 2.5 s
  (the first one up to 3.6 s) on the screen and aloud, "Chart, show the last OCT left eye" opens it. It only reads this patient's chart; it writes, confirms and signs nothing. No paid AI, nothing leaves the clinic: the speech engine is the dictation's, the voice is 184 clips of our own (`public/assistant/voice.mp3`, `clips.json`, made by `assistant/make_voice.py`), never `speechSynthesis` (some browsers send that text away).
  The patient hears it: numbers, dates and neutral words only; allergies, diagnoses, notes, "is anything missing" and whatever is doubtful (mixed-up charts, an amended visit) say "please look at the screen".
  THE DICTATION COMES FIRST. (1) `ask.ts`: a question is taken out of the text only if it begins with "chart" at the start of a sentence, EVERY word of it is in our wordings, it ENDS the passage and nobody speaks on; else every word stays, the page says so and one press answers it. A value right behind it puts it back as its label (`valueFirst`). "charge" is how the engine hears "chart" and also billing ("Charge OCT both eyes."): it needs words that ask.
  (2) `own.ts` `judge`: what the microphone took in during an answer is heard on its own and compared with it by loudness and words: drop | write | keep (a mark with its sound) | mute (silent for the rest of the visit). When unsure it is "keep". Reviewers found "left eye", said softly behind an answer, dropped, and in a noisy room the voice's own last words written: test every change with several room noises (the grid in `assistant_unit.mjs`).
  New wordings go into `WORDINGS` / `LEAD` as whole forms; a statement or an order ("Chart, get OCT left eye") must stay text. Gaps: about 1 ordinary wording in 4 is not understood; an unusual value ("the machine says 18") loses its label; words said OVER the answer become a mark; "Chart, close" does not stop the voice (Escape does); no listening mode or old visit screen; never tried with a real voice, room, Bluetooth speaker or iPad. `e2e/assistant_unit.mjs`, `assistant_real.js`.
  Visit assistant, step 2 (2026-12-25, no migration, `app/listen.py`, `app/each_eye.py`, `web/lib/assistant/useListening.ts`): SWITCHED OFF, same flag and choice. A moment after the dictated text or the note has changed, `POST /encounters/{id}/listen` compares it with THIS patient's chart and answers facts, mostly none: right and
  left exchanged (`each_eye.today`: implant and own lens, disease, treatments, numbers), a drug a label rules out, allergies denied, the last pressure, the last injection, "never treated", a drug that was stopped because of a problem. One quiet line: what was said, what is on file, its day. NEVER which of the two is wrong, no advice; it writes nothing and holds
  nothing up (also a line in the signing window, asked anew when it opens). It never calls the paid AI (`scribe.offline`), a fault answers "no facts". The dictation is read again and again while it grows, so A WRONG ALARM IS WORSE THAN A MISSED ONE. The first version listed the wordings that must NOT raise a line; its reviewer got 156 wrong lines out of
  768 sentences, the second one 165 out of 1,254 with the sentence BESIDE a remark ("Last pressure was 26. Before the tube was placed."). Now a remark about the past counts only between sentences that open with a topic of their own (`_BEFORE`, `_NEXT`: add topics, never "she" to the next one), nothing
  is said about it again further on (`_LATER_*`), lids, insulin, a knee and the like are not mentioned (`_BODY`), and no unsigned visit lies in between; and EVERY word of a part of a sentence must belong to a known form ("last pressure was 18 right eye"), else nothing is said: to notice more, add a whole form (`_AGO`, `_LAST_IOP`, `_KNOWN`, `_NO_ALLERGY`), never loosen one. A sentence that is taken back, and the two before it, count for nothing (`settled`); a diagnosis counts only if
  `diagnoses.issues` finds nothing against it; an eye named only in the sentence before is never held against an injection (both eyes may get them), nor a good eye named behind the disease ("wet AMD, right eye not involved"); "last pressure" is the last signed visit alone, never an older one. Once there is a note only the note is read, not the dictation: a line must go away when the doctor corrects what stands on the screen. Aloud only "please look at the screen", once per line, in a pause of 2.5 s with the microphone on. Charts two people
  shared give allergies and drugs only. BEFORE REAL USE an eye doctor must confirm the lists in `each_eye.py`. After a change run `tests/test_listen_sentences.py` (about 3,100 sentences, visits and corrections, `listen_sentences.json`), `test_listen.py`, `test_each_eye.py`. The lines stand below the text box, so that none pushes it away. Gaps: a line may stand for a moment until the next sentence takes it back; about half of exchanged eyes are noticed (those with a lasting difference on file), an
  injection said to be given in the other eye only once the note is made, "previous pressure", a drug whose name we do not know, free wordings, listening mode, old visit screen. `ehr/web/e2e/listen_real.js`.
  Visit assistant, step 3 (2026-12-25, no migration, `app/recap.py`, `app/pressure_change.py`, `components/encounter/Recap.tsx`): SWITCHED OFF, same flag and choice. Until there is a note, a small box above the last visit says what is different since this patient was last here (`GET /encounters/{id}/recap`, the visit's own doctor): a pressure
  that is clearly up WITH what the chart holds since the last one (a steroid, a pressure drop that was stopped), missed appointments, what was added to the lists between the visits, the worst two worrying calls. Dated facts in the chart's own words, never a reason or advice, and never "nothing has changed": no lines, no box. ONLY WHAT THE PAGE DOES NOT SAY ANYWAY: a first version repeated
  "pressure 29, was 16" and "vision 20/40, was 20/20", which stand on the eye cards. NO PART OF A PLAN IS QUOTED: the sentence "if above 24, start timolol" was picked out of the last plan at first, and a reviewer got it without its eye, its exception or its correction, or with another drug's correction behind it; the whole plan stands right below. Do not bring that back. A new
  medicine is left out only if that very line is named with the pressure (by id, not by name: the other eye's is another line). A chart two people shared gets none. A second reviewer (dates and names, not wordings): a medicine is one line per NAME, never per ingredient (a stopped steroid was named as the one still used), a call is hidden only by its number or by the same words of the last 14 days, and a refill never hides "come today". BEFORE REAL USE an eye doctor must confirm the limits (6 mmHg or above the target; steroids given into the eye for 183 days, fluocinolone implants for three years). Gaps: a first visit has none; steroid creams, inhalers
  and nose sprays are not named; a call answered while the page is open shows only after the page is opened again; not on the old visit screen or aloud. `tests/test_recap.py`, `ehr/web/e2e/recap_real.js`.
  Visit assistant, step 4 (2026-12-25, no migration, `app/before_leaving.py`, `Differs` in `components/encounter/Assistant.tsx`): SWITCHED OFF, same flag and choice. Once there is a note, `/listen` also answers facts of `kind` "leaving", shown as "Before the patient leaves" below the dictation and in the signing window: they came for new flashes, floaters
  or a curtain and the boxes of the vitreous, macula, vessels and periphery are empty; a scan or report no physician has read, or that changed since; a disease or treatment that needs a return visit, and none can be booked from this note (`returns.return_days`, what signing does), no other is due or booked. It writes nothing, holds nothing up, is never spoken.
  EVERY LINE SAYS WHAT THE RECORD HOLDS (a box, a code, a row), NEVER WHAT SOMEBODY DID OR DID NOT SAY: two versions that listened ("nothing was said about the double vision", "nobody mentioned the pressure", "nothing about the retina") were each wrong in both directions on ordinary notes in review: needless or untrue on 49 of 120, silent on 37. Do not bring them back; a pressure above its target is marked
  on its card, open orders stand under "Still open". A reason counts only when every word around the complaint is known (`_PLAIN`: add words, never relax). These facts change without a word being said, so the page asks again after every chart refresh and in the signing window (`anew`, `current` in `useListening.ts`; it waits 250 ms at most when what differs is known). `audit.apart` = a part of an answer that may
  fail: what it logged as read was undone with it and is logged at the next look. BEFORE REAL USE an eye doctor must confirm COMES_BACK and TREATED. Gaps: a finding dictated and not filed ("DFE, no breaks") still brings the first line; "Friday", "4m", "q8w", "in the spring" bring the return visit line, because signing cannot book them; a drug course ("for two weeks") counts as a visit there as it does at
  signing; not on the old visit screen. `tests/test_before_leaving.py`, `ehr/web/e2e/leaving_real.js`.
  Visit assistant, step 5 (2026-12-25, no migration, `answer.ts` `before`, `listen.too_soon`): SWITCHED OFF, same flag and choice. "Chart, injection check, left eye" (exactly that; "time out" and "before the injection" were tried and took dictated words out; or the button, for a patient who has had an injection) opens one sheet: allergies, the last injection of each eye with drug and day, today's pressure, the whole last
  assessment and plan, all treatments. A doubtful chart hides no allergy there. Aloud only the last injection, then always "please look at the screen": it never says that all is well, and the plan is never read for "which eye is next". Once there is a note, an injection billed for an eye that had one of the same family (anti-VEGF) less than 25 days ago is one quiet line of `/listen`: the wrong
  eye when both are treated in turn, or one that is early. It needs the drug of today, pressed under "Done today" or named and not as an earlier one, and the last drug and its eye on file; else it is silent (also beside endophthalmitis, and when two people shared the chart). BEFORE REAL USE an eye doctor must confirm the 25 days. Gaps: injections given elsewhere are known only when somebody typed them in; not on the old visit screen. `tests/test_listen.py`, `e2e/injection_real.js`.
  Visit assistant, step 6 (2026-12-25, no migration, `app/watching.py`, "Over the years" in `components/encounter/Recap.tsx`): SWITCHED OFF, same flag and choice. Part of the recap before there is a note: hydroxychloroquine, chloroquine, pentosan or vigabatrin on the medication list, glaucoma or diabetes on the problem list for a year or more, and no test of its kind for a year and a
  half ("Plaquenil 200 mg on the medication list at least since Jan 3, 2020. Stored scans, exams and billed tests here: no OCT of the macula or visual field"). Never that something is due. A LINE SPEAKS ONLY OF WHAT CAN BE COUNTED (stored scans with a day, filled boxes of the retina, billed codes; an amendment's codes replace the signed ones, a code taken off the claim is none), so it stays true whatever a note says in words. The first version said
  "none on file here" and leaned on lists of words; two reviewers found it untrue for 46 of 65 and 65 of 105 ordinary notes. Do not bring that wording back. The words (`_FIELD`, `_OCT`, `_BACK`, `_TOXIC`; notes, dictations, reasons, bookings, orders, treatments) only keep NEEDLESS lines away: spoken of within a year and a half = no line, before that the line names the day of the entry. Add wordings
  freely; `_NOTHING` holds what only looks like a test ("Return in Oct", "Dr. Patel", dates, the confrontation test, which is what the technician's fields box is). Hydroxychloroquine: yearly after five years, sooner with kidney disease or tamoxifen on file. BEFORE REAL USE an eye doctor must confirm the lists and limits. Gaps: after joining two charts a line that stood on both counts only from the kept chart ("at least since"); ethambutol (a matter of months), high doses, tests done
  elsewhere that nobody wrote down, a test that was only planned keeps the line away for a year and a half, not aloud, not on the old visit screen. `tests/test_watching.py`, `tests/watching_sentences.json` (537 sentences of two reviewers; `missed` and `silent` may only shrink), `ehr/web/e2e/recap_real.js`.
  Visit assistant, ask in your own words (2026-12-25, no migration, `app/look_up.py`, `web/components/encounter/Found.tsx`, `freely` in `lib/assistant/ask.ts`): SWITCHED OFF, same flag and choice (on in the demo). A question that is none of our wordings ("Why was timolol stopped?", "right pressure last 3 visits"), typed in the ask box or spoken, is looked for in
  THIS patient's whole record: chart lists, targets, glasses, scans, calls, tasks, bookings, every box of the signed notes. It shows the ENTRIES that hold the words, whole, with day and place, and concludes nothing: never "yes" or "no", "no entry holds these words" says so of the words only. No paid AI, nothing leaves the clinic, the question is not stored (only the look at the chart is logged, each time).
  Aloud only "on the screen". Rules two reviews (30 faults) forced: a corrected note never stands without its corrections, and what was taken off as a mistake (problem, treatment, medicine) is said beside the note that still holds it; a drug that is named ALWAYS shows its line of the medication list (without it a stopped drug looked as if it went on); a count only when every word is in the treatments counted; the other eye stands
  below and is named, never left out; `partly` says that more entries hold a part of the words. Names stand in `app/look_up_names.py`: `ALIKE` = two names of ONE thing (a new one needs a pair in `tests/look_up_names.json`), a KIND finds its members one way only in `SAME` ("statin" finds Lipitor; Lipitor must never bring Crestor, nor CRVO a BRVO); a word under five letters is a whole word ("HIV" stood in "hives"), "Oct 3" is no scan, and no name may be a small word ("ON" is optic neuritis and stands in "On the list since"). Whole kinds of trouble ("any heart problems?", lungs, immune system, injury, infection, cornea ...) are kinds as well, and the medicines of such a trouble belong to it, because they are often its only trace on the chart; `other` in `look_up_names.json` = pairs that must not be brought (short forms mean other things: MD, Dr. Rao, MS Contin, hearing aids), and a new longer name of a kind takes its words away from an older one, so compare old and new. `_spelled` never turns an unknown word into an ordinary one ("latex" is not "later"). `_period`: "last year" = the calendar's, "the last year" = twelve months
  back, a bare month is the coming one only beside an appointment; the page always prints the days; a limit that cannot be applied ("above 40") is said (`dropped`), never left out in silence. `freely` takes a question out of the dictation only when it has the word order that only a question has, no comma, no value, nobody spoken to; "Chart, has cataract right eye?" is dictation, as is "what was a small tear is now sealed?" or "do we stop timolol?" (162 sentences of two reviewers in `assistant_unit.mjs`): never relax it, what is left in the text costs one press. A new section of `main._chart` needs a line in `SECTIONS` and `_of_chart`, the demo's
  rows come from `chartOf` (`lib/demo.ts`). Gaps: it finds words, not meaning ("is she getting worse"); drugs that are not in `drug_labels.py` have one name; letters, bills and pictures are not searched; the old visit screen has none. `tests/test_look_up.py`, `ehr/web/e2e/look_up_real.js`.
  Visit assistant, one eye over the years (2026-12-25, no migration, `app/over_time.py`, `web/lib/encounter/overTime.ts`, `components/encounter/OverTime.tsx`): SWITCHED OFF, same flag and choice (on in the demo). "Chart, show the pressure history" (or vision; or the button "Over the years") draws every measurement of the signed visits true to scale in time, with target,
  injections and lasers, and below it each drop against pressure and each steroid by the days it stood on the medication list, with the pressures of those days; then all of it as a table by day. IT CONCLUDES NOTHING: never that a drop worked, "on the list" is not "used" (it says so), a line brought from an old system has no beginning. Lines of one name without a gap are one bar (`_runs`,
  checked day by day against a second account in `tests/test_over_time.py`). What a review found and must stay: a drop taken off is "not measured again while it was listed", never "not measured since"; every line inside one bar stands in the table with its own directions and reason (`lines`); a line without an eye is a bar of its own; days between injections only when nothing in between may have been one too; what has no place on the drawing ("soft", the other kind of vision) is said under it; today's note wins over the technician's number, both are named; "Chart the pressures over time." without a pause behind "chart" is an order and stays in the text. a long row of pressures is told by its lowest and highest, never cut short (it hid 44); a number is written only where it touches no other number and is nearest to its own point (`number`); a target taken away is named so; days between injections are given only when nothing but a laser or an operation lies between (never a list of drug names); "chart" without a pause and without a word that asks is an order ("Chart IOP trend."). Two eyes side by side have ONE scale; with and without correction are never one line; today's unsigned numbers come from the page. Aloud only "on the screen". `overTime.ts` is pure: `e2e/over_time_unit.mjs` (400 random charts: no value lost, nothing outside the drawing). Gaps: a pressure in words ("soft") stands only in the
  table, no scan measurements (thickness of the nerve layer), a drop whose name we do not know as a pressure drop is not there, not on the old visit screen.
  Visit assistant, answers worked out of her numbers (2026-12-25, no migration, `app/worked_out.py`, top of `Found.tsx`): SWITCHED OFF, same flag and choice (on in the demo). "What was the pressure before the laser?", "was it ever above 30?", "highest pressure on timolol", "how far apart were the injections?" are answered above the entries, per eye: which measurement was the last before, that day, the next
  ones after, how many of how many, each with its day. It counts and never compares: no "went down", no "worked"; what else changed in between stands right below ("Also since then: ..."). Only SIGNED numbers count, today's stand beside it as "not counted"; "on the list" says nothing about use; a star = the note was corrected later. `understand` takes a question only as a WHOLE known wording: one unknown word and the entries alone answer, as before; a limit that was applied
  is no longer reported as "not looked at". `ask.ts` `SURE` = the few spoken forms with a number or a second verb in them, as whole wordings (everything else goes through `freely`, never relax that). `look_up` and `worked_out` must not import each other at the top (each test file must run alone). What two reviews (28 faults) forced: "started Eylea" is the FIRST injection; when two events may be meant both are shown, never one chosen in silence; a drug that is a drop AND an implant gives both; a brand on file means that brand alone (Susvimo is no Lucentis), one that is not on file is said so; "stopped" does not count when another line of the same drug went on; every
  stretch on the list counts for "highest on ..."; what cannot be compared ("soft") or placed (no eye, no drug recorded, an operation we do not know) is named under it, never left out. "Is the pressure ..." asks about today and is not answered from the past. After a change compare random charts with a second count (`test_worked_out.py`). Gaps: no comparison of two drugs, no "3 months after", thickness and cup are not counted, spoken it only says "on the screen".
  Visit assistant, asked by a press (2026-12-25, no migration, `web/lib/assistant/press.ts`, `question` in `lib/useDictation.ts`): SWITCHED OFF, same flag and choice (on in the demo). "Ask by voice", the key A, or F9 (also while the cursor is in a text box: a foot pedal set to it, both hands are busy at the slit lamp), ask without "chart", pause 1.2 s: from the press to the pause is a piece of its own that is answered
  and never dictated. With the dictation off the microphone opens for that one question only and `status` does not change; while dictating a question counts as `pending` (it may hold dictated words, so it holds signing). EVERY WORD IS EITHER IN THE QUESTION THAT IS SHOWN OR IN THE TEXT: two reviews found 26 faults, nearly all of them a finding taken for a part of the question or a word that stood nowhere. What they forced: while dictating (`heard(text, live)`) a free question
  is ONE sentence, whatever is said behind it; only a sentence with a question mark or a whole known wording is a second question; behind a comma everything is dictated except the few words of `PART` ("before the laser"); the eye in front of a finding stays with the finding and the question is then answered for both eyes ("Last pressure? Left eye. Corneal ulcer."), "sorry, left eye" belongs to the question; what goes into the text is also said on the page ("Not part of the question, so it is in
  your text"); speech without words is a mark that moves with the words beside it (`gap`: one character each while `heard` sorts) and is never dropped; "thank you" closes nothing (the engine hears it in silence, too). When a press falls into the first word, the question begins where that word began (`part`). A word said behind an answered question ("before the laser?", "and left eye") stays in the text and the page offers the joined question (`joined`). Looser wordings are allowed here (`SAME`), because
  nothing asked this way can be a sentence of the note; never copy them into `ask.ts`. What was heard stands in the ask box, where a misheard word is corrected. After a change: truth-known random texts and random orders of presses, starts and stops against a pretend microphone found more than fixed cases. Gaps: a finding run into a free question with no stop, comma or pause becomes a part of it (shown); never tried with a real voice, room, foot pedal or iPad; not on the old visit screen. `e2e/assistant_unit.mjs`, `ask_voice_real.js`.
  Visit assistant, before a prescription (2026-12-25, no migration, `app/may_have.py`, `MayHave` in `Found.tsx`): SWITCHED OFF, same flag and choice (on in the demo). "Can she take Diamox?" shows what the labels say against this chart (`drug_check.visit`, the very check of a prescription) and every earlier use, "Which pressure drops are left?" the same per kind (`KINDS`) and the
  lasers and operations for the pressure. NEVER "yes", "safe", "never tried" or an order of preference; a silent check says WHAT it compared (these allergies, these problems) and what not. A question is understood only as a whole wording with drugs we know: a word that is left out would read like a yes ("with alcohol", "2 Diamox", two drugs with "and" or a comma, a year). What two reviews (about 35
  faults, none of them a lost warning) forced: earlier use is told for BOTH eyes whichever was asked; every reason of merged lines, not only the last; relatives apart (`_RELATED`, `_related`: also lines that name only the class, the reason of another line "it was the timolol", allergies to a relative); notes, calls and cancelled bookings that name it are counted beside the list with a button (`_named`, counted
  before anything is cut off: 30 injections hid a call); what the check cannot read is named, lines of the medication list too (`_unread`: "DORZOL/TIMOL SOL", "sulfa and a glaucoma drop"; `_GENERAL` = common medicines of the body that are not worth naming). A new sentence on that screen must be true for a chart where the drug stands under a name nobody can read. Lists there are sorted, or the demo and the server
  differ. `look_up_names.THEMSELVES` = medicines spelled almost like an eye drug, never respelled ("Maxzide" is not Maxidex). Voice: `SURE` in ask.ts takes it out of a dictation only with a known drug name ("Chart, could she have GCA?" stays), press.ts `WHOLE` = everything behind its comma is dictated. BEFORE REAL USE an eye doctor must confirm `KINDS` and `_RELATED`. Gaps: doses, kidney values, pregnancy, most
  effects of two drugs on each other, resolved diseases, two drugs at once, foreign brand names are only named; the last fixes were tested, not read by a third reviewer. `tests/test_may_have.py`, `e2e/look_up_real.js`, `assistant_unit.mjs`.
  Visit assistant in the public demo (2026-12-25, andrew's yes for invented patients only, no migration): built in by `pages.yml` alone, one press turns it on, aloud by default there (`useAssistant.ts` `DEMO`); the real EHR keeps it off. `/listen` and `/recap` are the server's own code in `bridge.py`; its stand-in database answers them from the rows of the patient's chart (`lib/demo.ts`
  `chartOf`, `Db._chart`), and a query it does not know is an error even when the route swallows it. A new query in listen, recap, each_eye, watching, before_leaving, pressure_change or urgent needs an answer there: `tests/test_demo_assistant.py` compares both on the demo's own patients, on visits after a signed one and on random charts (`CHARTS=` / `SEED=`). Nora Examplewood is the patient with a
  history made for it (`seedNora`), added once to a demo already opened today. Found by its reviewer and changed for the real EHR as well: `/listen` also reads the drugs the note's plan starts while no prescription is written yet ("stopped before: burning" vanished just when
  "Prescribe" was offered), but not when the plan says "not", "declined", "instead" anywhere (`_NOT_WANTED`). Tried and taken back: not comparing "Last pressure was 22 right eye." with today's measured pressure (the review asks "dictated 22, technician measured 28"). Whole known sentences only, and still about 100 of 220 dictations about TODAY's pressure went silent in review ("Last pressure was 22 right eye. Same today."): the needless question stays. `AskByPress` = questions to press for people without a microphone, "For the assistant" = a ready dictation that differs from her chart. No scans in the demo, so none are opened there. Known (older, any dictation): the click of a microphone being switched on once came out as "You can see the video." in front of real words. `e2e/demo_assistant.js`.
  Demo pages are always asked for again (`public/sw.js`; `e2e/demo_update.js`): GitHub Pages let the browser keep an old page for ten minutes after a new version.
  Visit assistant, catch me up (2026-12-25, no migration, `app/story.py`, `Story` in `Found.tsx`): SWITCHED OFF, same flag and choice (on in the demo). "Catch me up" shows the whole chart on one page, by eye and by day: numbers (first, highest, lowest, best, worst, last), problems, medicines with the days their directions began, treatments (the same one in a row is folded
  and counted), what came off and the reason written then, scans per eye. "What is still open?" shows unsigned visits, calls, scans, orders, referrals, return visits, bookings that are over without an outcome. IT ARRANGES ROWS AND CONCLUDES NOTHING, quotes no sentence of a note and names what is not in it. The page sends the server ONE of two fixed wordings (`Ask.ask`), however it was said;
  a new way of saying it goes into `SAME` (press.ts), into `STORY` / `STANDS` (ask.ts) only as a whole form that nobody dictates, and into `tests/story_wordings.json`, which both sides read. In a dictation it needs a pause behind "chart" at the start of a sentence ("Chart what is pending." is an order). What two reviews (27 faults) forced: a reason stands at its own line, directions have the
  day they began (a line that goes on with the same words is no change), an old system's line has no beginning here, tablets are listed once from the rows and named for the eye they were entered for, a drop without an eye says so, "OD" behind a doctor's name is no eye. `allPassed`: every question that was not answered is named, not only the last. A drug name the engine misheard in a
  question is offered as a button (`findNames`), never replaced. After a change compare random charts with a second account from the rows (`test_story.py`). Gaps: no eye can be asked for alone, today's numbers are not in it, spoken it only says "on the screen"; the fixes of the second review were tested, not read again. `tests/test_story.py`, `e2e/look_up_real.js`, `demo_assistant.js`.
  Visit assistant, reminders (2026-12-26, no migration, `lib/assistant/remind.ts`, `reminders` in `useAssistant.ts`): SWITCHED OFF, same flag and choice (on in the demo). "Remind me to check the angle again" (typed, or asked by a press) keeps the doctor's own words, below the dictation and in the signing window, until "Done" (also after signing, also when the assistant is turned off). They are not interpreted and not in the note;
  the server keeps them for the open visit ("Visit assistant, it goes with the doctor" below), so leaving asks only while one is not saved yet. A first version refused reminders for "another day" by their words and cut them at commas; its reviewer found it wrong both ways in most sentences. Now EVERY sentence with "remind me" is kept whole, except those that ask for the record (`ASKS`: "about the laser", "what the pressure was"); where the words name a time the
  answer says that nothing rings (`TIMED`, only a sentence more). While dictating, what may be a finding behind a comma stands in the reminder AND in the dictated text (`findingIn`): twice is seen, not at all is lost; every other sentence is what it would be without the reminder (`withReminders`, random texts whose split is known in `assistant_unit.mjs`). In a dictation "Chart, remind me to ..." stays in the text with a button. A reminder closes no
  open record and stops no scan that is loading (`ids` / `seq`). "Before she leaves, remind me to ..." is understood too. Two reviews, 25 faults, the worst one a finding said right after a reminder that went into the next question. Gap: a finding in words, without a value, run into it without a comma or a stop is only in the reminder. `leaving_real.js`.
  Visit assistant, notes for the next visit (2026-12-27, migration 059, `app/next_time.py`, `lib/assistant/next.ts`, `components/encounter/NextTime.tsx`): made only through the assistant (SWITCHED OFF, same flag and choice; on in the demo), SHOWN also with it off. "Remind me next visit to do gonioscopy", "Next time check the angle", "If the pressure is above 21 next time, add timolol", "Note for next time: ...",
  "Remember he is a steroid responder" is one ready line, "For the next visit: ...", one press. The words are kept word for word on the patient and stand on top of the next visit (doctor, technician's intake, old screen, chart) with day and name until "Done" or "Again next time". Never interpreted ("if" is shown, not judged), no due date, nobody's queue, at most 6 open, never aloud, never on the page for the patient, never sent to the AI.
  Signing, a cancelled visit, "Left" and a missed appointment do not end one; Done pressed at a visit that is then cancelled or left does not count. An allergy or disease in one counts in every drug check (`spoken`, also after Done while a visit is open that was open then), and Done makes the technician's reminder when the chart lacks it. It is part of the chart: `audit.CHART`, record copy (a lawyer or privacy officer must confirm that before real use), joining and separating.
  Rules three reviews (about 40 faults) forced: NOTHING DICTATED IS EVER TAKEN OUT because it was kept. Two versions removed the sentence "when it is surely only a note", the second with a closed grammar, and both times an order or finding of today went with it ("At the next visit repeat the field. Tell the technician to do it now."): do not bring that back; twice in the record costs a glance.
  A today's order or finding must not hide in a note: an order, "today", "meanwhile", a finding behind a comma or run into it refuses the note (`OTHER`, `SECOND`, `ALSO_NOW`, `RUN_ON`, `holdsFinding`: lists, so they miss some), therefore the line says "Only kept: nothing of it is ordered or noted today" unless EVERY word is a known look or repeat (`plain`, closed). Asked by a press, everything said beside a note, and a sentence about the next visit that is neither note nor question, stands in the dictated text (`asDictated`); typed, the page
  names what it did nothing with (`aside`). "Never mind" takes back the note alone, never what was said between. Wordings: `tests/next_time_wordings.json` (kept / other, read by `assistant_unit.mjs`). Gaps: about 1 ordinary wording in 9 is not understood ("Take the plug out next visit"); a kept sentence that was dictated may bring its ordinary question in the review; a reload before the press forgets the ready line; "ask whether he is allergic" counts as an allergy;
  the warnings about listed drugs when a visit is opened do not read notes; cancelling does not name them (they stay); never tried with a real voice. `tests/test_next_time.py` (random steps against a second count), `ehr/web/e2e/next_time_real.js`.
  Visit assistant, it goes with the doctor (2026-12-26, migration 058, `app/assistant_kept.py`, `app/ask_chart.py`, `lib/assistant/useKept.ts`, `components/encounter/AskChart.tsx`): SWITCHED OFF, same flag and choice (on in the demo). Reminders and "Seen" stood only on the page and were gone after leaving the visit. Now the server keeps them for the OPEN visit, for its own doctor alone, the words
  encrypted, never in a log; they are there again after leaving, a reload and on another computer (also with the assistant turned off: a promise still stands), and the doctor's lists say "2 reminders". Words go with "Done", at signing (named in the signing window first), at cancelling (named there too) and after 24 hours (worker, `assistant_kept_purge`). "Seen" holds the fact WITH its
  values: another value is news again. A save that gets no answer is sent again, and leaving asks only while a reminder is not saved. The same box ("Ask about Nora") stands on the doctor's chart, beside a waiting phone call and on a signed visit, only for doctors who have turned the assistant on; no button until something is typed. It is the visit's own code (`useAssistant` with a pretend
  visit, `encounter_id` null): never write a second set of answers. New answers must be true without a visit: nothing about "today" or "this visit" there (`HERE` in useAssistant.ts, `outside` in Found.tsx); unsigned visits are named and not counted. The patient's record is read, and logged, anew with every question; name and birthday stand in every answer; nothing old is left standing below a
  new question. While an answer is open beside a call the call list holds still. Two entries of null are not the same visit: `byEye` once hid every treatment typed in by hand there. After a change run `assistant_goes_real.js`, with `ASKS=<file, one question per line>` it asks each one in the visit and on the chart and compares. The review found 10 faults, so keep these:
  every answer outside a visit says which visit is not signed and therefore not in it; the number a fact stands for belongs in its id (`listen._of_an_eye`, `said_risks.names_of`, `before_leaving._scan`), or "Seen" hides the next, worse one, but only the compared value itself (not "0.4, notch at 7 o'clock", not "No COPD." behind asthma), or it comes back for nothing; a visit closed in another window is said, never taken for "saved"; the same reminder asked again replaces the old one (it may be done elsewhere).
  The old visit screen shows the reminders and names them beside its sign button, nothing else of the assistant. Equal words asked for in two windows at once become one (`useKept.look`). The box never takes the cursor when a page opens (J and K are shortcuts). The short line on top (`short_answer.py`) adds "Today: ..." only in a visit (`todaysLine`). Gaps: "Done" pressed without a connection and the page left: the reminder is there again; no voice outside a visit; no phone calls in the demo; a reminder cannot be made outside a visit, and an instruction ("order an OCT") says there that nothing was ordered. `tests/test_assistant_kept.py`, `tests/test_demo_assistant.py`.
  Visit assistant, who the patient is (2026-12-25, no migration, `app/who.py`, `who` in `Found.tsx`): SWITCHED OFF, same flag and choice (on in the demo). "How old is she?", "Who saw her last?", "Does she need an interpreter?", "Who is her primary care doctor?", "Is she insured?" show one card with the asked line first. Each line is what registration, the front desk's check or a signed visit
  wrote; what nobody wrote is "not on file" or "nobody asked", an insurance check of another plan or member number counts for nothing. Whole known wordings only (`WORDINGS`): "How long has she been on latanoprost?" is another question. Patient row, checks and doctors' names are read, and logged, only when that was asked. `tests/test_who.py`.
  Visit assistant, one with the dictation (2026-12-26, no migration, `components/encounter/Assistant.tsx`, `Dictation.tsx` `panel`, `.askrow` in encounter.css; andrew: "they should be one thing", earlier "too closed off and smushed to the side"): one button ("Start") turns it on AND opens the one microphone. Then ONE line stands across the page and stays there while it is scrolled:
  the box to ask in, a menu, Start / Stop. Below it, in this order: the dictated words, what differs from the chart (`Differs`), and then the panel with answers and records (`ask-drop`) over the page. That order is a rule: a warning must never lie under an answer while its "Seen" can be pressed, and the dock at the bottom shows no second microphone while the line is there. A press within 450 ms of the last one on these buttons is a
  double click and does nothing (`once`). The panel closes when the page takes the cursor to something under it, and at the first letter typed into a field it covers; ONE Close or Escape puts it away. In a low window it stands in the page, the line stays. Turned off (the old look: the dictation by itself), "Asked before" and the reminders stay. Scripts: `assistant(page, mode)` turns it on and closes the microphone again, `micOff`, `assistantOpen` (`e2e/visit.js`).
  Fewer buttons (2026-12-26, no migration, `components/encounter/Menu.tsx`; andrew: "There's too many buttons make it more simple and modern"): the visit page shows only the next step; what is needed rarely stands behind one small button with three dots, one per place: `assistant-menu` (read aloud, ask one question by voice, turn off), `visit-menu` beside the patient's name (full chart, save and leave,
  cancel this visit, old screen), `exam-menu` (every exam field, the words it came from). With an answer open the page had 27 buttons, now 7. A new button on that page goes into one of these menus unless it is the next step of most visits. The questions to press come only with a press on the ask box; "Review & sign" is hidden while something is open, "Go to first" stands there instead (one button at a time in the bar);
  "Make the note again" shows only once the cursor was in the dictated words; codes the assessment does not name stand behind "n more codes". NEVER in a menu or behind a press: a warning, a difference from the chart, an open question, Stop. A menu open = no single-key shortcuts (`[data-menu]` in `lib/keys.ts`). Browser scripts: `inMenu(page, menu, item)`, `menuItems(page, menu)` in `e2e/visit.js`; a script that waits for
  "Review & sign" while it is blocked uses `state: 'attached'`. Rules its reviewer forced: nothing below a text box may move when the cursor leaves it (`.went`: the dictated words keep the size they had, else the press that left the box hits nothing); a button that goes away with its press hands the cursor on (else the next letter is a shortcut, K = another
  patient); an open microphone is said in the line itself with "Never mind" (`.hearnow`), also when the panel is out of sight; answers read aloud show a loudspeaker in the line; Enter held down presses nothing in a menu (`noRepeat`); "Seen" and "Done" are words, a tick beside "On file: penicillin" would read as "correct". Never look for a menu's item by its id from outside: it exists only while
  the menu is open ("Write it yourself" did nothing for that reason: `OPEN_EXAM` in Note.tsx).
  The engine hears the same recording differently from run to run ("Charque close", "When did she stop Timilaw?" 1 time in 5): a spoken test that fails once names a mishearing to teach (`WAKE`, `meant` in ask.ts), or a press the page offers (`meant` in Found.tsx).
  Asked in the middle of dictating WITHOUT "chart" (`plainly` in ask.ts, only with the assistant on): "What was her last pressure in the right eye?" at the end of a passage is answered and not written. A doctor asks the patient and the family the same way, so EVERY word must be one of the known ones (`SMALL`, `THINGS`, drug names, one slip in a long drug name) and one of them a thing of the record: the first version listed words that speak against it and took 95 of 158 questions meant for the
  patient, now 12, which could be meant either way ("When did she stop the drops?"). For those: if the next passage, with nothing dictated in between, is as a WHOLE a bare reply ("About a month ago.": `replied`; "No edema." is a finding), question and reply both go into the text and the page says so. "Soon behind a question" is counted from when words were SAID (`began`), never from when they were understood: on a slow machine the reply stood there without its question. When unsure it stays in the text. A reviewer found 13 faults and no lost word; the fixes were tested (sentences, browser), not read again. Gaps: "Is she diabetic?", "Is she
  allergic to anything?", "Remind me ..." and other free wordings still need "chart", or typing or a press (key A); a reply in unusual words stays without its question ("Only the right one."), the question is under "Asked before"; never tried with a real voice, room or iPad. `assistant_unit.mjs`, `ask_voice_real.js`, `demo_assistant.js`.
  Visit assistant, the answer first (2026-12-26, no migration, `app/short_answer.py`, `short` in `look_up.search`, top of `Found.tsx`): SWITCHED OFF, same flag and choice (on in the demo). A free question got everything that holds its words (often 300 to 800 words); now one line of at most about 25 words stands on top ("Brimonidine 0.2%, both eyes, stopped
  Nov 16, 2024: “red itchy eyes”.") and the entries wait behind "Show where this stands", closed. Of 62 ordinary questions of a doctor 7 had such a line before, now 54. THE LINE ONLY COUNTS AND QUOTES ROWS: never "better", "worked", "due" or "never had". One family of questions = one function in `FAMILIES`, and it takes a question only when EVERY other
  word is known (`_Q.only`, `_ASK`); one unknown word, two drugs, a limit nobody applied (`dropped`) = no line, and the page is as it was, unfolded. A new wording needs its words there and a line in `tests/test_short_answer.py`; never make `only` looser. Rules: when two treatments may be meant, both or none; a number or word from a corrected note never without the
  correction in full (`_fixed`: too long = no line; so every family must put the visits it used into `c.used` or `c.note`); vision with and without correction never in one row; today's unsigned numbers come from the page (`todaysLine`) and are named as such; a chart that may hold two people (`unsure`) gets no line. The label check of a prescription and what no entry holds stay
  unfolded. "Pressure history" begins with the last four measured visits (`lately` in `overTime.ts`, the same rules as `_numbers`). "The short version" = at most five lines over the one-page record. Aloud only numbers, eyes, dates and neutral words (`say`, clips); all else is "on the screen". A fault inside costs the line, never the entries.
  Two separate reviewers (about 1,650 fresh questions, 500 random charts, 46 faults) walked past it wherever a line read like the whole truth: "ever" / "always" over the last four visits, "the last injection" that was only the last one of that drug, a treatment that stands only in a note (`_elsewhere`: then no count), a finding that came back under another word (the newest exam is always quoted
  beside the end of one), a drop entered without an eye taken for a treatment, "No entry holds ..." for a part of a name (heart failure, CHF), two drugs that share an ingredient (Advair, Flonase). What cannot be placed in the row costs the line. After any change compare random charts with a second count (`gen.py` in `/mnt/project-files/ehr/answer_first_c201_2026-12-26/`).
  Browser scripts open the fold with `unfold(page)` (`e2e/visit.js`). Gaps: an unknown wording gets no line; "any high pressures" shows the last four visits; the fixes of the second review were tested, not read by a third; anything that needs meaning ("can we extend?") gets the days, not an opinion; not on the old visit screen. `e2e/look_up_real.js`, `demo_assistant.js`, `over_time_unit.mjs`.
  Visit assistant, say it and it is ready (2026-12-26, no migration, `lib/assistant/doing.ts`, `components/encounter/Ready.tsx`, `prepare` / `accept` in `useAssistant.ts`; the server part, `app/order_eye.py`, `deid._ADDRESSED`, `plan_lines.TOLD`, works for every dictation): SWITCHED OFF, same flag and choice (on in the demo).
  "Order an OCT of the nerve, both eyes", "refill latanoprost", "see him back in 7 weeks", "letter to his PCP", "tell the front desk ..." (typed, by a press, or behind "Chart," while dictating) stand as ONE ready line with "Add to the note"; the press puts exactly those words into the dictated text, or, once there is a note, goes the way of "Add to the note" (additions.py). NOTHING
  HAPPENS WITHOUT THAT PRESS, there is no second way to file anything, and it never signs, sends, bills or stops a drug. No eye said = Right / Left / Both first. Dictated instructions stay in the text all the time, only without the word "Chart"; the line merely asks the eye. What it cannot do ("translate the plan") is said in one line. An open line holds "Review & sign" and the note that makes itself. Rules six reviews (about 85 faults) forced: whole known openings only, everything else is what it was before (`ask.ts`);
  whatever is said with an instruction stays with it ("Order an OCT. Actually, cancel that."), behind several it joins them into one line, only questions are taken out; words that ask for the record ("refer to retina status", "refill latanoprost expired") are no instruction, but a reason that tells of earlier is ("refer to retina, she had a tear last year"): `PAST` reads only the words before the reason. A visit FOR a procedure ("in 4 weeks for Eylea") is never rewritten to "Return in ...".
  The eye of an order in words ("both eyes") counts on the server only when EVERY word of the request is known, it asks for one thing (an operation or a laser always asks), NOTHING else in the whole dictation speaks of an eye or a side in another way (`_EYEISH`: "L eye", "O.S.", "both", "the eyes reversed"; measured numbers and plain findings excepted), and every sentence behind it is of a known harmless kind. Else the review asks,
  as before. Every list of ways to take an eye back was walked past ("Nope, left eye.", "He wants the left done first.", "Image both.", "macular hole O.S."): do not bring that back, add harmless words instead. Of 40 ordinary visits 31 get their eye; of about 400 dictations with another or a doubtful eye a handful of rare wordings ("The consent form says something different.") still do. An order for the eye that the assessment does not name asks too. "In 7 weeks with Dr. Kim" is no street (`deid`). `tests/test_told_the_assistant.py`, `assistant_unit.mjs`, `ehr/web/e2e/doing_real.js`.
  Gaps: "Not for today." or "If worse." in a sentence of its own in front of an order is not noticed (older); free wordings ("give her erythromycin", "set her up for SLT", weekdays) stay in the text; an eye said in a later passage behind a dictated instruction is not joined to it; an eye that was pressed can be asked again when the order holds unusual words; "Order an OCT right eye?" with a question mark swallows the next sentence in the offline note maker (older); not on the old visit screen; never tried with a real voice.
  Visit assistant, one press finishes it (2026-12-26, no migration, `app/told.py`, `POST /encounters/{id}/told`, `told` of `/process`, the working copy and `/sign`): SWITCHED OFF, same flag and choice (on in the demo). A pressed instruction came back as a question in 20 of 31 cases, now 26 of 31 are finished before and after the note. The ready line says exactly the ROW it files ("Prescribe timolol, right eye: twice a day",
  "Task for the front desk: call his daughter"), the press files that row as entered by the physician, and nobody asks who dictated it. `rows(sentence)` on the server alone makes it, never the page. ITS GRAMMAR IS CLOSED: every word of the sentence must be known (`_REASON`, `_SIG`, `_SERVICE`, `_THING`, ICD-10 words minus `_NO_DISEASE`), else no row and the words go the old way, which costs one question. To allow a wording
  add words, never relax that (three reviewers, about 1,900 instructions, found 25 kinds of faults in looser versions: a second instruction swallowed, "100 mg od" as the right eye, "Dr. Smith, OD", "refer to retina completed", a drug hidden in a word to the staff). Before a note the sentence stands in the text and the page sends it as `told`; `take` cuts it out only if nothing said BEHIND it may change it
  (`against`): directly behind, only surely harmless sentences count; once a topic of its own was begun, a sentence with a subject of its own that does not speak of the pressed thing (`_speaks`) and holds no condition or preference (`_BINDS`) does. When in doubt it opens, so an instruction pressed before the whole exam is dictated stays finished in about half of ordinary visits. `place` = new | there | unsure: like something in the note = the old way, never
  twice; `said_before`: a wish about the same thing dictated earlier always opens it, because the pressed row would answer for it ("Plan: cataract surgery right eye.", then the left eye is pressed: 99 of 109 such wishes went silent for the third reviewer, now 10). Pressed behind an ordinary dictation it stays finished in 31 to 37 of 38 visits (operations 25). Known: a remark far behind it that names neither the thing nor a known objection ("The macula was normal on the one from January.") does not open it. A row changed by hand is no pressed row any more. What a pressed sentence says ("tell the desk she has asthma") counts in EVERY drug check and allergy reminder: read `told.said(masked, ...)`, not the transcript, in a new check. A pressed eye against the assessment's still asks (`other_eye`). The note made again puts
  the sentences back (`again`), except what was taken out. After a change compare `rows` old against new on `/mnt/project-files/ehr/one_press_c212_2026-12-26/`. Old way on purpose: stop, switch, change, taper, refill, a drug that is on the list already. Gaps: a reload before the note forgets which sentences were pressed (they are asked about then); a letter does not list the pressed orders; "Return in 7 weeks" pressed before a dictated return visit; two different steroids are both
  filed; rare wordings go the old way; not on the old visit screen's own buttons; never tried with a real voice. `tests/test_told.py`, `ehr/web/e2e/doing_real.js`, `assistant_unit.mjs`.
  Visit assistant, my own plans (2026-12-27, migration 060, `app/own_plans.py` = what may be kept and what is filed, `app/own_plan_routes.py`, `lib/assistant/ownPlans.ts` = which words mean a plan, `useOwnPlans.ts`, `components/encounter/MyPlans.tsx`): SWITCHED OFF, same flag and choice (on in the demo). "Save this plan as my dry eye plan" on a finished note shows its rows
  (prescriptions, orders, return visit, plan sentences) as they would be kept; at another visit "my dry eye plan, both eyes" shows them on one card and ONE press files the ticked ones as the physician's own entries, the way of told.py (`token`: the row travels in `told`, made by the server alone). Nothing exists until a doctor saves one; it is per doctor, never offered by itself, never chosen from a
  diagnosis. Never in a plan: an eye (asked once at use), treatments, refills, billing codes, a patient. NO LIST OF PERSONAL WORDS IS COMPLETE ("Peggy puts them in", "at the bakery"), so a sentence is ticked for keeping only when EVERY word of it is known general advice AND it says what to do (`_ADVICE`, `_ADVISES`): add words, never relax that. At use a row is not offered when the note holds it, the drug is on the medication list or a
  label rules it out; it is shown UNTICKED when something said today is about the same thing (`heard`), and what is not surely about something else (`_elsewhere`) stands beside the card. Said after the press, it is ONE blocking question before signing (`contradicted`; the token carries marks of the sentences that stood on the card, so nothing is asked twice).
  Four reviewers (about 1,500 sentences). What they forced: a line below "Do not:", "Hold" or "Left eye:" keeps that heading (`_lines`), and a sentence is cut at its commas only when each part has directions of its own (`_parts`); else "contact lens wear" was saved as advice. While dictating only "Chart" plus a whole wording with an exactly saved name counts, and "normal glaucoma workup" is a finding; asked by a press while
  dictating, words that may be a finding stay in the text and never go into a name (`sure`). An eye in front of a finding ("my dry eye plan, left eye. Corneal ulcer.") stays in the text and is chosen on the card. Two windows saving one name at once wait for each other (`_taken`). `tests/own_plans_sentences.json`: its `missed`, `third_ticked` and `third_silent` lists may only shrink.
  Gaps: only at an open visit; it saves words, not presses; about 1 remark in 7 that speaks against a line leaves it ticked and only stands beside the card; an ordinary remark after the press may cost one question; a finding in the OTHER eye said after the press is asked about only when the assessment names that eye; advice with a length ("compresses for two weeks") may be booked as a visit when the plan's own return visit was
  unticked; a made-up `told` entry is not checked against the saved plan (it still goes through every review and drug check); doses, kidney values, children and breast feeding are not checked; not on the old visit screen; never tried with a real voice or the real AI. `tests/test_own_plans.py`, `ehr/web/e2e/own_plans_real.js`, `assistant_unit.mjs`.
  Visit assistant, correct the finished note (2026-12-27, no migration, `app/corrections.py`, `POST /encounters/{id}/correct`, `lib/encounter/useCorrections.ts`, `components/encounter/Corrections.tsx`, `lib/assistant/note.ts`): "Cancel the OCT.", "Return in 3 months instead.", said after the note was made, changed nothing, and the first one even added an OCT code. Now a WHOLE known correction is one row with before and after and the plan's own sentence that says the old
  value; one press makes exactly that change, "Undo" stands until the next one. Dictated it works with the assistant off, typed or asked by a press with it on. The route stores nothing; the press edits the working copy like a hand edit, so the drug check, the review and every open question run again. NOTHING CHANGES WITHOUT THE PRESS, a row nobody pressed holds nothing back, two entries that fit are two rows and none is marked.
  One unknown word = no row, the words go the old way: to understand more add a whole form, never relax that. It changes the NOTE alone, never the chart's lists: "stop timolol" is an instruction, not "take it out". Words that take something back (`scribe_review.TAKES_OUT`) never bring a code or a prescription into a draft, assistant or not. "What did I order today?", "Did I say anything about the left macula?" are answered from today's note
  first (`ofNote`, `fromNote`; it quotes the note, and what is still a question is said beside it), the record below; the search never opens with "No entry holds ..." when today's words hold them. What two reviews (31 faults, no wrong change in 16,000 generated corrections) forced:
  an order that names several places or blood tests is taken out only by its general name or when ALL of them are named (`_parts_of`); a stage is changed only when every word beside it is known (`_STAGE_WORDS`: "mild discomfort with drops" is no stage) and moves the code of that one eye alone (a code for both eyes stays, and the row says so); "1.5 months" is never half replaced; what the assessment, the plan or the follow-up still says is told in the row;
  a press answers only the question about its own line (`answered.ts`: two sentences or the other eye = it stays open), and "Undo" takes back only the answers the press gave; "No visual field, just the OCT." files no code and asks about the OCT (`JUST_THAT`); "Do not get the eye wet." is advice, no cancelled test. Never tell the physician that something was not SAID: "these words stand nowhere", and the plan's sentences that are on none of the lists stand beside the list. Gaps: two things in one sentence, one eye out of a both-eyes order, "it", pressures, "Add ...", "Change timolol to ...", "Cancel the follow-up", a correction mixed with new findings; not on the old visit screen; never tried with a real voice or the real AI. `tests/test_corrections.py`, `e2e/correct_note_real.js`.
  Visit assistant, told a fact about the patient (2026-12-27, no migration, `app/told_facts.py`, `POST /encounters/{id}/fact`, `lib/assistant/facts.ts` = which words are a fact, `useFacts.ts`, `components/encounter/Told.tsx`; the drug check's reading is `said_risks.py` and works for every dictation): SWITCHED OFF, same flag and choice (on in the demo). "He is allergic to brimonidine" told to the assistant was answered with a search and warned nobody. Now a statement
  is never a mere search. What `said_risks` reads as an allergy or a disease goes AT ONCE where every drug check reads it (before a note into the dictated text, with a note into its `told` sentences), without any press, and signing makes the technician's reminder if the chart lacks it. Only the allergy or problem LIST needs a press ("Enter: Sulfa (hives)"), and `rows` offers one only when every word of the sentence is known; "Undo" takes the entry off again with a reason. "Target 18" opens the box
  for the target, empty: the number is never filled in, not on a button either. Everything else (another doctor's drops, surgery elsewhere) is one ready line, "Add to the note". A chart two people may share gets no entry, the words count all the same.
  Five reviewers (about 5,900 sentences, 73 faults). What they forced: COUNTING MAY BE GENEROUS, AN ENTRY NEVER: a doubt, a question, a relative or a sentence that corrects it leaves the words in the checks or in the text, but offers no row. A sentence behind the fact belongs to it until it surely is something else ("Allergic to sulfa. Sorry, penicillin."), also when an instruction follows (`beside`). A question without a question mark ("Has asthma been ruled out") is asked only in
  one of a few closed forms, everything else is told, because a finding or a correction ("Has a corneal ulcer.", "Was penicillin, sorry.") taken for a question would leave the text (`OPENS` in facts.ts, `_OPENS` in told_facts.py: the same rule, change both; `asks` / `tells` in the wordings). "New allergy, X": X is the culprit unless it is given FOR allergies (`_TREATS`; a new antihistamine or steroid brand goes there, a test compares the steroids with drug_labels.py). A list goes on behind ";" or "." only while EVERY word of the next part belongs to an allergy list (`_joined`, `_list_part`): one unknown item between two ";" is passed over ("Demerol"), brackets may hold any reaction but no schedule (`_GIVEN`), and behind "." a bare name counts only from the short `_ON_LISTS`: "Allergic to penicillin. Doxycycline." is the treatment. Consent talk ("reactions to latanoprost discussed") is no allergy (`_IN_GENERAL`). `said_risks.py` speaks for EVERY dictation: after each change compare its answers with the version BEFORE your work, not only with your last commit (three rounds of fixes each lost warnings that way).
  Whatever stands beside a fact must stay offered: findings and orders said with it get a line of their own once there is a note. After any change run random texts for lost words (`fuzz2.mjs`) and old against new on the reviewers' sentences: `/mnt/project-files/ehr/told_facts_c241_2026-12-27/`. Gaps: "Add an allergy for X"; a reaction typed behind the words in the text closes the line (the words still count); "Allergies: penicillin. Keflex." reads the first only; "Do not give sulfa, she is allergic." (older); "Target 15 OU" opens the right
  eye's box; no "Take back" once a note was made from the words; the last fixes were tested and compared (37,600 sentences, no warning lost), not read by a sixth reviewer; not on the old visit screen; never tried with a real voice or the real AI. `tests/test_told_facts.py`, `tests/told_facts_wordings.json`, `ehr/web/e2e/told_facts_real.js`, `assistant_unit.mjs`.
  What the patient really takes (2026-12-28, migration 062, `app/told_meds.py` = the reading, pure; `app/told_meds_routes.py`, `coding_data/medicine_names.txt`; `web/lib/encounter/useTakes.ts`, `components/encounter/Takes.tsx`, `components/UseWords.tsx`): works in EVERY visit, assistant on or off. "He stopped latanoprost himself two months ago because it burned. He takes tamsulosin." changed nothing:
  the list went on saying latanoprost and no check knew the tamsulosin. Now one quiet box below the dictated words has a row for each difference from the medication list, in the patient's words: "Put on the list" (a drop asks the eye), "Keep it, not used now" (the words and their day stand on the line, `medications.use_*`, on every screen and paper that shows it, until a later visit says otherwise; the pharmacy is told nothing), "Take off the list", "Write it on the line", "Used again", with Undo.
  NOTHING REACHES OR LEAVES THE LIST WITHOUT ITS PRESS, and the box holds nothing up. What nobody pressed is ONE technician task at signing ("Check the medication list with the patient", `at_signing`); it closes itself only when the list says ALL of it (`fits`, `met`), and opens again after an Undo. What he says he takes counts in every drug check at once, pressed or not (`taken`, "said today: he takes it"), also at later visits while the task is open; "He no longer takes it" ends that. Cataract surgery planned and
  tamsulosin or another alpha blocker listed or said, now or earlier: one quiet line (`drug_check._floppy_iris`). What the PLAN starts, stops or changes stays with the signing window's questions (med_list.py), and "Take off the list" is offered only when every sentence of the plan is surely about something else (`_surely_elsewhere`).
  Rules four separate reviewers forced (about 3,000 sentences, 60 kinds of faults): the grammar is CLOSED: the medicine is found first and every other word of the sentence must belong to a form; one unknown word = the sentence is only quoted ("named"), without a button. To understand more add words or a whole form, never let an unknown word pass. A relative's medicines, "if", questions, "used to", orders are no row; whatever stands behind a statement may take it back
  ("Sorry, timolol.", also far behind), then both are quoted in one line; an ordinary sign behind it ("No retinopathy.") does not. BUT SILENCE IS A FAULT TOO: a sentence that plainly says "takes X" and is not understood is quoted and counted (`_HOLDS_IT`). The dictation and the sentences pressed in the assistant stay apart (`told.said` returns a `Said` that knows where the dictation ends): joined, a pressed "He takes tamsulosin." read as a part of the plan and vanished. A medicine that cannot be placed on ONE line is named,
  not chosen; a chart two people may share gets no buttons. BEFORE REAL USE an eye doctor must read the wording of the box and the line about the floppy iris. After any change: `tests/told_meds_reviewed.json` = 2,700 sentences and visits of the reviewers with the answers a person accepted (read each changed one by eye before changing the file), `test_told_meds_flow.py`, and speed (it runs at every pause of the dictation).
  A button for a stop needs that EVERY later sentence of the talk is surely about something else (`_settled`, `_elsewhere`): "Per his wife it was timolol.", "Changed to Eliquis in the summer.", ten sentences on, turn it into a quote. Which medicines of one sentence he still takes is worked out from left to right (`_counts`: "changed from warfarin to Eliquis" counts Eliquis alone). Typed lists (numbered, bulleted, one per line, "|") are read under their heading.
  A misspelled medicine ("He stopped latanaprost.") is quoted with the name that was surely meant (`spelling.meant`), never a button. While "Is this the right chart?" is open the box waits, and `wrong_chart._entered` (kind `use`) names the words written on a line when dictation moves to another patient. "Steroids for iritis" are the drops on the list, unless said for the other eye. Gaps: a misspelled name that is not in the allergy vocabulary; visits dictated without any punctuation, "He misses maybe two doses a week", "She is on the pill", "redness relief drops", "Lupus since 2010, Plaquenil 400 mg daily" (no "takes"), "Takes 200 mg twice a day." behind a reason that names the medicine are not noticed; the last reviewer's fixes were compared and read by eye, not reviewed again; "He forgets the latanoprost" is shown but makes no task; a line once stopped and reloaded has no Undo; recorded conversations and the old visit screen have no box (the task is made all the same); after separating two joined charts the older words of a line are only named in a task; never tried with a real voice or the real AI. `tests/test_told_meds.py`, `ehr/web/e2e/takes_real.js`.
  Misspelled allergies, and what was said today in every answer (2026-12-28, no migration, `app/spelling.py`, `coding_data/other_drugs.txt`, `said_risks.py`, `cds.py`, `may_have.py`, `lib/assistant/facts.ts` `takesBack` / `aboutIt`; the reading works for EVERY dictation, call, note for the next visit and the allergy list, assistant on or off): "allergic to brimonadine" warned on the list and not when it was said (10 of 73 misspellings); now 77 of 77, both ways.
  EVERY NAME THAT MAY BE MEANT COUNTS until somebody says which, the line shows the word as it was written ("Allergy: brimonidine (written brimonadine)", an unsure one ", please check"), and an ENTRY of an unsure name needs the press of one name (two real drugs that differ by a letter are never chosen between). An allergy nobody can read ("flubbox", "some antibiotic", a chart entry too) is one quiet line beside a prescription: silence must not look like "checked". NO WORD IS EVER RESPELLED WHEN IT IS A WORD: a new real medicine goes into
  other_drugs.txt AND `web/lib/speech/other.ts` (a test compares them), a thing people are allergic to into `THINGS`, a known slip into `RIGHT`; never loosen `meant`. Misspelled diseases and "allergic" itself: closed lists (`_ILL`, `_ALLERGIC`). `drug_labels.RELATED` = real medicines of a family that are not in our table (Bystolic, etodolac): they count like the family; the listed drug itself, or its other name (`GENERIC`), is always a stop. "Can he take X?", "which drops are left?", "what is he allergic to?" and the injection sheet also compare with
  today's words and say so; never outside a visit (`ask_chart.py`). A told fact is taken back by a WHOLE known sentence about the same thing ("Sorry, he has no asthma"); told together with something else, dictated, or entered: the page says what to press; words never take anything off a list of the chart, they show the entry with its button. "Take timolol off the list" and "he has no timolol" are about the bottle.
  Lists one below the other or numbered are read (`_in_a_row`): the heading must open its line or sentence ("Seasonal allergies:", "Plan for allergies:" stand over treatments; "- allergies" without a colon is one of the patient's diseases), an item that denies itself ("sulfa - no", "no latex allergy") is left out alone, "meds: ..." ends the list. Four reviews (about 12,000 inputs) found their worst faults in the fixes of the review before: compare every change with the version BEFORE the work on `/mnt/project-files/ehr/misspelled_c252_2026-12-28/` (44,394 sentences, `cmp.py`, `diff.py`).
  Gaps: "Intolerant to brimonidine; dorzolamide; timolol." reads the first only; "Allergies: glaucoma drops, penicillin" drops the vague part without a line; meropenem beside penicillins and articaine beside lidocaine are silent; "He is not asthmatic", "not allergic to penicillin" after "penicilin" are not understood as taking back (the fact stays, press the button); rare misspelled diseases; the last fixes were compared, not read by another reviewer; not on the old visit screen; never tried with a real voice or the real AI. `tests/test_spelling.py`, `assistant_unit.mjs`, `told_facts_real.js`.
  Visit assistant, answer the note's questions in words (2026-12-28, no migration, `lib/assistant/answers.ts` = the rules, pure, `lib/assistant/useAnswers.ts` = reads the cards off the page and presses, `components/encounter/AskedLine.tsx`): SWITCHED OFF, same flag and choice (on in the demo). "What is still open?" / "next question" marks the first open question; "both eyes", "done today, right eye",
  "leave it out", "prescribe it" answer it, "Undo" stands beside what was done, and the next one is asked. AN ANSWER PRESSES THE BUTTONS THAT STAND ON THE CARD, there is no second way to file anything: a word that surely means no button, or two of them, presses nothing ("Please press one"). Never by words: a warning about a drug or allergy, a choice the button would have to make (which diagnosis), the signature.
  Dictated, an answer counts only as the FIRST passage behind a question, begun within 15 s (`WAITS`; the line then says "type"), as a whole wording that says "eye", OD, OS or OU; no "yes", no bare "right" or "3 months" (said to the patient, or a finding); a dictated eye never prescribes by itself. Who goes on dictating behind it ("Right eye." "Lids clear.") was dictating: the answer is taken back and both stand
  in the text in their order. EVERY DICTATED WORD IS EITHER ON THE PAGE AS AN ANSWER ("Put ... in the text") OR IN THE TEXT. What three reviewers (about 35 faults; none pressed the wrong eye or drug) forced: what is undone is only what the answer itself did (`Heard.chose`, `form`: typed directions and an eye chosen by hand stay); the time of a passage counts from its first word, not from the silence before it; `awaits` = with the microphone
  left on an answer is taken after 0.9 s, else a short one was never heard; "Undo" pressed while saving waits and is then done (`stop`); "that's right" and "okay, right" are no eye; "add it" on the claim card is not "put it in the exam"; "timolol" is not "Dorzolamide-timolol". New wordings go into `ACTS` / `EYE` as whole forms, with a line in `e2e/answers_unit.mjs` (random cards and answers: never a button whose
  words were not said, never the other eye). Gaps: warnings and diagnoses need a press; one form with two drugs too; lines an answer has filed lose the eyes chosen by hand when it is undone (asked again); not on the old visit screen; the third review's fixes were tested, not read again; never tried with a real voice. `e2e/answers_unit.mjs`, `answers_real.js`.
  Visit assistant, ask about the clinic (2026-12-26, no migration, `web/lib/assistant/clinic.ts`, `components/encounter/Clinic.tsx`): SWITCHED OFF, same flag and choice (on in the demo). "Who is next?", "Which patients missed their injection?", "is there an opening next Tuesday?" were searched in the OPEN patient's record; now they are answered from the lists the EHR has anyway (Today, Tasks, schedule,
  calls, unread scans), worked out in the browser with the page's own calls: no new route, so nobody sees more than their role may, and every look is logged as that list. On Today the same box stands alone. ONLY THE COUNT IS SAID; the names of other patients stand behind one more press, are never read aloud and never on the page for the patient. It counts rows and names no "worst"; what a list
  leaves out is said below it. Whole known wordings only (`FORMS`; `ALONE` = only on Today; `HERS` = short ones that belong to the open record there, "Who called?"): a question about the PATIENT sent to the clinic is the worse fault, so when unsure it stays with the patient; `MANY` = surely about several patients, but no list of ours: said in one line. Only "next patient", "open ..." and "back to ..."
  TYPED go there by themselves, through `leaveTo`, and only if nothing was pressed or typed since (`untouched`); "show ..." and "Try again" never leave a patient. Rules two reviews (36 faults, no name shown too early) forced: "today" is the clinic's day; a visit begun without the front desk's check-in is not a second patient and not missed (`waited`, `visit_begun` on `GET /appointments`, the same rule as `check_in`);
  the visit on the screen is named or counted, never silently left out; a booking for the OTHER eye, or one that only talks about the drug, does not make up for a missed injection (`namesShot`, `eyesOf`: "Eylea on hold", "injection" as redness); a booking cancelled long before its day is not missed. "Injection" = the visit that ordered the return gave one (`injected`, clinical roles only) or its words name one.
  After a change run `e2e/ask_clinic_unit.mjs` in three time zones (`TZ=`; 400 random clinic days against a second count, `SEED=`). Gaps: "Chart, who is next?" inside a dictation needs one press; an unknown wording is not understood; the sidebar shows today's names anyway; not on the old visit screen; no calls or scans in the demo. `e2e/ask_clinic_real.js`, `tests/test_ask_clinic.py`.
  Visit assistant, ask about all patients (2026-12-28, no migration, `app/ask_all.py`, route `GET /ask-all`, `web/lib/assistant/allPatients.ts`; answers in `Clinic.tsx`): SWITCHED OFF, same flag and choice (on in the demo). "Who is above their target pressure?", "Which diabetics have not been dilated in a year?", "Who is on Plaquenil and had no OCT this year?" were searched in the OPEN patient's record (16 of 24 fresh questions). Now a closed set of conditions
  (`Ask`: problem, drug, allergy, target, above, given / of, seen, untested, away, unbooked, referrals, planned, when, count; they combine with AND) is counted over the rows of all charts. Today and every visit; providers only; "yours" = with a visit that YOU signed, the others stand behind. The count first, with how it was counted and what it cannot see; names behind one more press, at most 200, each with the row that put it there. Never aloud, never on the page for the patient, never "due", "overdue" or "should".
  Every shown name is an audited look (`audit.LISTS`). THREE GROUPS, never two: counted; "not counted, please look" (a doubtful line, with its own words: "?", "ruled out", "stopped 2023", "declined", two people on one chart); not in it. When unsure a line goes into the second group, it is never left out in silence and never counted. A word that is read there (`_OFF`, `_OVER`, `_NOT_SURE`, `_ABOUT_IT`, `_NOT_LOOKED`) may only move a line from counted to "please look".
  A QUESTION ABOUT SEVERAL PATIENTS IS NEVER ANSWERED FROM ONE RECORD: what `SEVERAL` / `MANY` in clinic.ts recognise and no list answers gets "no list of the clinic". The other way round, a question about THIS patient that is sent to the clinic, is worse when it is counted (`STAFF`, `AROUND`, `HERS` keep it with the patient). Every word of a counted question must be known; one more word and nothing is counted. `tests/ask_all_wordings.json` (asked / none) and `ask_all_sentences.json` (3,100 sentences of the reviewers) are read by
  `ask_clinic_unit.mjs`; `unclear` and `told_no_list` may only shrink. Three separate reviewers (3,145 questions, awkward clinics). What they forced: the newest SIGNED pressure per eye, a newer unsigned one above the limit is named apart; an order counts as done only when the very same procedure followed on a later day in that eye, an order without an eye never; "on Eylea" also means injections of the last year, but an eye that got another drug since is named apart; "penicillin" means the family, another drug of a family is named apart;
  "patient declines dilation" in a box is no exam; a closed order is named with its words; joined charts count once. Every list has a fixed order (ties by id), or the demo and the server differ. After any change: `test_ask_all.py` compares each question with a second count over 400 random clinics (`SEED=`, `CLINICS=`), 10,000 patients answer in about half a second. BEFORE REAL USE an eye doctor should say which of these questions help and check the lists of diseases and tests.
  Gaps: what stands only in the words of a note is not seen; targets count only where somebody typed one; no comparison ("whose pressure rose"), no children, no blood values; rare short forms ("GS", "cat OU", "DR") are in no group; of 806 fresh questions of the third reviewer 474 were told that there is no such list (some rightly); "in the left eye only" is not understood; the fixes of the third review were tested, not read by a fourth; not on the old visit screen; never tried with a real voice. `tests/test_ask_all.py`, `ehr/web/e2e/ask_clinic_unit.mjs`, `ask_clinic_real.js`, `demo_assistant.js`.
  Visit assistant, show the patient (2026-12-25, no migration, `components/encounter/ForPatient.tsx`, `lib/encounter/forPatient.ts`): SWITCHED OFF, same flag and choice (on in the demo). "Chart, show the patient the pressure" (or vision, the last OCT, photos, fields; "show the patient" = what is open; or the button on that record) covers the WHOLE screen with this patient's own numbers or pictures, large and in
  plain words: no name, note, drug, read or list of other patients. It is a copy (`facing` in `useAssistant.ts`): what the doctor asks meanwhile opens behind it, "An answer is waiting behind this page". It says nothing about good or bad; the doctor explains. `FACING` in ask.ts: "show her pressure" is the doctor's own question, "show her the pressure" turns the screen. What was done is one of four words (Laser, Injection, Operation, Treatment).
  What a review (13 faults) forced: every way there goes through `face()` / `notFaced` (doubtful chart, a picture whose file named somebody else); the page never closes by itself, because the doctor's page would then stand in front of the patient (`blank`: "Please give the screen back"); the second tap of a double tap hits a `shield`; whatever was still being looked for when the assistant is switched off, closed or told "not a question"
  is dropped (`drop`), else it opens later; the goal is the one in force, also when it was set today, and none is shown while newer signed words speak of one; two numbers of today are both named; vision is the kind measured LAST (`latest`), not the one measured more often; an injection is one by name only (mitomycin belongs to a trabeculectomy).
  Everything stands on one opaque dialog above z-index 60 (the save notice and urgent news name other patients). `over_time_unit.mjs`, `assistant_unit.mjs`, `look_up_real.js`, `assistant_real.js` (a scan).
  Visit assistant, what changed since (2026-12-25, no migration, `app/since.py`, `Since` in `Found.tsx`): SWITCHED OFF, same flag and choice (on in the demo). "What changed since the last visit / since I last saw her / since the laser / since we started timolol / in 2025?" shows every row of the chart with a day in that time (lists, allergies also taken off, treatments, scans
  and their reads, calls, orders, missed appointments, corrected notes, targets, glasses), above it the pressure and vision before, that day and after. The day that was taken is always named, and when several treatments may be meant the others stand below. IT CONCLUDES NOTHING: never "better", never "nothing changed"; an empty time says that no entry of these lists has a day in it. Whole known
  wordings only; for a stretch of time the signed notes of its visits stand below in their own words. "Summarize the last three visits" (`look_up._newest`) = those visits as written, without the exam boxes, with their corrections; "Everything about the right eye" = the one-page story with that eye alone. The page sends one of a few fixed wordings (`CHANGED`, `NEWEST` in ask.ts, `SAME` in press.ts;
  `tests/since_wordings.json` is read by both sides). A new kind of entry with a day needs a line in `_rows`. Gaps: tests named only in a note, bills and letters are not rows; "since the surgery" elsewhere needs it typed in; spoken it only says "on the screen". `tests/test_since.py` (random charts against a second count), `e2e/look_up_real.js`, `demo_assistant.js`.
  Visit assistant, today's exam beside the last one (2026-12-27, no migration, `app/exam_beside.py` = the question and the earlier words, `web/lib/encounter/examBeside.ts` = what is laid beside what, `components/encounter/ExamBeside.tsx`): SWITCHED OFF, same flag and choice (on in the demo). "Compare the exam with last time", "compare the macula to last visit" show the fields whose words differ (then, today), the same words, what was described then and not today, and the reverse. Once there is a note, ONE closed line below the exam says "2 findings read differently than on Oct 28"; it is no question, holds nothing up, and is gone when nothing differs. IT COMPARES WORDS AND CONCLUDES NOTHING: never better, worse or changed, and "the same words" only when they are
  equal after capitals, spaces and a last full stop ("PCIOL" and "pseudophakic" stand side by side). Never teach it that two words mean the same. The whole exam = the last signed visit that described one; one structure = the newest visit that did, with its day. The correction of a visit stands above the words, a finding taken over by "exam unchanged" keeps the day it was really described, today's words of the technician and of the note are both
  named when they differ. No note yet, a chart that may hold two people, or a newer visit signed meanwhile: nothing is compared, the reason is said, the earlier words stand alone. The line stands BELOW the exam, not under its heading: there it would push the field somebody is typing in. "Did the cup change?" without a named visit stays with the answers over all visits (kinds.py). Wordings: `tests/exam_beside_wordings.json`, read by both sides.
  What a review (7 faults) forced: "Is the right eye worse than last time?" is about the pressure, too, so it gets the exam ON TOP of "what changed since the last visit" (`as_visit`), never the exam alone; corrections of EVERY visit since the oldest words shown stand there (one may add the very finding that was left out), but an answer to the biller is none; "my last exam" is
  the asker's own, not a colleague's; a newer visit without an exam is named; and "Compare the exam with the last visit." without "Chart" is a plan sentence: it stays in the text (`plainly`).
  Before real use an eye doctor should say whether the closed line helps or is noise. Gaps: pressure, vision and test results are not in it (they have their own cards); not on the old visit screen; never tried with a real voice. `tests/test_exam_beside.py`, `e2e/exam_beside_unit.mjs` (3,000 random pairs against a second count), `exam_beside_real.js`.
  Visit assistant, everyday questions (2026-12-25, no migration, `app/kinds.py`, `Listed` in `Found.tsx`): SWITCHED OFF, same flag and choice (on in the demo). 100 ordinary questions of a doctor were typed and about 40 found nothing ("next appointment", "did she call", "can I dilate her"), because the search needs words that stand in the entries. Now a whole known wording asks for a KIND of
  entry: what is ahead, calls, orders and results, what came off the list, glasses, dilated exams, angles and drop allergies before dilating, stored tests. It shows ALL rows of that kind, newest first, and an empty list says exactly what was counted ("No OCT is stored in this record"). Never "due", "failed", "safe" or "yes" in its own words. A question whose words stand nowhere now also shows the problem, medicine and allergy
  lists whole (`at_hand`): "No entry holds diabetes" alone read like a no. "Why is she here", "is she dilated" = the reason and the technician's numbers of the visit on the screen (`today` in answer.ts). "Is she getting worse", "which eye is worse", "what should I watch for" get the one-page record or the drawing, never an opinion. Wordings: `FORMS` (whole forms, a new one also into
  `tests/kinds_wordings.json`, which both sides read), `SAME` in press.ts for those the page answers. "Which pressure drops" stays with may_have.py. A second round of 80 questions added operations with the days since ("what day post op is she"), why they came, refills, codes billed and letters. Its review (15 faults) found "nothing on file" untrue
  in four of these five: an operation, a refill or a letter often stands in words alone (today's reason, a call, a plan, a task, a scan read), so `_speaks` looks through every place, the word lists are wide on purpose (they only add rows), and an empty answer names what was looked for, never "she had none". A visit and its corrections stay together (`_merged`). A last visit without an entry of that kind is said, or the visit before it is taken for the last one. A third round: "did we do what I planned?" (the last plan word for word, then every row since, and what stands open; whether a line was done is never worked out), the lens and implants, the optic nerve, missed drops and visits, one named test or specialist ("was the biopsy done?": what speaks of it first, else "No entry here speaks of a biopsy"). Its review
  (15 faults) again found empty answers that were untrue, always for a word nobody had listed, and orders of an earlier day that were still open. The opposite trap: a list that holds "ON" (optic nerve) finds "On the list since" in EVERY entry, so a new word goes through `test_entries_about_other_things_are_no_answer`. "Which eye do we inject today?" opens the injection sheet and says nothing aloud (`quiet`): the last eye would
  sound like the answer. "Did the injection help?" = what changed since then (`after` in press.ts), never whether it helped. A fourth round: the back of the eye, pupils / APD (today's boxes named apart, the technician's words beside the note's when they differ), "what did her last exam show", unread scans, and "And the left eye?", which asks the last free question again for the other eye (`otherEye`, read anew; OD / OS in capitals only: "latanoprost od" is once a day). Its review: 216 of
  322 ordinary phrases about the retina were missed ("macs flat, vit heme"), so an empty answer now says which words were looked for; `_Behind.IN_FRONT` takes out what belongs to the front ("VH 4", "disc hemorrhage"); `_BOXES` says when the last visit's boxes of that kind are empty; bare "new results", "results waiting" are dictation. `tests/test_kinds.py` (random charts against a second count), `e2e/look_up_real.js`, `demo_assistant.js`.
  The wrong chart (2026-12-28, migration 063, `app/wrong_chart.py`, `web/lib/encounter/useWrongChart.ts`, `components/encounter/WrongChart.tsx`; new visit screen, assistant on or off): "This is Mrs. Garcia, a 45 year old woman ..." dictated in Otto's chart (75) became Otto's note without a word. Now ONE question stands over the dictated words when a name, an age five or more
  years off, another birthday or "wrong patient" speaks against the chart: "Yes, this is Otto" (remembered for the visit) or "Move the words", which lists the doctor's own open visits of the day, the named patient first, NOBODY CHOSEN. One press (`POST /encounters/{id}/move`, both visits locked) puts the words whole behind what the other visit holds, takes them out here and
  opens that visit. While it is asked no note is made and nothing goes to the note maker (409 `wrong_chart`). A note made of them becomes kind 'moved' (hidden everywhere, never deleted); what only that note holds is named and stays as words ("Leave it out"); what was entered on this chart meanwhile is NAMED with its button and never touched. A signed visit is never moved.
  A WRONG ALARM IS WORSE THAN A MISSED ONE: the first version asked at 252 of 1,014 tricky sentences (relatives, doctors, eponyms, drugs, "20/45", a donor's age), now 1; sex alone never raises it. Only whole known ways to name the patient count. Never relax that; add to the lists of what is nobody else. Other patients' names are never read aloud and never on the page for the patient.
  NO WORD IN TWO CHARTS, NONE LOST. Whether a second window, a late note or Ctrl+Z brings moved words back cannot be seen from the words (two normal exams are alike): every request says HOW OLD its page is (`known` = `words_revision` of the visit when the page was loaded; it never rises), every move leaves an `away` entry with its revision (encrypted, 24 h, gone when the visit
  closes), and only an older text is compared. A new route that takes the dictated text needs `known` and `before_a_note` / `moved_away`. "It stands there already" means whole sentences with their signs ("Macular edema" is not in "No macular edema"; -2.00 is not +2.00); when unsure words are said twice. WHOSE A NOTE IS that was made here already is asked (`_whose_note`: Otto's / both /
  the other patient's; its own sentences are quoted and stay as words) unless its words still stand in the box in their order, or it shares not one finding word with what goes (a note of a normal exam alone is always asked about). Known: his note and hers beginning with the same words. Three rules that guessed it, and one that took "sulfa" / "penicillin" for a corrected word, were each broken: do not bring them back.
  Three reviewers found 40 faults, most of them in the fixes: after a change run the two random tests with `WRONG_N=60`. BEFORE REAL USE an eye doctor or office manager says whether the doctor's own open visits are the right list.
  Gaps: words BEFORE "Wrong chart." cannot be chosen alone (all, or from there on); "This is Maria Garcia." with nothing clinical in it, similar sounding names, spelled-out birthdays, other scripts and free wordings are silent; after "Yes" the other name is not hidden from the AI; corrections, answers and own-plan rows do not go along (said on the screen); phone refills are not in
  the list of what was entered; the old visit screen only refuses words that were moved away; listening mode has none; never tried with a real voice or the real AI. `tests/test_wrong_chart.py`, `ehr/web/e2e/wrong_chart_real.js`.
  Copy of the record (2026-12-24, migration 054, `app/record_copy.py`, `/record?id=`): the front desk makes the patient a copy of the whole record, or from a day on, with one press: a zip (one page plus every picture as it was stored) or paper. The app sends nothing; "Given" writes down who got it, once. Every copy is a
  row of `record_copies` (who asked, counts, sha256, no content) and stands under "Who opened this chart". Nothing medical is shown on the screen. IN IT is only what is signed or stands on the chart, word for word; NOT in it: unsigned and cancelled visits, drafts, dictations, what was taken off as a mistake, withdrawn pictures and the words about them, the staff's tasks, a medicine whose ENTRY was the mistake (`medications.mistake`: the person who takes it off presses "Entered by mistake" beside "Stop" (refused for one prescribed or refilled here; pressed while two people shared the chart it hides nothing); counted in the copy; a list of words that read the typed reason was broken in two reviews with everyday reasons ("Duplicate with new Rx"): do not bring it back; every other stopped medicine stands there with its reason). Results that came back for an order or referral ARE in it. What cannot be read is said in the
  copy and on the screen, never left out in silence; storage down = no copy. "From a day on" means happened OR written down since: a correction, a late signature, something taken back or paid today brings the old visit or bill in. AN EMPTY OR SETTLED-LOOKING LIST IS THE DANGER: an allergy or disease said at a visit and not entered yet, and a medicine the plan may have stopped (`_loose`: open tasks of signing, also as "Not done: ...", a stop until no line of that medicine is left), stand under their list in so many words, and the desk hears that something is open, not what. The answer is STREAMED (`_leave`: no database connection or temporary file is held while pictures are read; the web server gives up on a silent answer after 30 s)
  and its last words name the copy (`record-copy:<id>`) or say why it failed; the page takes nothing without them, and the row is written only at the end (`_on_file`: refused if the session ended, or if the chart, read once more, is not the one the copy was made from; money and bookings excepted). A NEW KIND OF ENTRY ON THE CHART needs a line in `gather` and `write` (a new exam box comes out under its own name; a test asks for a label). Every value goes through `e()`: the page is put into ours with innerHTML, so nothing may be written without it. Separating two joined
  charts tells the administrator about copies made meanwhile. BEFORE REAL USE a lawyer or privacy officer must confirm the contents. Gaps: no password on the file, no 30-day reminder, no link from the task "Send her records", English only, not in the demo. `tests/test_record_copy.py`, `ehr/web/e2e/record_real.js`.
  Statements and receipts (2026-12-24, migration 057, `app/statements.py`, `components/Paper.tsx`, `/statement?id=`): the clinic could not ask a patient for money on paper. Now one press on Balances prints a page for everybody who owes something certain and had none for 30 days, and every payment has a "Receipt" button. The app sends nothing and
  charges no card; one row of `patient_statements` = one printed page with every word on it, never changed. ONLY WHAT IS CERTAIN IS ASKED FOR: a visit that no insurer has decided, that is under correction or waits for a second insurer is named "not known yet" without an amount, and the page never asks for more than the balance. No diagnosis, code or birthday on it.
  The page in the patient's hand is the difficult part (`state`, `_held`): when it asks for too much by now, the next page is due at once and says "please do not pay that amount" (a letter when nothing is left). Money that went to a visit which is not on that page (today's copay) did not pay it; one payment of exactly its amount did. A copay as high as the page, with nothing decided yet,
  cannot be told from its payment: silent until that visit is decided. Money given back does not reopen a paid page. `SOMEBODY` (SQL) only saves time: it must never leave out somebody whose `state()` is due, so a new way in which a bill can change needs a line there. PRINTING AGAIN: a press has a number made by the page; the same number gives the same pages for three days (`JAM`, lost answer, paper jam), with changed amounts a new page that keeps naming what must not be paid.
  Two desks: the page sends the newest printed page it knew (`last`), else 409. On paper the sheet brings its own margins (`@page { margin: 0 }`, a table whose head repeats): else the browser prints the web address with the patient's number; the address stands 65 mm from the top for the window of a no. 10 envelope, so measure after any change of the head (`pdftotext -bbox`). Four reviewers each found faults, never in the amount asked, always in what the staff are
  told or in printing again: after a change run `test_any_order_of_steps_never_asks_for_too_much` with several SEEDs. BEFORE REAL USE a biller or lawyer must confirm the wording. Gaps: English only, no payment plan, no itemised bill with codes, no other billing address, any balance from one cent on is due, not tested on a real printer, envelope, iPad or Safari, not in the demo. `tests/test_statements.py`, `ehr/web/e2e/statements_real.js`.
  Bringing patients from an old system (2026-12-24, migration 056, `app/bring_files.py` = reading headings and cells, `app/bring_over.py` = who is who, storing, page `/bring`, link on Staff; administrators): CSV files with patients (and first insurer, second insurer), future bookings, allergies, medicines and diagnoses. `POST
  /bring-over/look` shows every row as it is understood and stores nothing; `POST /bring-over` works the same files out ONCE MORE and stores them only if the answer is still the one that was shown (`state`, else 409 `changed`). THE RULE OF BOTH FILES: every row and every filled cell is stored, named with its reason, or asked about; an empty
  column is "nobody asked", never "none", and "NKDA" is not stored (a technician asks at the first visit). Rows that stay behind come back as a file (`leftovers`) that can be corrected and chosen again. What came counts in every drug check at once (`source` = 'old system') and never as checked with the patient. Whoever may be here already waits for a person
  (`patients.alike`, for numbered charts the stricter `one_person`); a number counts only under its own heading (`brought_rows.key`, "MRN" and "Patient ID" may be two numbers, two practices may use the same ones: asked). `bring_undo` takes a whole import back and deletes only charts nobody has worked on (`bring_worked_on`); a new table of a patient is found there by itself through `chart_tables()`.
  WHERE SIX REVIEWERS FOUND WRONG CARE, so try these first after any change: "OD" is once daily in "1 tab OD", the right eye in "Cataract OD", a title in "John Smith OD" (`eye_in` for medicines, `eye_of_disease` for diagnoses; bare right / left only contradict a code, `hint_of_eye`, they are never stored as an eye); two codes in one cell ("H40.1131; J45.909": each is an entry, or asthma is unknown to the
  drug check); a bare number beside a medicine is HOW MANY unless the name shows it as a strength, and it is dropped only where the directions surely repeat it ("2, puffs q2h"); words that say it is over ("D/C" at the beginning, not "then d/c" at the end of a taper: `_NOT_NOW`); "CXL" (cancelled or cross-linking); a time zone behind a time; dates whose order the file does not show (asked, `File._dates`);
  whose a bare column is behind "Guarantor" or a second insurer (`not_theirs`). A word nobody can be sure of is asked once per file with a button (`Asked.word`): prefer that to a refusal and to a guess. New headings go into `FIELDS`, new status words into `_WORDS`. `tests/test_bring_over.py` (335 tests; its patients need birthdays and first names of their own, all tests share one clinic).
  `test_ten_thousand_patients_are_quick` keeps it fast. Scripts of the reviewers: `/mnt/project-files/ehr/bring_over_c182_2026-12-24/`. Gaps: only invented files, never a real system's export; a real clinic's data needs andrew's yes; no old notes, scans or C-CDA; Excel files must be saved as CSV; 60,000 rows / 30 MB at once; an import holds registration for up to 20 s; English headings; columns
  "OD" / "OS" with ticks are only named; fields a chart here lacks are named, not filled in; not in the public demo. `ehr/web/e2e/bring_real.js`.
  GitHub checks (2026-12-22): `ehr-ci.yml` runs the real-stack browser scripts in groups side by side (its `matrix`), each with its own database; a new `web/e2e/*.js` must be
  named in a group (the web job fails otherwise). Backend: `run_tests.sh` deals the test files over the servers in `EHR_TEST_ADMIN_URLS`; locally the same script, or plain `pytest`. A newer push cancels the
  older run of the same pull request. Listening mode is switched on only in those test builds.
  Worker role (migration 009, PR 68 review): the worker connects as `ehr_worker` (`WORKER_DATABASE_URL`), the only role
  that may call `claim_jobs_due` (revoked from `ehr_app`); column grants only, RLS-bound like the API.
  PR 65 review (2026-12-10, migration 006): everything of a signed visit locked in the DB (findings incl. INSERT, Rx,
  imaging and reads, the encounter row except signed -> billed, notes except amendments), claim codes/charges fixed at
  creation, failed requests audited (`audit.failed`: re-logged reads + a FAILED row), audit rows only in the caller's
  name, clinics under RLS, API role may update only users' MFA columns; code format checks (CPT/ICD/modifiers, <= 12
  diagnoses, <= 4 modifiers) and codes changed from the draft -> biller review; worker locks the claim row, 'error'
  is resubmitted by a person; production second locks in scribe/clearinghouse/coding. CI = three jobs (EHR backend,
  EHR web build, EHR browser e2e) gated by a `changes` job. Tests: `test_authz.py` (route x role policy table,
  other clinics' ids, RLS/grants), `test_integrity.py`.
  Leaks (2026-12-22, `app/logsafe.py`, `web/lib/cover.ts`): patient names never go into an address (`POST /patients/search`; servers log
  addresses), every answer is `no-store` (charts stayed in the browser's cache folder after sign-out), and a page put back by the Back
  button stays covered until `/auth/me` names the same user. Log an exception with `logsafe.error(exc)`, never `exc` itself. A value
  PostgreSQL cannot hold (30 February, NUL) is a 422; other data errors stay 500. `tests/test_logsafe.py`, `ehr/web/e2e/privacy_real.js`.
  Backups (2026-12-22, `app/backup.py`): `create` = one snapshot of the database + every image file, encrypted with an `age` public key while written;
  `drill` = a real restore into a throwaway database; `restore` = only into an EMPTY database, closed to `ehr_app` / `ehr_worker` until every row hash, policy, trigger,
  constraint, function, grant and image matches, then `_make_safe` (sessions ended, claims on their way -> 'error' + biller task, `auto_submit_clean_claims` off, recordings erased, tasks for each role).
  A new kind of work that leaves the building by itself (a sender, a queue) must also be held in `_make_safe`. `tests/test_backup.py`.
  Who opened a chart (2026-12-22, migration 034): READ audit rows carry `detail.route`; `GET /patients/{id}/access` (admin; chart page box `ChartAccess`) sums them per day and
  person: opened / on a list (`audit.LISTS`) / changed. A new audited table of a patient goes into `audit.CHART` (a test checks), a new list route into `LISTS`. Background
  requests on `audit.REPEATED` log the same unchanged record once per half hour, session and route (`audit.Request`), and count as `shown`, not opened; what a person asks for is always logged. `tests/test_chart_access.py`, `ehr/web/e2e/access_real.js`.
  Medication list (2026-12-22, migration 035, `app/med_list.py`): signing changes the list, by itself only where nothing can be mistaken: a prescription that says exactly what a line says is
  named in the dialog as unchanged, a new FREQUENCY for the ONE line of the same product, strength unit and eye replaces it (old row kept: `replaced_by`, who, when, why; a stopped line is final), and
  every other prescription is ADDED as signed. Older related lines (`drugs`), stops read in the plan, and stops that name no line (`unclear`: "stop the antibiotic drop") are only QUESTIONS in
  the signing dialog, never pre-answered; unanswered = a technician task. A client that sends no `medication_list` replaces nothing. 409 `medication_list_changed` if the list differs from the one
  shown. Never widen `_SAME_PRODUCT` from `cds.BRANDS` (Vyzulta is not latanoprost) or `_NO_DRUG` (it silences a question) without old-vs-new on fresh sentences. `cds.on_the_list` compares
  listed drugs with allergies / problems added later. `lib/demo.ts` is a shorter version that asks more, never replaces more. `tests/test_med_list.py`, `ehr/web/e2e/chart_real.js`.
  Problem list and measurements (2026-12-22, migration 036, `app/problem_list.py`): a signed diagnosis is one line per eye; a new STAGE of the same disease in the same eye (glaucoma H40, AMD H35.31/32,
  retinopathy E1x.32-35) replaces the old line (kept, `replaced_by`), except when that would lower what does not heal, "unspecified" / "indeterminate", or a code without an eye:
  then both stay (`_outdates`). A stage ended as a mistake gives back the line it replaced. `POST /problems/{id}/end` (resolved | mistake, reason) is final; a diagnosis signed at a
  visit only by a provider, others leave a provider task. Trends on the patient page come from signed notes, dated by the VISIT; an eye not measured is a gap, never 0; amended visits are marked and
  `context()["previous"][].amendments` shows the correction at the next visit. `tests/test_problem_list.py`. A problem typed without a code counts in the drug checks by its words (`cds.has`); recording what `said_risks` asked for closes its reminder (`_reminders_met`).
  Reading today's scans (2026-12-22, `app/scan_reads.py`, `components/ScanReads.tsx`, no migration): a scan described out loud came back as an unread task to open and type about. Now every
  unread scan of the visit stands beside the last one of the same kind and eye (`lib/encounter/scans.ts` `lastTime`: by the eye of each picture, before the day of the visit), the dictated words stand in its box, and
  ONE press saves all of them; the same on `/imaging?visit=` (one row per signed visit on Tasks). Nothing is a read without that press; a saved read is final. Words fill a box only when EVERY word of the sentence is in the
  vocabulary, the eye is surely placed, and every sentence around it is surely about something else; all else is a button. Three reviewers got wrong words past every list of bad words, so add known WORDS, never relax that rule, and run
  `tests/scan_sentences.json` (884 sentences) old vs new. Exam findings are only a button: "macula flat" is not what the OCT showed. While a note is made again nothing dictated can be saved (`stale`). A box holds the set of
  pictures it was filled for (`image_revision`). Words not typed are sent with `words` (filled | picked) and the server
  takes them only while the note still offers them for that scan (`still_said`: 409 `words_changed`); a conversation with an open identity hold offers none. `ScanHint` = the line in the signing window (never blocks). About 1 box in 3 fills itself on fresh whole visits, 0 wrong. `tests/test_scan_reads.py`, `ehr/web/e2e/scans_real.js`, `scans_unit.mjs`.
- `selftest.py`: one command, ~4-5 min on CPU: metrics, split, ordinal loss, saving, and a 2-epoch end-to-end run
  for both targets. Run it after every code change, before pushing.
- `pack_eyepacs_subset.py` (laptop): packs the EyePACS photos a cloud session needs (validation photos, the quality fit's
  training and EyeQ photos; never a test-patient photo) into tars of at most `--max-mb` for `/mnt/project-files/`, with
  each folder's preprocess.json and a manifest.json, so cloud jobs (2026-12-05) check preprocessing as on the laptop.
- `bench.py`: speed test that times GPU-only training steps, image loading only (4 and 8 helpers) and both
  together, to find what limits training speed on a machine (~3-4 min; stop training first). `--aug strong` times
  the exp17 augmentation.
- `heatmap.py`: Grad-CAM written from scratch: for a finished run, colors where the model found evidence of
  disease on validation eyes (missed, false alarms, caught, cleared; refuses test images). Writes
  `<run>/heatmaps/*.png` (or `--out`). Two ways to the same map: `GradCAM` (PyTorch backpropagation) and
  `analytic_cam` (the gradient of GeM/avg pooling + the one linear output written out by hand: no backprop, so it
  exports to ONNX for the Pi; `check` shows they agree to ~1e-7). `--views 8` = tta.py's 8 views, maps turned back
  and averaged. `--scale own` (default: each map to its own peak), `fixed` (95th percentile of the per-photo peaks on
  `--scale-photos` 400 random validation eyes), `floor` (own peak but at least the 75th percentile: the device's
  choice; healthy eyes stay nearly uncoloured). `--figure`: one paper figure (figure_gradcam.png + figure.json).
  A visual aid, never a localisation claim. `heat_overlay.py` (numpy + Pillow only, shared with the Pi): turning the
  8 views back, upsampling, the colour ramp (dark purple -> red -> yellow), the overlay; `python heat_overlay.py`.
- `lesion_head.py` (device arm, points of interest v0, 2026-12-22; separate from the DR paper and PREREG.md): lesion
  marks on a FROZEN run. A small hand-written feature pyramid (`LesionHead`, ~88k weights: a 1x1 convolution per stage,
  coarse maps enlarged and added to finer ones, two 3x3 convolutions) reads the four stages' feature maps and draws one
  map per lesion kind (MA microaneurysms, HE haemorrhages, EX hard exudates, SE soft exudates) on a grid of 4 x 4 px
  cells (128 x 128 at 512 px). No weight of the run changes (checked: weights and score identical), so every answer
  stays the same. Loss = per-cell cross-entropy + Dice. `prepare --src <DDR>/lesion_segmentation --dst D` (photos
  through preprocess.py's own steps, each mask cut with its photo's box: `preprocess.black_border_box`; a cell is
  lesion if ANY lesion pixel falls in it), `train --run R --data D --out O` (best epoch = mean average precision on
  the validation part; mark cutoffs = best F1 there; run again after an interruption and it continues; `--quality-mix S` =
  made-up camera faults on a share of each training batch, off by default: tried 2026-12-22, did not help), `eval --head O
  --data D --split val|test` (test ONCE, a second time refused; per kind: average precision over cells, photo-level
  AUC, "pointing" = the strongest cell within one cell of a true lesion; and against the Grad-CAM heat map on its own
  16 x 16 grid: does the strongest spot hold a lesion), `show` (validation photos: photo | graders | head), `check`
  (also in selftest). Data: DDR's lesion set (757 photos, 383/149/225), CC BY-NC-SA 4.0 = research only.
- `analyze.py`: offline analysis from the predictions CSVs (no GPU). One run: AUC, sensitivity, specificity with
  95% ranges (bootstrap by patient), share referred per grade, per-patient numbers. Two runs: paired comparison
  on the same validation eyes with a verdict; `--noise-floor` adds measured seed-to-seed noise. Comparisons are
  validation only; `--split test` is for reporting one run's final numbers, never for choosing.
  Free tricks: `--ensemble` (average several runs' standardized scores) and `--both-eyes` (blend each eye's
  score with the fellow eye's, weight w chosen on validation); `--final-test` applies the validation choices
  (scales, w, 90%-sensitivity cutoff) to the test set once, for a frozen result.
- `make_synthetic_data.py`: tiny fake EyePACS-style dataset (cartoon eyes, obvious lesions) for CPU smoke tests.
  Its docstring has the smoke-test commands.
- `requirements.txt`: dependencies, with the versions the smoke test passed on.
- `kaggle_train.ipynb`: the GPU run on Kaggle (now the backup; the laptop is the main machine): GPU check,
  clone this repo (optionally at `CODE_REF`), preprocess, 2-epoch sanity check, full run, results. Per run, change
  only `EXPERIMENT` (and `TRAIN_ARGS` for options).

## Running an experiment on the laptop (Windows, Command Prompt)

Laptop: Alienware, RTX 5060 Laptop GPU (8 GB), Intel Core 7 240H (16 threads), 32 GB RAM. PyTorch 2.15.0+cu132
in `C:\Users\a1str\Retna.Ai\.venv`. Data in `%USERPROFILE%\retina-data` (from the berinaniesh Kaggle dataset).

    cd %USERPROFILE%\Retna.Ai
    .venv\Scripts\activate
    git pull
    python train.py --labels %USERPROFILE%\retina-data\data\trainLabels.csv --images %USERPROFILE%\retina-data\processed_384_enhanced --out runs\exp3

One-time preprocessing: `python preprocess.py --src %USERPROFILE%\retina-data\data\train --dst %USERPROFILE%\retina-data\processed_384_enhanced --size 384 --enhance`.
Keep the laptop plugged in, awake (no sleep while plugged in) and with heavy apps closed.

## Rules for results

- Choose between runs only with validation numbers (history.json, val_predictions.csv).
- test_results.json and test_predictions.csv are write-only for decisions: recorded in the table, kept for
  Stage 4 and auditing, never used to choose a model, a setting or a threshold.
- Runs with the ordinal target report losses on a different scale; compare runs by AUC (or by "% of no-skill"
  within one target), not by raw loss.
- Train AUC is measured on augmented images with dropout on, while the weights change, so it normally sits below
  val AUC; overfitting shows as train AUC clearly above val AUC late in a run.
- Predictions CSVs: `referred` is the decision the run made; read `score` with
  `pd.read_csv(path, converters={"score": float})` to get it back exactly. For `--target binary` with
  pos_weight, `prob_referable` is inflated by the class weighting (ranking only, not a real risk).

## Status

- Tested on CPU (torch 2.15, Python 3.13): `python model.py` (11.2M parameters, same count as a standard
  ResNet-18 with one output); preprocess -> train -> test end to end on synthetic data, including `--enhance`,
  `--limit`, `--workers 0`, a corrupt image, and a validation set with only one class; patient split
  (no overlap); metric functions (threshold picking matches brute force, also with float16 ties).
  The same seed gives identical results run to run on CPU.
- Smoke test: 3 epochs checks that it runs (~30 s); 20 epochs checks that it learns
  (val AUC 0.68 -> 0.96 on the synthetic data, ~2 min on 4 CPU cores).
- Fixed: when a run never saved a checkpoint, `train.py` could test a stale `best.pt` left in `--out`
  by an earlier run. It now checks whether this run saved one.
- Real training needs an NVIDIA GPU: `kaggle_train.ipynb` runs the pipeline on Kaggle (inputs in `/kaggle/input`,
  outputs to `/kaggle/working`). Use the GPU T4 x2 accelerator: Kaggle's P100 fails with current PyTorch builds
  ("no kernel image is available"). Works on Kaggle, including the GPU path (mixed precision with GradScaler).
  Data: Kaggle dataset `berinaniesh/diabetic-retinopathy-detection` (`data/train`, `data/trainLabels.csv`;
  35,126 photos, all preprocessed without failures). A full run takes ~80 min (~2.4 min/epoch at 384 px on a T4).
- Laptop: the 20-epoch synthetic smoke test passed on the RTX 5060 under Windows (val AUC 0.959, test 0.949),
  including mixed precision and 16 preprocessing workers. Before persistent workers, each epoch paid ~20-30 s of
  Windows worker start-up; train.py now keeps loader workers alive between epochs.
- Revamp, part 1 (after exp2): ordinal target, rotation flags, split made on the full label table before
  dropping missing images (same val/test as exp1/exp2 when nothing is missing), cutoff picked with
  drop_intermediate=False (effect at EyePACS scale well under 0.2 points of sens/spec), threshold stored on the
  raw score, per-epoch diagnostics (no-skill loss, train AUC, lr, img/s, share of time waiting for data, mean val
  score per grade), predictions CSVs, test results written right after the single test pass, numpy values
  converted before saving, refuse-to-overwrite, auto worker count, cudnn.benchmark on GPU.
- Speed (bench.py on the laptop): GPU-only 301 img/s with channels_last off vs 95 with it on; loading 197 img/s
  with 4 helpers, 363 with 8. channels_last made exp3's first attempts run at ~78 img/s (5.7-6.4 min/epoch), so
  it is now off by default (`--channels-last 1` to turn it back on).
- Part 2: `analyze.py` (done), preprocess.json (done), ensembles and fellow-eye blending (done). TTA (`tta.py`) done. Val-only re-scorer
  (`rescore.py`) done in code; not yet run on exp2. Noise check done (exp7b): seed-to-seed
  difference 0.0001 on one pair; working `--noise-floor 0.007`.

## Experiments

Compare runs by best validation AUC; test numbers are recorded, never used to choose.

| Run | Change from baseline | Best val AUC (epoch) | Test AUC / sens / spec | Notes |
|---|---|---|---|---|
| exp1 | baseline: 384 px, no enhance, 30 epochs, defaults | 0.669 (28) | 0.638 / 87.0% / 23.3% | Underfitting: train loss 1.113 -> 1.037 (no-skill level ~1.11), train ~= val loss, val AUC still rising when the cosine LR reached zero. |
| exp2 | `--enhance` preprocessing (else = exp1) | 0.844 (26) | 0.829 / 88.8% / 48.8% | Starts learning lesions at epoch 3; train loss 1.112 -> 0.768, train ~= val loss (no overfitting); val AUC plateaus ~0.84 from epoch 21 as the LR decays. +0.175 val AUC: enhance is now the baseline. |
| exp3 | revamp defaults: `--target ordinal`, bilinear rotation with background fill (laptop, RTX 5060) | 0.844 (30) | 0.827 / 88.0% / 48.5% | Learning starts at epoch 2-3; train loss 0.338 -> 0.242 (no-skill 0.3385). Train AUC = val AUC at the end (0.847 vs 0.844): no overfitting. Still creeping up at epoch 30 as the LR reaches zero. ~2.2 min/epoch. |
| exp4 | as exp3 but `--target binary` (paired with exp3: same split, same everything else) | 0.846 (30) | 0.824 / 87.3% / 50.6% | Same curve shape as exp3. vs exp3: +0.002 val AUC = a tie (noise ~0.02). vs exp2: +0.002 = a tie, so the rotation fix made no measurable difference either. |
| exp5 | as exp3 but 512 px (`processed_512_enhanced`, `--size 512`) | 0.852 (27) | 0.828 / 88.0% / 47.9% | +0.008 val AUC over exp3 (same recipe at 384 px): small, under the ~0.02 noise, so "maybe slightly better", not proven. Same shape: plateau from epoch ~21 (0.848-0.852), train AUC = val AUC (0.847 vs 0.851). Epochs barely slower than at 384 px (~2.35 vs ~2.2 min), so 512 px stays. |
| exp6 | as exp5 but `--epochs 60` | **0.872** (48) | 0.855 / 87.5% / 57.2% | +0.020 val AUC over exp5, the first change since enhance to beat the ~0.85 ceiling (test AUC and specificity moved the same way). Slow climb until ~epoch 30, then steady gains as the LR decays; plateau from ~47. Train AUC now ahead of val (0.893 vs 0.871): the model starts fitting training eyes better, but val loss keeps falling, so no harmful overfitting. New base recipe: 512 px, 60 epochs (~2.4 h). |
| exp7 | as exp6 but images from `preprocess.py --enhance --tight-mask` (`processed_512_enhanced_tight`) | **0.888** (56) | 0.883 / 90.5% / 60.0% | Paired vs exp6 (analyze.py, same 5,268 val eyes): +0.016, 95% range +0.007 to +0.026, better in 100% of resamples, so beyond validation-sampling luck; seed noise not yet measured. Learned faster (0.874 at epoch 30 vs ~0.850 for exp6); plateau from ~45; train AUC 0.904 vs val 0.888, val loss lowest at the end. Some epochs ~2.85 min instead of ~2.35 (laptop heat). New base recipe: 512 px, tight mask, 60 epochs. |
| exp7b | exp7 repeated with `--seed 43` (noise check: same recipe, same split, different random init/order) | 0.888 | (not recorded) | Paired vs exp7: -0.0001, 95% range -0.007 to +0.006: the recipe reproduces almost exactly. One seed pair is a single sample, so use a cautious working noise floor of ~0.005-0.01 rather than 0.0001. With it, exp7 vs exp6 (+0.016) passes both checks: the tight mask is a confirmed improvement. |
| exp8 | as exp7 but `--pool gem` | **0.896** (50) | 0.889 / 91.8% / 60.8% | Paired vs exp7: +0.008, 95% range +0.001 to +0.015, better in 99% of resamples; above the 0.007 noise floor, so it passes both checks, narrowly. Learned much faster early (0.737 at epoch 2 vs 0.685; grade means separated by epoch 4); same healthy ending (plateau from ~43, train AUC 0.912 vs val 0.895, val loss lowest at the end). Steady 2.3 min/epoch with fans at max. New base recipe: 512 px, tight mask, 60 epochs, GeM. |
| exp9 | as exp8 but `--depth 34` (ResNet-34, 21.3M weights) | 0.896 (50) | 0.888 / 89.9% / 63.8% | A tie with exp8 (-0.0002 val AUC), with the same train-val gap (0.911 vs 0.895) and ~60% slower epochs (~3.7 vs ~2.3 min). Model size is not the limit at this data size; ResNet-18 stays. Its val specificity at 90% sensitivity ran a little higher (0.645 vs 0.618 at epoch 50), but at the same AUC that is noise in the operating point, not a better model. |
| exp10 | as exp8 but `--init runs\pre1\encoder.pt` (Stage 2a: SimMIM-pretrained start, 50 epochs on ~78k unlabeled photos) | **0.905** (50) | 0.903 / 90.3% / 65.2% | Paired vs exp8: +0.0086, 95% range +0.002 to +0.016, better in 99% of resamples, above the 0.007 noise floor: passes both checks, so self-supervised pretraining is a confirmed improvement (spec at 90% sens 61.8% -> 66.0%). Clear head start: 0.765 at epoch 1, 0.783 at epoch 2 (exp8: 0.737), 0.890 at epoch 29-30; plateau from ~41 (0.902-0.905). Train-val gap wider than exp8 (train AUC 0.934 vs val 0.903, exp8 0.912 vs 0.895), but val loss lowest near the end (0.2076 at 50) and flat after, so no harmful overfitting. Grade means swing epoch to epoch early (score offset shifts; ranking stable). Same speed as exp8 (~2.25 min/epoch). |
| exp11 | as exp10 but 768 px (`processed_768_enhanced_tight`, `--size 768`, `--init runs\pre1\encoder.pt`, batch 32, no `--accum`) | 0.909 (50) | 0.907 / 91.6% / 62.5% | Paired vs exp10: +0.0044, 95% range -0.002 to +0.011, better in 92% of resamples: fails both checks, a TIE. Spec at 90% sens lower (62.9% vs 66.0%). 768 px is not worth ~2.9x the compute; 512 px stays. TTA on exp11: 0.9090 -> 0.9140 (+0.0049), a 4th model where TTA helps. Same curve shape as exp10 (0.774 at epoch 1, 0.896 at 30, plateau 0.906-0.909 from ~44; train AUC 0.936 vs val 0.907). ~2.9x slower, not 2.25x: 67 img/s, 6.5 min/epoch (~6.6 h), some epochs 45-57 img/s with data waits of 13-17% (laptop busy/hot). |
| exp12 | as exp10 but `--extra-labels testLabels15.csv --extra-images processed_512_enhanced_tight_unlabeled` (+53,576 labeled EyePACS 2015 test photos, training only: 78,166 training photos, 3.2x) | **0.924** (48) | 0.916 / 89.3% / 73.1% | Paired vs exp10: +0.0195, 95% range +0.011 to +0.028, better in 100% of resamples, above the 0.007 floor: passes both checks, the biggest single-run gain since 60 epochs. More labeled data is the new base recipe. TTA: 0.9242 -> 0.9293 (+0.0052, a 5th model where TTA helps). Spec at 90% sens 73.1% vs 66.0%. Faster and higher all the way: 0.826 at epoch 1 (exp10 0.765), 0.901 by epoch 16 (exp10 needed ~40), plateau 0.920-0.924 from ~42. Val loss lowest 0.1896 at 48 (exp10 0.2076). Train-val gap 0.949 vs 0.923 (exp10 0.934 vs 0.903): slightly smaller, despite 3x more weight updates. No-skill 0.3389 (extra photos' grade mix). ~6.9 min/epoch at 193 img/s (~7 h). |
| exp12b | exp12 repeated with `--seed 43` (seed check at the 78k-photo scale; also an ensemble partner) | 0.927 (56) | 0.921 / 90.0% / 74.6% | Paired vs exp12: +0.0031, 95% range -0.002 to +0.008, better in 88% of resamples: a TIE, as a seed repeat should be. Second noise measurement: 0.003 (exp7b: 0.0001); the 0.007 floor stays cautious enough. Same curve (0.911-0.912 at epoch 30 in both, plateau from ~40, train AUC 0.947 vs val 0.927). TTA 0.9273 -> 0.9327 (+0.0055, a 6th model). Epochs 2, 6, 8 took 27-33 min with 59-67% waiting for data (laptop busy with something else: disk/CPU contention), otherwise ~7.2 min. |
| exp13 | as exp12 but `--wd 0.1` (stronger weight decay; default 0.05) | 0.928 (57) | 0.919 / 89.3% / 75.6% | Paired vs exp12: +0.0042, 95% range -0.001 to +0.009, better in 95% of resamples: fails both checks, a TIE (and inside the seed spread: exp12/exp12b 0.924/0.927). It did what weight decay should: train-val gap 0.015 (train AUC 0.943 vs val 0.928) vs 0.026 for exp12, lowest val loss 0.1869 (exp12 0.1896), spec at 90% sens 76.7% vs 73.1%; still creeping up at the end (0.927-0.928 over the last 6 epochs). Not an improvement under the rules; a harmless default to keep for future runs, not a new system. ~7.4 min/epoch. |
| exp14 | as exp13 but + DDR as a 2nd extra dataset (`--extra-labels testLabels15.csv ddr_labels.csv`; 12,522 gradable DDR photos; ~90,700 training photos) | 0.930 (59) | 0.920 / 89.6% / 74.4% | Paired vs exp13: +0.0013, 95% range -0.003 to +0.006, better in 69% of resamples: a tie on EyePACS validation, as expected (it cannot show DDR's camera diversity). Pre-set rule: NOT WORSE (lower bound -0.003 > -0.007), so DDR JOINS the recipe. No-skill 0.3695 (DDR's grade mix has more disease), so % of no-skill and train AUC are not comparable with earlier runs. Val loss lowest 0.1879 at 59, curve normal (0.913 at 27, plateau ~0.925-0.930 from 45). ~8.4 min/epoch (~8.5 h). |
| exp15 | as exp14 but DDR balanced to EyePACS's referable share (`ddr_labels_balanced.csv`: all grade 0-1 DDR photos + a seed-0 sample of the referable ones, 19.7% referable; ~8,590 DDR photos, ~86,750 training photos) | 0.930 (55) | 0.918 / 89.6% / 76.4% | Paired vs exp14: +0.0003, 95% range -0.004 to +0.005, better in 58% of resamples: a tie; pre-set rule NOT WORSE (lower bound -0.004 > -0.007), so balanced DDR is acceptable. No-skill 0.3399 (exp14 0.3695, EyePACS 0.339): the disease mix now matches EyePACS, as intended. Dropping ~3,900 sick DDR photos cost nothing visible on EyePACS validation. Whether it shrinks the camera shift needs a NEW external set (not Messidor-2). Slower: 141 img/s, ~10.5 min/epoch (GPU-bound, data waits 1%: heat or power mode). |
| exp16 | as exp15 but `--ema 0.9998` (averaged weights validated, saved and tested; live weights validated alongside) | 0.929 (55) | 0.926 / 90.2% / 74.6% | Deciding readout, averaged vs live weights of the SAME run: +0.0003, 95% range -0.002 to +0.003, better in 62% of resamples: check 1 NOT passed, so EMA does NOT join the recipe. Sanity vs exp15: -0.0014, range -0.006 to +0.002: not worse (lower bound > -0.007), barely. The averaged curve was much smoother (mean epoch-to-epoch change 0.0015 vs 0.0046 live; 0.0002 vs 0.0015 over epochs 45-60) and far ahead EARLY (0.845 vs 0.821 at epoch 1, 0.904 vs 0.888 at 16, 0.914 vs 0.899 at 30), but the cosine LR reaching zero already steadies the live weights, so at the end they meet (live best 0.9283 at 52). Useful for short runs or picking an epoch; nothing at the end of a full 60-epoch schedule. ~10.1 min/epoch, 147 img/s. |
| exp17 | as exp15 but `--aug strong` (camera-difference augmentation bundle) | 0.924 (52) | 0.917 / 89.9% / 71.7% | Readout A vs exp15: -0.0062, 95% range -0.011 to -0.001, better in 0% of resamples. analyze.py says tie (0.0062 < noise 0.007), but the pre-registered rule needed the lower bound > -0.007: FAILS, so exp17 is NOT scored on IDRiD and `--aug strong` does not join. Train/val gap small (0.939 vs 0.9235 at epoch 60). ~11.2 min/epoch, ~131 img/s, ~30% waiting for data (8 workers). |

Reading exp2-exp4: three different recipes all end at ~0.845 val AUC after 30 epochs, with train AUC = val AUC and
the curve still rising slowly when the cosine LR hits zero. The ordinal target did not help on real photos (the
synthetic advantage did not carry over); it stays the default because it is a tie and also gives a severity score
and a real P(referable). The limit is the setup itself (384 px, 30 epochs, ResNet-18), not the target.

Heat maps of exp4 (laptop): confident false alarms sat on bright, lesion-like spots in eyes labeled grade 0
(possibly other conditions, e.g. laser scars or drusen, or label noise, which caps the reachable AUC); confident
misses had almost no evidence (peak 0.03), and on 9464_right the model ignored visible dark blots and looked at the
black area outside the eye, next to the bright enhancement rim. Hence the `--tight-mask` and `--pool gem` switches.

Reading exp5: resolution did not break the ~0.85 ceiling either. In every run since exp2, train AUC = val AUC at
the end and the curve flattens as the LR decays, so the model is not fitting even the training images better: it is
under-trained or too small, not overfitting. exp6 (60 epochs) confirmed it: training length was the limit.
exp7 (tight mask) beat exp6 in a paired comparison, so the base recipe is now 512 px + `--tight-mask` + 60 epochs. exp7b (seed repeat) matched exp7 within 0.0001, so the old "~0.02 noise" rule of thumb was too cautious: with
paired comparisons, differences of ~0.01 can be real. Working rule: a change counts if `analyze.py` check 1 passes
and the gain exceeds `--noise-floor 0.007`. exp8 (GeM) passed narrowly and joins the recipe. Next, one change each
against exp8: ~~`--depth 34`~~ (exp9: tie, slower), lower `--dropout`/`--wd`, more diverse training data (APTOS/DDR in the train split only). (On the tiny synthetic set GeM had looked slower than avg pooling; on real photos it was faster and better.)
Gains so far: +0.020 (60 epochs), +0.016 (tight mask), +0.008 (GeM), 0.000 (ResNet-34): the recipe is close to its
limit. Freeze candidate: the exp8 recipe (512 px, tight mask, 60 epochs, GeM, ResNet-18, ordinal target).
Free tricks on exp8 (analyze.py, validation, paired vs exp8 alone at 0.896 / spec 61.8%):
- `--ensemble` exp8 + exp9: 0.901 (+0.005, range +0.002 to +0.008), spec 64.8%.
- `--both-eyes`: 0.917 (+0.021, range +0.016 to +0.026), spec 70.6%; w = 0.45 chosen on a smooth, flat peak
  (0.40-0.50 all ~0.917), so the choice barely matters. The biggest single gain since 60 epochs.
- `--ensemble --both-eyes` (exp8 + exp9, w = 0.40): **0.920** (+0.024, range +0.019 to +0.030), spec 71.6%.
DECISION (made on validation, before touching test): the frozen Stage 1 system is the exp8 + exp9 ensemble with
both-eyes blending (w = 0.40, cutoff for 90% sensitivity, all chosen on validation). Its official test result
comes from one run of `python analyze.py runs\exp8 runs\exp9 --ensemble --both-eyes --final-test`.

## Stage 1 result (frozen)

System: ensemble of exp8 + exp9 (512 px, tight mask, 60 epochs, GeM, ordinal target; ResNet-18 and ResNet-34),
each eye's score blended with its fellow eye's (w = 0.40), cutoff for 90% sensitivity; all chosen on validation.
Test set, evaluated once (5,268 eyes, 95% ranges by patient bootstrap):

| | AUC | Sensitivity | Specificity |
|---|---|---|---|
| Validation (choices made here) | 0.920 | 90.0% | 71.6% |
| **Test (official, touched once)** | **0.915** [0.900-0.928] | **89.9%** [87.6-92.0%] | **71.7%** [69.8-73.6%] |

Validation to test dropped only 0.005 AUC and specificity held, so the choices generalize within EyePACS.
From exp1: test AUC 0.638 -> 0.915; healthy eyes cleared at ~90% sensitivity 23% -> 72%. This is the benchmark
Stage 2 must beat. Not yet known: performance on other hospitals' photos (Stage 4).

## Stage 2a decision (made on validation, before touching test)

Candidates fixed in advance (two only, to limit optimism from trying many combinations on validation), with the rule
"if B is within ~0.003 of A, take A: one model is simpler and twice as fast":
- A: exp10 + `--both-eyes`: val AUC **0.924**, spec 73.1% at 90% sens (w = 0.40, flat peak 0.35-0.50 at 0.923-0.924).
- B: exp10 + exp9 `--ensemble --both-eyes`: val AUC 0.926, spec 74.0% (w = 0.40). +0.0018 over A: under the margin.
DECISION: the Stage 2a system is **A**: exp10 alone (pretrained ResNet-18 + GeM), each eye's score blended with its
fellow eye's (w = 0.40), cutoff for 90% sensitivity, all chosen on validation. It beats the frozen Stage 1 system on
validation (0.924 vs 0.920, spec 73.1% vs 71.6%) with one model instead of two. Official test result: one run of
`python analyze.py runs\exp10 --both-eyes --final-test` (recorded below, not used to choose anything).

TTA on exp10 (`tta.py`, 8 orientations, validation only; plain view reproduced 0.9047 exactly): 0.9115, paired vs
exp10 +0.0069, 95% range +0.004 to +0.010, better in 100% of resamples (check 1 passed). Check 2 (training luck) does
not apply: TTA reuses the SAME weights, so no seed noise enters the difference. Repeated on two other models
(plain views again reproduced their runs exactly): exp8 0.8961 -> 0.9014 (+0.0053, spec 61.8% -> 65.9%), exp9
0.8959 -> 0.9033 (+0.0074, spec 67.1%). Three models, three gains of +0.005 to +0.007: TTA is a confirmed,
general improvement and joins the standard tricks (tta.py, then --both-eyes). With `--both-eyes`: **0.929** (w = 0.40), spec 75.1% (vs 0.924 / 73.1%).
Not test-evaluated: bundle with the 768 px run (exp11) into one next system and one test pass, rather than spending
a test evaluation on each small trick.

## Stage 2a v2 decision (made on validation, before touching test)

Candidates fixed in advance (after the TTA check, before exp11 finished), same "within ~0.003, take the simpler" rule:
- C1: exp10 + TTA + `--both-eyes`: val AUC **0.929**, spec 75.1% (w = 0.40).
- C2: exp11 (768 px) + TTA + `--both-eyes`, ONLY if exp11 first passed the paired check vs exp10. It did not (tie), so
  C2 is out; its TTA-only val AUC (0.914 vs exp10's 0.9115, +0.0025) would not have cleared the margin either.
DECISION: the Stage 2a v2 system is **C1**: exp10 (512 px, pretrained ResNet-18 + GeM), each eye scored in the 8
orientations and averaged (tta.py), then blended with the fellow eye (w = 0.40), cutoff for 90% sensitivity, all
chosen on validation. Official test result: one run of `python tta.py --run runs\exp10 --images
...\processed_512_enhanced_tight --split test`, then `python analyze.py runs\exp10_tta --both-eyes --final-test`. Recorded below.

## Stage 2a v2 result (frozen)

Test set, evaluated once (5,268 eyes, 95% ranges by patient bootstrap):

| System (test, each touched once) | AUC | Sensitivity | Specificity | Models x views |
|---|---|---|---|---|
| Stage 1: exp8 + exp9, both eyes | 0.915 [0.900-0.928] | 89.9% [87.6-92.0%] | 71.7% [69.8-73.6%] | 2 x 1 |
| Stage 2a: exp10, both eyes | 0.921 [0.907-0.934] | 89.9% [87.6-92.2%] | 71.9% [70.0-73.7%] | 1 x 1 |
| Stage 2a v2 validation (choices made here) | 0.929 | 90.0% | 75.1% | 1 x 8 |
| **Stage 2a v2: exp10 + TTA, both eyes** | **0.925** [0.912-0.937] | **90.3%** [88.1-92.5%] | **73.5%** [71.6-75.3%] | **1 x 8** |

Validation to test dropped 0.004 AUC, as in the earlier systems: the choices generalize within EyePACS. Versus
Stage 2a on test: +0.004 AUC and +1.6 points of specificity at the same ~90% sensitivity (about 16 more healthy eyes
cleared per 1,000). The test ranges overlap, so the proof that TTA helps is the validation evidence (4 models,
+0.005 to +0.007 each), not this single test comparison. Cost: 8 forward passes per photo (still one model, ~0.1 s
per eye on the laptop GPU). This is the benchmark for the next improvement (more labeled data).


## Stage 2a result (frozen)

Test set, evaluated once (5,268 eyes, 95% ranges by patient bootstrap):

| | AUC | Sensitivity | Specificity | Models |
|---|---|---|---|---|
| Stage 1 frozen (exp8 + exp9, both eyes), test | 0.915 [0.900-0.928] | 89.9% [87.6-92.0%] | 71.7% [69.8-73.6%] | 2 |
| Stage 2a validation (choices made here) | 0.924 | 90.0% | 73.1% | 1 |
| **Stage 2a test (official, touched once)** | **0.921** [0.907-0.934] | **89.9%** [87.6-92.2%] | **71.9%** [70.0-73.7%] | **1** |

Validation to test dropped only 0.003 AUC, so the choices generalize within EyePACS. Versus Stage 1 on test: +0.006
AUC, same sensitivity, specificity +0.2 points, with ONE model instead of two (half the compute per photo). The test
ranges overlap, so on test alone this is "at least as good, simpler", not a proven gain; the proven gain is the paired
validation check (exp10 vs exp8: +0.0086, both checks passed). This is the new benchmark for later stages.

## Next: more labeled data (exp12)

Evidence: size (exp9) and resolution (exp11) gave nothing, the train-val gap keeps growing (exp11: 0.936 vs 0.907),
so the limit is the number of labeled photos. Source: `testLabels15.csv`, the published grades of the 53,576
EyePACS 2015 test photos (from the Kaggle mirror c7934597/resized-2015-2019-diabetic-retinopathy-detection,
`labels/`; keep it in `retina-data\data`, never in the repo). Checked: 53,576 unique `N_left/N_right` names, both
eyes for each of 26,788 patients, 0 patients shared with trainLabels.csv (so none with our val/test), grade mix
73.8/7.0/14.7/2.3/2.3% vs train 73.5/7.0/15.1/2.5/2.0%. The same photos were used UNLABELED in pretraining (pre1).
Authenticity check DONE (`check_labels.py`, exp10, 5,000 random photos, all 53,576 have a photo): AUC 0.9014 vs
exp10's own val 0.9047; at its val cutoff sens 91.0% / spec 64.3% (val: 90.0 / 66.0); mean score by grade
-1.32 / -0.68 / +1.66 / +3.86 / +5.15 (val: -1.34 / -0.99 / +1.64 / +4.04 / +5.03): genuine, same grading.
(Also an independent check that exp10 generalizes: 0.901 on 5,000 eyes it never saw labeled, in line with its
test AUC 0.903.) Plan: (1) done; (2) exp12 = exp10 recipe +
`--extra-labels ...\testLabels15.csv --extra-images ...\processed_512_enhanced_tight_unlabeled` (~78k training
photos, ~3x longer epochs); (3) paired vs exp10; (4) TTA + both eyes vs the frozen 0.929 (val) / 0.925 (test).

## Next system decision: candidates (fixed after exp12 finished, BEFORE its TTA / both-eyes numbers)

Precondition: exp12 must pass the paired check vs exp10 (`analyze.py runs\exp10 runs\exp12 --noise-floor 0.007`);
otherwise C1 (the frozen Stage 2a v2 system) stays. Then, rule "within ~0.003, take the simpler":
- D1: exp12 + TTA + `--both-eyes` (one model, like C1). Must beat C1's validation 0.929 to replace it.
- D2: ensemble exp12_tta + exp10_tta + `--both-eyes` (two models). Taken only if >= 0.003 above D1.
The winner gets one test pass (`tta.py --split test` for exp12, then `analyze.py ... --final-test`).

Results (validation): exp12 passed the paired check (+0.0195). D1 = **0.944** (w = 0.40, flat peak 0.35-0.45 at
0.944), spec 83.3% (vs C1 0.929 / 75.1%). D2 = 0.942, spec 81.6%: BELOW D1, so averaging in the weaker exp10 only
dilutes exp12. Both-eyes added +0.015 on top of exp12 + TTA (vs +0.017 on exp10): still large, a little smaller.
DECISION: the next system ("Stage 2 v3") is **D1**: exp12 (pretrained ResNet-18 + GeM, 512 px, trained on
78k labeled photos) + 8-view TTA + fellow-eye blend (w = 0.40), cutoff for 90% sensitivity, all chosen on
validation. Official test: `python tta.py --run runs\exp12 --images ...\processed_512_enhanced_tight --split
test`, then `python analyze.py runs\exp12_tta --both-eyes --final-test` (once). Recorded below.

## Stage 2 v3 result (frozen)

Test set, evaluated once (5,268 eyes, 95% ranges by patient bootstrap):

| System (test, each touched once) | AUC | Sensitivity | Specificity | Training labels |
|---|---|---|---|---|
| Stage 1: exp8 + exp9, both eyes | 0.915 [0.900-0.928] | 89.9% [87.6-92.0%] | 71.7% [69.8-73.6%] | 25k |
| Stage 2a v2: exp10 + TTA, both eyes | 0.925 [0.912-0.937] | 90.3% [88.1-92.5%] | 73.5% [71.6-75.3%] | 25k |
| Stage 2 v3 validation (choices made here) | 0.944 | 90.0% | 83.3% | 78k |
| **Stage 2 v3: exp12 + TTA, both eyes** | **0.936** [0.923-0.947] | **88.0%** [85.5-90.5%] | **83.3%** [81.7-84.7%] | **78k** |

AUC (threshold-free): +0.011 over Stage 2a v2, the largest system-level gain since Stage 1. Validation to test dropped
0.008 AUC, more than the earlier 0.003-0.005 (expected somewhat: the bigger the validation gain, the more of it can be
selection luck). The operating point moved: the cutoff chosen on validation for 90% sensitivity caught 88.0% of sick
test eyes (range 85.5-90.5%, so 90% is inside it) and cleared 83.3% of healthy ones. Part of the specificity jump
(+9.8 points) is that trade-off, so judge the gain by AUC, not by specificity alone. Open question, to settle on
VALIDATION and external data (Stage 4), never by retuning on this test set: a cutoff chosen for exactly 90% on 5,268
validation eyes lands ~2-3 points either side on new eyes; a screening program that needs >= 90% would pick a more
cautious cutoff (e.g. one that keeps 90% at the low end of a validation bootstrap).

## Stage 2 v4 decision (made on validation, before touching test)

Rule fixed BEFORE exp12b's results: the ensemble E1 (exp12_tta + exp12b_tta, `--ensemble --both-eyes`) replaces D1 only
if it beats D1's validation 0.944 (0.9441) by >= 0.003, i.e. >= 0.9471. Result: E1 = **0.9473** (w = 0.40, flat
0.35-0.45 at 0.947), spec 84.5% (D1: 83.3%). It passes by 0.0002: a pass under the rule, but the thinnest possible
one, so expect the test result to be about the same as D1's, not clearly better. Two equal-quality seeds were the
case where ensembling should help (unlike D2, where the weaker exp10 diluted exp12).
DECISION: the Stage 2 v4 system is **E1**: exp12 + exp12b (same recipe, seeds 42/43), each eye scored in 8
orientations per model, the two models' scores standardized on validation and averaged, blended with the fellow eye
(w = 0.40), cutoff for 90% sensitivity, all chosen on validation. Cost: 2 models x 8 views per eye.
Official test: `python tta.py --run runs\exp12b --images ...\processed_512_enhanced_tight --split test`, then
`python analyze.py runs\exp12_tta runs\exp12b_tta --ensemble --both-eyes --final-test` (once; exp12_tta's test
scores already exist from the v3 test pass and are reused unchanged).
Test-set budget: this is the 5th system scored on the same 5,268 test eyes (each once). Every look, even at different
systems, makes the test set a little less "fresh"; after this, the next confirmation should come from external data
(Messidor-2, Stage 4), not from this test set. Recorded below.

## Stage 2 v4 result (frozen, current best)

Test set, evaluated once (5,268 eyes, 95% ranges by patient bootstrap):

| System (test, each touched once) | AUC | Sensitivity | Specificity | Models x views |
|---|---|---|---|---|
| Stage 1: exp8 + exp9, both eyes | 0.915 [0.900-0.928] | 89.9% [87.6-92.0%] | 71.7% [69.8-73.6%] | 2 x 1 |
| Stage 2 v3: exp12 + TTA, both eyes | 0.936 [0.923-0.947] | 88.0% [85.5-90.5%] | 83.3% [81.7-84.7%] | 1 x 8 |
| Stage 2 v4 validation (choices made here) | 0.947 | 90.0% | 84.5% | 2 x 8 |
| **Stage 2 v4: exp12 + exp12b + TTA, both eyes** | **0.941** [0.929-0.951] | **88.6%** [86.2-91.0%] | **84.4%** [82.9-85.7%] | **2 x 8** |

Validation to test dropped 0.006 AUC. Versus v3 on test: +0.005 AUC, +0.6 points of sensitivity, +1.1 of specificity,
for twice the compute; the ranges overlap heavily, so "about the same or slightly better", as expected from a
validation pass by 0.0002. From exp1 (test 0.638, 23% of healthy eyes cleared) to 0.941 and 84%, all from scratch.
Pattern to note: both v3 and v4 landed BELOW 90% sensitivity on test (88.0%, 88.6%) with cutoffs chosen for 90.0% on
validation (earlier systems: 89.9-90.3%). Two systems are not proof of a bias, but it makes the cautious-cutoff
question (see v3) the first thing to settle on validation before Stage 4. This test set has now been used by 5
systems: the next confirmation comes from external data (Messidor-2).

## Stage 4 plan (fixed BEFORE any Messidor-2 photo is scored)

Data: Messidor-2 (ADCIS; 874 patients, 1,748 photos: 1,058 .png + 690 .jpg, all in `messidor2\IMAGES`), with the
adjudicated grades of Krause et al. 2018 (`messidor_data.csv`, Kaggle google-brain) and the ADCIS pairing file
(`messidor-2.csv`). Kept in `%USERPROFILE%\retina-data\messidor2`, never in the repo; research/education use only,
no redistribution; cite Krause et al. and the Messidor program partners. TEST ONLY: never trained on, never used to
choose anything.
System: the frozen Stage 2 v4 system (exp12_tta + exp12b_tta, both eyes w = 0.40), unchanged.
Primary result: AUC for moderate-or-worse DR (adjudicated grade >= 2, the definition the model was trained on),
95% range by patient bootstrap. Operating points: the standard and the cautious cutoff, both fixed on validation.
Secondary: AUC for "grade >= 2 OR macular edema" (common in published Messidor-2 benchmarks; our model never saw a
DME label, so expect it lower); per-grade referral shares; per-patient numbers.
Steps: (1) `preprocess.py --src ...\messidor2\IMAGES --dst ...\messidor2\processed_512_enhanced_tight --size 512
--enhance --tight-mask`; (2) `external_test.py --tta-runs runs\exp12_tta runs\exp12b_tta --images ... --grades ...
--pairs ... --out runs\messidor2_v4`, once; (3) record the numbers here, whatever they are.
Expectation (stated in advance): some drop from EyePACS is normal for a new camera/population; published from-scratch
models often lose several points of AUC. A large drop would point to camera/preprocessing differences, and the fix
would be more diverse TRAINING data (e.g. DDR), never tuning on Messidor-2. Recorded below.

## Stage 4 result: Messidor-2, external, scored once (frozen Stage 2 v4 system)

`runs\messidor2_v4` (external_results.json, external_predictions.csv). 1,744 gradable photos of 874 patients (4
ungradable left out), 457 referable (adjudicated grade >= 2, 26%). Cutoffs fixed on EyePACS validation before scoring:
standard +0.0321, cautious -0.0391 (on validation: sens 91.8%, spec 81.0%). 95% ranges by patient bootstrap.

| Messidor-2 (external) | AUC | Sensitivity | Specificity | Share of photos referred |
|---|---|---|---|---|
| Standard cutoff | **0.951** [0.937-0.963] | 97.6% [95.8-98.9%] | 62.5% [58.9-66.1%] | 53.2% |
| Cautious cutoff | (same) | 98.2% [96.9-99.3%] | 57.0% [53.2-60.5%] | 57.5% |
| For comparison: EyePACS test (v4, standard) | 0.941 [0.929-0.951] | 88.6% | 84.4% | |

Secondary: AUC for "grade >= 2 OR macular edema" 0.952 (the model never saw a DME label, yet ranks those eyes as
well). Referred by true grade (standard): grade 0 31.9%, 1 58.5%, 2 96.8%, 3 100%, 4 100%. Per patient (either eye
flagged): sens 96.3%, spec 62.9%.
Reading: (1) RANKING transfers: AUC 0.951 is not a drop from EyePACS; part of it is cleaner labels (adjudicated by a
retina-specialist panel, vs one EyePACS grader), so the two AUCs are not directly comparable. (2) The CUTOFF does not
transfer: scores run higher on Messidor-2 photos (other camera, other population), so the EyePACS cutoff refers
over half the photos: sensitivity rises to ~98% while specificity falls from ~84% to ~62% (31.9% of grade-0 eyes
referred). Discrimination generalizes, calibration does not: a real deployment would set its cutoff on a separate
local calibration sample from the new site (never on the test photos), or reduce the shift with more diverse
training cameras (DDR, APTOS). The cautious cutoff was not needed here (sensitivity already ~98%).
Context (published, not directly comparable: much larger training sets and ImageNet-pretrained networks): Gulshan
et al. 2016 AUC 0.990; Abramoff et al. 2016 (IDx-DR) AUC 0.980, sens 96.8%, spec 87.0%; Krause et al. 2018 AUC 0.986.
This project: 0.951 from scratch, 78k labeled photos, one laptop GPU.
Messidor-2 is now USED: never rescore it to choose anything; a future system can be scored on it once more only as
an additional report (each new system scored once), and its numbers must never steer training choices.

## Next: DDR as extra training data (exp14), plan fixed BEFORE any DDR run

Why: on EyePACS alone the recipe is near its limit (size, 768 px, weight decay: ties), more labeled photos gave the
biggest gain (+0.0195), and Messidor-2 showed that the model's scores shift with a new camera. DDR (Li et al. 2019:
13,673 photos, 147 hospitals in 23 Chinese provinces, many cameras; grade 5 = ungradable, dropped) adds both more
labels and camera diversity. TRAINING only; kept in `%USERPROFILE%\retina-data\ddr`, labels CSV in
`retina-data\data`, never in the repo; follow its license.
Steps: (1) `convert_ddr.py` -> `ddr_labels.csv`; (2) `preprocess.py --src <train> <valid> <test> --dst
...\processed_512_enhanced_tight_ddr --size 512 --enhance --tight-mask`; (3) `check_labels.py --run runs\exp12` on
DDR: a sanity check that photos and grades line up (expected below EyePACS's ~0.92, since other graders and
cameras; clearly above 0.5 is enough); (4) exp14 = exp13 (`--wd 0.1`) + DDR as a second extra dataset, ONE change
vs exp13; (5) `analyze.py runs\exp13 runs\exp14 --noise-floor 0.007`.
Decision rule (fixed now): validation is pure EyePACS, which cannot show DDR's main expected benefit (other cameras).
So DDR joins the recipe if exp14 is NOT WORSE than exp13 on validation: the paired difference's 95% range must not go
below -0.007 (the noise floor). A clear gain (both checks passed) is a bonus. If it is worse, DDR is left out.
Messidor-2 is used and must not steer this choice; a future system with DDR may be scored on it once, as a report.
Results: `check_labels.py --run runs\exp12` on 5,000 of the 12,522 gradable DDR photos (exp12 never saw DDR): AUC
**0.951**, at exp12's EyePACS cutoff sens 93.5% / spec 79.0%, mean score by grade -1.97 / +0.13 / +3.13 / +6.31 /
+7.54 (sample grade mix 50.5 / 4.8 / 35.7 / 1.7 / 7.2%: much more disease than EyePACS, very few "mild"; DDR's mild
eyes score near 0, above EyePACS's mild -0.99, a grading-convention difference). So: genuine labels, AND an informal
second external check of a single EyePACS model on Chinese hospital photos: ranking 0.951 like Messidor-2, with a
smaller cutoff shift (spec 79% vs 62.5% on Messidor-2). DDR is training data from now on, never a test.
exp14 vs exp13: +0.0013 [-0.003, +0.006] -> not worse -> DDR joins the recipe (base recipe now: exp13 + DDR).

## Report plan: does DDR reduce the camera shift? (fixed BEFORE scoring; report only, decides nothing)

The DDR decision is already made (exp14 vs exp13: not worse, DDR joins). This only measures what DDR was meant to
help and EyePACS validation cannot see: behavior on another hospital's photos. Two new single-model systems, each
scored on Messidor-2 ONCE with `external_test.py`, everything else equal:
- S13 = exp13 (no DDR) + 8-view TTA + both eyes; S14 = exp14 (+ DDR) + 8-view TTA + both eyes.
- w and both cutoffs come from each run's own EyePACS validation, as always.
Readouts: (1) specificity at the standard cutoff (the shift: v4 had 62.5%; a smaller shift = higher specificity at
similar sensitivity); (2) share of photos referred; (3) AUC (ranking). Hypothesis: S14 shows a smaller shift than S13.
Messidor-2 is then used by 3 systems (v4, S13, S14), each once; none of these numbers may steer training choices.

Results (each scored once; TTA on validation: exp14 0.9297 -> 0.9320, +0.0024, the smallest TTA gain so far):

| Messidor-2, single model + TTA + both eyes | AUC | Sens (standard) | Spec (standard) | Referred | Grade 0 referred |
|---|---|---|---|---|---|
| S13 (exp13, no DDR) | 0.952 [0.938-0.963] | 98.0% | 59.0% | 56.0% | 35.7% |
| S14 (exp14, + DDR) | **0.964** [0.952-0.972] | 99.8% | **43.0%** | 68.2% | 51.1% |

(Cautious cutoff: S13 98.5% / 52.6%; S14 100.0% / 35.1%. "grade >= 2 or DME" AUC: 0.953 / 0.964.)
HYPOTHESIS REFUTED for the shift: with DDR the EyePACS cutoff refers MORE Messidor-2 photos (68% vs 56%; half of
the grade-0 eyes), so the shift got worse, not better. But RANKING improved (+0.012 AUC). Likely reason: DDR is ~45%
referable vs ~19% in EyePACS, and its photos come from other cameras, so the model can learn "non-EyePACS-looking
photo -> more likely sick" (a source/prevalence shortcut); Messidor-2 photos then score higher overall. DDR's own
grading also puts "mild" eyes higher (see the DDR check). Practical reading: on a new site the cutoff must be set
locally anyway (calibration does not transfer), and then ranking (AUC) is what matters, which DDR improved.
These numbers were generated on Messidor-2, so they may suggest hypotheses (e.g. balance DDR's grade mix / prevalence
to EyePACS's when sampling it) but cannot confirm them: testing such a fix needs ANOTHER untouched external set.

## exp15 plan: DDR balanced to EyePACS's disease rate (fixed BEFORE the run)

Hypothesis (generated on Messidor-2, so Messidor-2 cannot confirm it): DDR's high referable share (~45% vs EyePACS
~19.7%) plus its different cameras teaches a source shortcut that pushes all non-EyePACS photos up. Fix to test:
keep all gradable non-referable DDR photos (grades 0-1) and a random sample (seed 0) of the referable ones, so that
DDR's referable share equals EyePACS training's 19.7% (`ddr_labels_balanced.csv`, made by a one-line pandas command).
exp15 = exp14 with `ddr_labels_balanced.csv` instead of `ddr_labels.csv`: ONE change.
Readouts: (1) EyePACS validation, paired vs exp14 (`analyze.py runs\exp14 runs\exp15 --noise-floor 0.007`): must
be NOT WORSE (95% range lower bound > -0.007), it throws away ~3,900 sick DDR photos; (2) the real question (does the
shift shrink?) can only be answered on a NEW external set never used before (e.g. IDRiD or APTOS, chosen and frozen
before scoring S14 and S15 on it once each). Messidor-2 must not be used to judge exp15.

## APTOS 2019 external check of exp15 (plan fixed BEFORE any APTOS photo is downloaded or scored)

Data: APTOS 2019 Blindness Detection (Kaggle; Aravind Eye Hospital, India), its TRAIN set only: 3,662 photos with
DR grades 0-4 (`trainLabels19.csv`, columns id_code,diagnosis, from the labels mirror; the photos from the official
competition `train_images`, not resized copies). Known grade mix ~49/10/27/5/8% (~41% referable). TEST ONLY, never
trained on, never used to choose anything; kept in `%USERPROFILE%\retina-data\aptos`, never in the repo; follow the
competition's rules. No patient/eye information, so no both-eyes blend; each photo is its own patient.
Systems (each scored ONCE, single model + 8-view TTA, no both-eyes, cutoffs from EyePACS validation):
- S14 = exp14_tta (all of DDR); S15 = exp15_tta (DDR balanced to EyePACS's referable share).
Primary readout: specificity at the standard cutoff and share of photos referred (the shift), read together with
sensitivity. Prediction: S15 shows the smaller shift (higher specificity at similar sensitivity). If S15 is no better,
the source/prevalence explanation of the Messidor-2 shift is weakened. Secondary: AUC (ranking).
Steps: (1) check counts only (3,662 labels, all photos present; no scoring); (2) `preprocess.py --src
...\aptos\train_images --dst ...\aptos\processed_512_enhanced_tight --size 512 --enhance --tight-mask`; (3)
`external_test.py` once for exp14_tta (`--out runs\aptos_s14`) and once for exp15_tta (`--out runs\aptos_s15`);
(4) record the numbers here, whatever they are. Do not run check_labels.py on APTOS: that would be an extra look.

Results (each system scored ONCE; `runs\aptos_s14`, `runs\aptos_s15`). Deviation from the plan: the grades came from the
competition's own `train.csv` (same columns `id_code,diagnosis`, 3,662 rows), not the labels mirror's `trainLabels19.csv`.
Counts checked first: 3,662 labels, 3,662 unique ids, all photos present; preprocessed with 0 failures. 1,487 referable
(40.6%). exp15's TTA on validation (made for this check): 0.9299 -> 0.9316 (+0.0016). No both-eyes (no pairing).

| APTOS 2019 (external), single model + TTA | AUC | Sens (standard) | Spec (standard) | Referred | Grade 0 referred | Grade 1 referred |
|---|---|---|---|---|---|---|
| S14 (exp14, all of DDR) | 0.965 [0.960-0.970] | 100.0% | 65.2% [63.2-67.2%] | 61.3% | 21.6% | 99.5% |
| S15 (exp15, DDR balanced) | **0.973** [0.969-0.978] | 100.0% | **72.0%** [70.1-73.9%] | 57.2% | 13.4% | 99.2% |

(Cautious cutoff: S14 100.0% / 62.2%; S15 100.0% / 70.3%. Cutoffs from EyePACS validation: S14 standard -0.0918,
S15 -0.0744.)
PREDICTION CONFIRMED: S15 shows the smaller shift: +6.8 points of specificity at the same (100%) sensitivity, the 95%
ranges do not overlap, 4 points fewer photos referred, and grade-0 false alarms nearly halved (21.6% -> 13.4%). This
supports the source/prevalence-shortcut explanation of the Messidor-2 shift (generated there, confirmed here on an
untouched set). Ranking also improved (+0.008 AUC, secondary). The shift itself is NOT gone: the EyePACS cutoff still
catches 100% of sick APTOS photos, so scores still run high on new cameras.
Where the remaining false alarms come from: almost all APTOS "mild" (grade 1) photos are referred (99%) by BOTH
systems, ~60% of S15's false alarms. Grade 0 alone: specificity 86.6% (S15), close to EyePACS. Likely a grading-
convention difference (as seen in DDR's check, where mild eyes scored near 0, far above EyePACS's mild) plus the shift,
not something to tune away on APTOS.
Caveats: APTOS has no patient IDs, so both eyes of one person count as two "patients" (ranges a little too narrow), and
APTOS is known to contain near-duplicate photos. APTOS is now USED by 2 systems: never rescore it to choose anything.
It chose nothing here: the exp15 recipe was already the base of exp16 before APTOS was scored.

## Scoring-size check (plan fixed BEFORE any photo is scored at another size; validation only)

Why: training crops a random 85-100% of each photo's area and stretches it to 512 px (`RandomResizedCrop` in
data.py), so lesions look 0-8% bigger in training (~4% on average) than at scoring time, when the whole photo is
resized to 512. Scoring slightly larger (upsampling the 512 px files) may undo that mismatch with the SAME weights
(Touvron et al. 2019, FixRes). Like TTA, no training and no seed noise: only check 1 (paired range) applies.
Models: exp12, exp12b, exp14 (their 512 px `_tta` folders are the baselines, already scored). Sizes: 544 and 576
only (544 ~ the average training zoom, 576 brackets it from above). `tta.py --run runs\expN --images ... --eval-size S`
(validation only), then `analyze.py runs\expN_tta runs\expN_tta_sS`.
Rule: a size joins the standard tricks only if its paired gain over 512 has a 95% range above 0 for ALL three models;
if both sizes pass, take the larger average gain. Choosing between 2 sizes on validation adds a little optimism, so
expect a small part of the gain to shrink on new eyes. The pre-registered APTOS check stays at 512 px either way
(its plan was fixed before this), and no test set or external set is scored for this check.

Results (validation, 8-view TTA, paired vs the same model at 512 px; spec at the 90%-sensitivity cutoff):

| Model | 512 px | 544 px: B - A [95% range] | 576 px: B - A [95% range] | Plain view only, 512 -> 544 |
|---|---|---|---|---|
| exp12 | 0.9293 / 74.3% | +0.0004 [-0.002, +0.003], 77.8% | -0.0000 [-0.004, +0.003], 77.9% | +0.0017 |
| exp12b | 0.9327 / 76.6% | +0.0016 [-0.001, +0.004], 76.5% | +0.0012 [-0.003, +0.005], 78.5% | +0.0016 |
| exp14 | 0.9320 / 76.8% | +0.0026 [0.000, +0.005], 78.1% | +0.0009 [-0.002, +0.004], 78.4% | +0.0024 |

VERDICT under the rule: NEITHER size joins (544 passes check 1 on one model of three, 576 on none). The direction
is consistent but small: 544 beats 512 on all three models (mean +0.0015 with TTA, +0.0019 for the plain view),
and 576 is smaller again, so the mismatch is real but near 544 and worth only ~0.002 AUC. TTA already removes
part of it (TTA gains shrink at 544). Kept as an option (`--eval-size`), not a standard trick; it could be
bundled with another small change later, never chosen again on these validation eyes alone.

## exp16 plan: weight averaging (--ema), fixed BEFORE the run

exp16 = exp15 + `--ema 0.9998` (average over ~5,000 updates, ~2 epochs): ONE change. Why: in the last 15 epochs
of exp12/exp13/exp15 val AUC still jumps 0.003-0.005 epoch to epoch, so the best epoch is partly a lucky pick;
averaged weights usually land in a flatter, steadier spot. Cost: one extra validation pass per epoch (~+20 s).
Readouts: (1) DECIDES: averaged vs live weights of the SAME run (`analyze.py runs\exp16\live runs\exp16`): EMA
joins the recipe if the 95% range is above 0 (check 1; no seed noise, training was identical; both best epochs are
picked on validation, and the jumpier live curve gets MORE max-of-noise optimism, so this is conservative for EMA).
(2) Sanity: exp16 vs exp15 (`--noise-floor 0.007`) must be NOT WORSE. Also watch: the averaged curve should be
smoother than the live one in history.json (`val_auc` vs `val_auc_live`).
Results: (1) averaged 0.9286 (epoch 55) vs live 0.9283 (epoch 52): +0.0003 [-0.002, +0.003], 62% of resamples:
EMA does NOT join the recipe (the option stays in train.py, off by default). (2) exp16 vs exp15: -0.0014
[-0.006, +0.002]: not worse. Curve: averaged much smoother and far ahead early (epoch 16: 0.904 vs 0.888), equal
by the end, because the cosine schedule's last epochs already average out the noise. Base recipe stays exp15.
Test (recorded, not used): 0.926 / 90.2% / 74.6% (exp15: 0.918 / 89.6% / 76.4%).

## exp17 + IDRiD plan: camera-robust augmentation, fixed BEFORE any IDRiD photo is downloaded or scored

Why: every external set so far (Messidor-2, APTOS) ranks well (AUC 0.95-0.97) but scores run HIGH on new cameras,
so the EyePACS cutoff refers too many healthy eyes (APTOS S15: spec 72.0% at 100% sens). Balancing DDR (exp15)
shrank the shift; the next lever is teaching the model to ignore camera differences: sharpness, compression,
noise, residual colour and contrast. Messidor-2 and APTOS are used, so judging this needs a NEW untouched set.

External set: IDRiD (Porwal et al. 2018; Eye Clinic, Nanded, India; one camera, Kowa VX-10 alpha, 4288x2848 px),
"B. Disease Grading": 516 photos (413 train + 103 test folders; BOTH are used as external test, NEVER trained on),
DR grade 0-4 and DME risk 0-2 per photo. Licence: CC BY 4.0 (IEEE DataPort DOI 10.21227/H25W98; free IEEE
login, the user downloads it); cite Porwal et al. Kept in `%USERPROFILE%\retina-data\idrid`, never in the repo.
No patient or eye information: each photo is its own patient, no both-eyes blend (as APTOS).
Expected size (from the dataset paper, checked in step 1): ~323 referable (~63%), ~193 not referable, only ~25 grade 1.
So specificity rests on ~193 photos: a 95% range of about +-6 points for one system. Two systems compared
UNPAIRED would need ~13 points to separate; hence the paired comparison below (same photos, resampled together).

The change, exp17 = exp15 + `--aug strong` (ONE switch, a bundle; its parts are NOT tested one by one, so no
extra looks at validation or IDRiD). Built in `data.py`, hand-written where torchvision has no transform, applied
to the training photos only, after the existing geometric steps:
- ColorJitter brightness 0.4, contrast 0.4, saturation 0.3, hue 0.02 (now 0.2 / 0.2 / 0.1 / 0).
- Random gamma 0.7-1.4 (p 0.5): different camera exposure curves.
- Gaussian blur, sigma 0.1-1.5 (p 0.3): softer optics, slight defocus.
- Down-then-up resize to 50-100% of the size (p 0.3): lower-resolution cameras.
- JPEG re-compression, quality 30-90 (p 0.3): APTOS and Messidor-2 .jpg photos vs EyePACS's.
`--aug standard` (default) must stay bit-identical to today (checked on CPU, as for --ema/--accum); selftest.py
gets a 2-epoch `--aug strong` run. Speed: `bench.py` before the run (blur/JPEG cost CPU; data waits are ~1% now).
Caveat stated now: training photos are `--enhance`d (local average colour subtracted), which already removes much
of the colour/illumination difference, so the expected gain is from sharpness/compression/noise more than colour.

Steps (in order):
(1) Code: `--aug strong`, selftest, bit-identity check of `--aug standard`, bench. PR, merged before the run.
(2) `compare_external.py A B`: a small paired comparison of two `external_test.py` folders scored on the SAME photos
    (patient bootstrap of the differences in AUC, sensitivity and specificity at each system's own standard cutoff).
    Self-check before IDRiD: on `runs\aptos_s14` vs `runs\aptos_s15` it must reproduce each folder's own
    external_results.json numbers (APTOS is used: this re-reads finished outputs and chooses nothing).
(3) Train exp17 (~10-11 h). Readout A, EyePACS validation: `analyze.py runs\exp15 runs\exp17 --noise-floor 0.007`;
    must be NOT WORSE (lower bound > -0.007), else stop: exp17 is not scored on IDRiD and IDRiD stays untouched.
    Then `tta.py --run runs\exp17` (validation only).
(4) IDRiD, only after (1)-(3): download; count check only (516 labels, all photos present, grade mix; no scoring);
    labels to plain `image,level` with a one-line pandas command (both CSVs: "Image name", "Retinopathy grade"). If
    the train and test folders reuse names (e.g. IDRiD_001 in both; preprocess.py refuses duplicates), prefix the
    test photos and their labels with `test_`. Preprocess: `preprocess.py --src ...\idrid\train ...\idrid\test --dst
    ...\idrid\processed_512_enhanced_tight --size 512 --enhance --tight-mask`; look at ~5 preprocessed photos for mask
    problems (pictures only, no scores).
(5) Score ONCE each: `external_test.py --tta-runs runs\exp15_tta ... --out runs\idrid_s15` and the same for
    `runs\exp17_tta` -> `runs\idrid_s17`. Cutoffs from each run's EyePACS validation, as always.
(6) `compare_external.py runs\idrid_s15 runs\idrid_s17`; record everything here, whatever it is.

Decision rule (fixed now): `--aug strong` JOINS the recipe if (A) EyePACS validation is NOT WORSE and (B) on IDRiD the
paired specificity difference S17 - S15 at the standard cutoff has a 95% range above 0, with S17's sensitivity still
>= 90%. Specificity can be bought by losing sensitivity, so a gain with sensitivity below 90% does NOT count.
If (A) passes and (B) does not, strong aug is left out (no benefit shown, and it costs CPU).
Secondary (report only): AUC difference (ranking); share referred; grade-0 referred; spec on grade 0 only;
AUC for "grade >= 2 or DME risk >= 1"; the target named earlier (>= 90% sens AND >= 85% spec at the EyePACS cutoff).
Prediction stated now: S17 has the higher specificity at ~100% sensitivity; S15 lands near its APTOS numbers
(spec ~70%), since IDRiD is another Indian clinic with a single non-EyePACS camera.
Budget: IDRiD is then USED by exactly these 3 systems (S15, S17, S15a below); never rescore it to choose anything.
Balanced batches across datasets (the other camera idea) is a separate change for later and needs yet another
untouched set.

### Amendment (2026-11-16, BEFORE any IDRiD photo is downloaded): a third system, S15a = exp15 + AdaBN

Why: the shift may sit largely in the BatchNorm statistics. Every BatchNorm layer normalizes with a mean and variance
measured on EyePACS photos; a new camera feeds it differently bright/contrasty features, so everything downstream (and
the score) moves. AdaBN (Li et al. 2016, "Revisiting Batch Normalization for Practical Domain Adaptation"): re-measure
those statistics on UNLABELED photos from the new site. No weight is trained, no grade is used. If it works, a new
clinic would only need a few hundred photos (no grades) before going live, and the EyePACS cutoff would transfer.
How (`external_test.py --adapt-bn`, default off = the old code path): the photos are split by patient into 2 halves
(seed 0). For each half, a fresh copy of the model re-measures its BatchNorm statistics (plain view, cumulative
average, dropout off) on the OTHER half's images only, then scores this half (8-view TTA as usual). So no photo is
scored by a model whose statistics saw it. Cutoffs and the TTA scale stay exactly as fixed on EyePACS validation.
Caveat: pooled numbers mix scores from two adapted copies (fitted on different halves); with ~258 photos per half
the two copies should be close. Score: `external_test.py --tta-runs runs\exp15_tta --adapt-bn ... --out
runs\idrid_s15a`, once, after S15 and S17 (step 5).
Rule (fixed now): AdaBN is called a working deployment step if `compare_external.py runs\idrid_s15 runs\idrid_s15a`
shows a specificity gain at the standard cutoff with a 95% range above 0 AND S15a still catches >= 90% of sick photos.
It is NOT a training change, so EyePACS validation cannot judge it and the S17 rule above is unchanged.
Prediction stated now: S15a has the higher specificity at a lower but still >= 90% sensitivity (scores move down).
Not scored on IDRiD: S17 + AdaBN (a 4th look); if both work, their combination waits for another untouched set.


## exp17 + IDRiD results (2026-11-18; each system scored ONCE)

- Readout A (step 3): exp17 failed not-worse (see the exp17 row), so S17 was never scored; IDRiD is used by S15 and S15a only. Deviation, stated openly: step 3's text says "IDRiD stays untouched" if exp17 fails, and the AdaBN amendment never updated that line. S15 vs S15a was run anyway (user approved 2026-11-18) because its rule and prediction were fixed before any IDRiD photo was downloaded; S17 stayed out.
- IDRiD prep: "B. Disease Grading" zip; train 413 + test 103 photos, test names prefixed `test_`; labels -> `idrid\idrid_labels.csv`
  (image,level). Count check: 516 labels = 516 photos, grades 0:168 1:25 2:168 3:93 4:62, 323 referable. Preprocessed
  512 px enhance + tight mask, 0 failures; 5 photos looked at, masks fine. No pairing: one photo = one patient.
- S15 (`runs\idrid_s15`): AUC 0.952 [0.934, 0.966]; standard cutoff sens 100.0%, spec 39.9% [32.7, 46.7], refers 85.1%.
  The worst camera shift seen so far (APTOS spec 72%): ranking holds, the EyePACS cutoff does not.
- S15a = + AdaBN (`runs\idrid_s15a`): AUC 0.968 [0.955, 0.978]; standard cutoff sens 96.3% [94.3, 98.2], spec 75.1% [68.7, 81.1],
  refers 69.6%. Grade 0 referred 56.5% -> 20.8%; grade 2 100% -> 93.5%.
- `compare_external.py runs\idrid_s15 runs\idrid_s15a`: AUC +0.0161 [0.006, 0.028]; standard sens -3.7 points [-5.7, -1.8],
  spec +35.2 points [+28.6, +42.0]. Rule: spec gain range above 0 YES, sens >= 90% YES => AdaBN IS a working deployment step.
  The stated prediction (higher spec at lower but >= 90% sens) came true.
- Meaning: most of the camera shift sits in the BatchNorm statistics. A new clinic needs a few hundred UNGRADED photos
  before going live. IDRiD is now used up for choosing anything.

## Quality gate v2 and three answers (CPU stand-in, 2026-12-02: mechanics and design, NOT results)

Why: the 2026-11-26 pilot's gate sent 30 sick and 13 healthy SUSTech photos to "cannot read". Cause found: on SUSTech
the picture measures track disease (sick photos smaller and softer: AUC 0.30 for eye area, 0.25 for detail), and the
gate's limits came from the same clinic. Stand-in for exp15 (laptop unavailable): ResNet-18 + GeM, 256 px, 30 epochs
on SUSTech + Paraguay (1,384 training photos; own val AUC 0.980), quality reference `--degrade` (label-free). Judge:
DeepDRiD's open part (1,600 photos, 400 patients; "Overall quality" 0 = low for 52.8%, about equally for healthy and
sick). The stand-in only reaches DR AUC 0.75 on DeepDRiD, so DR numbers below mean nothing; gate numbers show what
the design does. `gate_study.py`, patient-bootstrap 95% ranges:

| Measure (higher = worse) | AUC low quality, plain | AUC low quality, AdaBN | AUC sick (want 0.5) |
|---|---|---|---|
| detail (picture, low end) | 0.672 [0.636-0.705] | (same) | 0.491 |
| learned quality score (features + pictures) | 0.638 [0.607-0.670] | 0.688 [0.658-0.719] | 0.42 / 0.38 |
| unfamiliar (nearest of two centres) | 0.470 [0.433-0.506] | 0.546 | 0.34 / 0.36 |

| Gate on DeepDRiD | Flags | Low quality / good | Healthy / sick |
|---|---|---|---|
| v1 (pilot design, fixed limits) | 11.1% | 10.4% / 11.9% (no quality signal) | 14.8% / 6.1% |
| v2, limits fixed on the training cameras | 41.2% (AdaBN features: 99.0%) | 49.3% / 32.1% | 49.0% / 30.7% |
| **v2, limits placed on the clinic's set-up half (default)** | **6.2%** (AdaBN: 6.3%) | **8.1% / 4.1%** | **7.8% / 4.1%** |

Reading: (1) a new camera shifts the quality score and the feature distance just as it shifts the DR score, so limits
must be re-placed at the clinic (same share flagged as on validation; assumes the clinic's share of poor photos is
about EyePACS's, the kind of assumption AdaBN makes); AdaBN-adapted features moved the quality score so far that fixed
limits flagged 99%, hence plain features by default. (2) With site limits, sick photos are no longer sent to "cannot
read" more often than healthy ones (the pilot's problem). (3) The feature distance does not measure quality (AUC
0.47); it stays only as a "not a photo I know" check (noise / blank pictures fail it in selftest). (4) Plain `detail`
ranked quality as well as the learned score; adding it to the score's inputs barely moved it (0.633 -> 0.638): the
label-free fake faults may not resemble DeepDRiD's real problems. The EyeQ-fitted score on exp15 is the real test.
(5) DeepDRiD's "low quality" is soft: the stand-in's DR AUC was not lower on those photos (0.79 vs 0.75).
Three answers (alpha 0.05 each, tier cutoffs from the stand-in's validation): on DeepDRiD, sick photos told "clear"
9.8% plain, 17.0% with AdaBN (promise 5%): a camera shift breaks the promise as it breaks the 90% cutoff. In the clinic
study (`site_study.py`, N 200, 10 draws at 5/10/20%), only M7/M8 kept it (estimated-rate cutoffs), and only because the
stand-in's EM estimate ran ~70 points high and they referred ~75% of photos. Outputs:
`/mnt/project-files/gate_cputest_2026-12-02/`. PREREG amendment 3 fixes the knobs and registers G1/G2 for S5.

Laptop steps (exp15): (1) `python quality_check.py fit --run runs\exp15 --images ...\processed_512_enhanced_tight
--eyeq-labels ...\Label_EyeQ_train.csv ...\Label_EyeQ_test.csv --eyeq-images ...\processed_512_enhanced_tight
...\processed_512_enhanced_tight_unlabeled` (prints the flag rates by EyeQ grade on validation patients);
(2) `python gate_study.py --run runs\exp15 --clinic-labels ...\deepdrid\deepdrid_labels.csv --clinic-images
...\deepdrid\processed_512_enhanced_tight --out runs\gate_deepdrid_exp15` (development set, report only);
(3) `clinic_suite.py` as before: the three-answer table now comes with it.

## exp18 plan: quality and camera mixing (PREREG amendment 4; fixed BEFORE the run)

Why: AdaBN fixed most of IDRiD's shift at set-up time, which says the camera shift sits in the feature statistics.
exp18 tries the training-time answer: show the network, inside every batch, photos whose look has been cross-mixed
(`--mixstyle 0.5`: each photo borrows another photo's feature means/spreads) and photos with a made-up camera fault
next to clean ones (`--quality-mix 0.3`). Unlike exp17's `--aug strong` (every photo changed, on the CPU: -0.006 on
validation, loading-bound), 70% of each batch stays clean and both run on the GPU. One bundle, one run.
Laptop steps: (0) `python bench.py --images ...\processed_512_enhanced_tight --size 512 --mixstyle 0.5 --quality-mix
0.3` (GPU cost; expect a few % slower than exp15). (1) Baseline fragility, no training: `python robustness.py score
--run runs\exp15 --images ...\processed_512_enhanced_tight --eyeq-labels ...\Label_EyeQ_train.csv
...\Label_EyeQ_test.csv --out runs\exp15_robust`. (2) exp18 = exp15's exact command (see runs\exp15\config.json)
+ `--mixstyle 0.5 --quality-mix 0.3 --out runs\exp18` (~10.5-11 h). (3) Readout A: `analyze.py runs\exp15 runs\exp18
--noise-floor 0.007` (not worse, else stop). (4) Readout B: `robustness.py score` for exp18 as in (1), then
`robustness.py compare runs\exp15_robust runs\exp18_robust` (EyeQ "lower" AUC: range above 0 and gain > 0.007).
(5) Report only, after exp15's registered clinic run: `clinic_suite.py` with exp18.

REVISED 2026-12-03 (PREREG amendment 4b, chosen by the user after the stand-ins below): exp18 is ON HOLD.
(1) First, no training: `robustness.py score` on exp15 as in step (1) above. It now also prints exp15's own
"quality gap" (AUC on EyeQ Good photos minus AUC on Usable + Reject photos, with a 95% range). Alongside it, the
quality-gate step `gate_study.py --run runs\exp15 ...` gives exp15's DR AUC on DeepDRiD's good vs low-quality
photos (report only). (2) Train exp18 ONLY if the gap's range is above 0 AND the gap is >= 0.015, and then with
`--quality-mix 0.3` ONLY (no MixStyle): exp15's exact command + `--quality-mix 0.3 --out runs\exp18`. Readouts A and
B as above. If the gap is smaller, exp18 is not trained: exp15 already copes with real poorer photos.

CPU stand-ins (2026-12-02, development only, NOT results; seen AFTER amendment 4's knobs were written): ResNet-18 +
GeM, 256 px, 30 epochs on SUSTech + Paraguay (1,384 photos), one arm per switch, plus a seed repeat of the baseline.
Paired vs the baseline (seed 42); ranges by patient bootstrap. Outputs: `/mnt/project-files/quality_mix_cputest_2026-12-02/`.

| Arm | Own val AUC (clean) | Fake blur AUC | Fake E0 camera AUC | DeepDRiD open AUC (plain) | DeepDRiD spec at val cutoff |
|---|---|---|---|---|---|
| baseline | 0.980 | 0.939 | 0.956 | 0.750 | 40.4% |
| seed repeat (noise) | +0.000 [-0.005, +0.005] | -0.005 | -0.008 | -0.026 [-0.037, -0.015] | 41.8% |
| faults only (`--quality-mix 0.3`) | +0.000 [-0.008, +0.009] | **+0.033** [+0.013, +0.060] | +0.003 | -0.068 [-0.086, -0.051] | 22.1% |
| MixStyle only (`--mixstyle 0.5`) | **-0.009** [-0.016, -0.002] | -0.003 | **-0.054** [-0.079, -0.033] | -0.087 [-0.105, -0.071] | 14.2% |
| both (exp18 bundle) | -0.009 [-0.022, +0.001] | +0.020 | -0.009 | -0.078 [-0.095, -0.061] | 11.5% |

Reading: (1) the made-up faults teach what they show: blur and low resolution cost 4x less AUC, clean accuracy
unchanged. (2) MixStyle hurt here: clean validation, JPEG, shadow and the E0 camera all worse, and it learned more
slowly (train AUC 0.958 vs 0.980). (3) On a real other clinic (DeepDRiD) every arm ranked WORSE than the baseline,
about 3x the seed-to-seed gap, and its scores ran higher (more referred). So "sturdy against made-up faults" did not
mean "better at a new clinic". Caveats: a tiny, weak model (DeepDRiD AUC 0.75), 1,384 photos, one seed per arm;
MixStyle is usually reported on bigger data. DeepDRiD open is the clinic study's development clinic, so any exp18
change chosen from these numbers makes exp18's DeepDRiD report non-independent (it is report-only anyway).

## Rig arm: rig1, a rig-ready copy of exp15 (2026-12-05; SEPARATE from PREREG.md and the paper's clinic study)

Why: the bench rig (Pi camera, cheap 20D lens, warm LED + polarizer, matte prints in a model eye) changes photos in ways
no training camera did. Andrew asked for a rig-ready training run; exp15 stays the untouched baseline and the paper's
model. rig1 never replaces exp15 in the clinic study, PREREG.md or the paper, and none of the clinic study's photos
(DeepDRiD incl. SEALED, SUSTech, Paraguay, IDRiD, APTOS, Messidor-2) were used to train or check it.
Cloud run (CPU, 4 cores): photos from two open sets outside the study: JSIEC (Zenodo 3477553, 1,000 photos, 39
categories, Cen et al. 2021) and FIVES (figshare 19688169, CC BY 4.0, 800 photos, normal/AMD/DR/glaucoma, Jin et al.
2022). Held out for checking, never trained on: JSIEC Normal + DR1 (56) vs DR2 + DR3 (88) and FIVES normal (200) vs
DR (200; DR present, grade unknown). Training: the other 1,256 photos (1,130 + 126 dev), NO grades used.
`rig_sim.py make` x3 random variants per training photo; checking photos at fixed `typical` (seed 1000) and `harsh`
(seed 2000). `rig_finetune.py train --teacher exp15 --epochs 4 --batch 16 --lr 1e-4` (fixed before training, last
epoch kept): 34 min. Dev error vs the teacher's clean score (MSE, score units, sd ~5.2): rig 23.8 -> 12.1, clean
0 -> 3.3. Checks, plain view, 544 photos, paired 95% ranges by photo (2,000 resamples):

| AUC (544 held-out photos) | clean | rig typical | rig harsh | typical + AdaBN | harsh + AdaBN |
|---|---|---|---|---|---|
| exp15 | 0.933 | 0.799 | 0.658 | 0.839 | 0.774 |
| rig1 | 0.932 | **0.916** | **0.841** | 0.873 | 0.817 |
| rig1 - exp15 | -0.002 [-0.011, +0.008] | +0.117 [+0.090, +0.147] | +0.183 [+0.138, +0.227] | +0.034 [+0.024, +0.044] | +0.043 [+0.030, +0.058] |

Per set (clean / typical): FIVES exp15 0.911 / 0.727, rig1 0.908 / 0.871; JSIEC exp15 1.000 / 0.972, rig1 1.000 / 0.998.
Score spread caused by the rig (SD of rig - clean score per photo): typical 3.97 -> 1.89, harsh 4.73 -> 3.15.
Reading: (1) clean photos: a tie, so the fine-tune did not cost clean accuracy HERE (EyePACS validation is the real
check, laptop step 1). (2) on simulated rig photos rig1 keeps most of its accuracy where exp15 loses a lot; exp15 also
scores rig photos higher (+1.6), so at its clean cutoff it refers ~98% of typical rig photos. (3) AdaBN helps exp15 on
rig photos but HURTS rig1 (0.916 -> 0.873 typical): rig1 learned the rig with EyePACS BatchNorm statistics frozen,
so re-measuring them undoes part of it. At the rig, set up rig1 WITHOUT AdaBN first (cutoff from set-up photos), and
compare both on real rig prints. Caveats: the faults in training and checking come from the same simulator
(different photos and draws), so this shows robustness to the SIMULATED rig; real rig photos decide. Plain view only.
Files: `/mnt/project-files/rig1_2026-12-05/` (best.pt, config, history, eval report/results/scores, preview sheet).

Laptop steps (PowerShell, from `C:\Users\a1str\Retna.Ai`, with rig1 copied to `runs\rig1`):
1. Clean EyePACS check (validation only): `python rig_finetune.py validate --run runs\rig1 --labels runs\exp15\val_predictions.csv
   --images $env:USERPROFILE\retina-data\processed_512_enhanced_tight`, then `python analyze.py runs\exp15 runs\rig1 --noise-floor 0.007`
   (want: not worse, lower bound > -0.007).
2. Optional bigger run on the GPU with EyePACS training photos AND grades (`rig2`): `python rig_sim.py make --src
   $env:USERPROFILE\retina-data\data\train --names runs\exp15\train_split.csv --dst $env:USERPROFILE\retina-data\rig_eyepacs_train
   --variants 1 --seed 0` (~1 h with 16 workers), then `python rig_finetune.py train --teacher runs\exp15 --clean
   $env:USERPROFILE\retina-data\processed_512_enhanced_tight --rig $env:USERPROFILE\retina-data\rig_eyepacs_train --names
   runs\exp15\train_split.csv --labels $env:USERPROFILE\retina-data\data\trainLabels.csv --out runs\rig2 --epochs 3 --batch 32
   --workers 8`; checking photos from validation patients only (`--names runs\exp15\val_split.csv`, `--strength typical`,
   `--seed 1000`), then `validate` and `eval --models runs\exp15 runs\rig2 --labels runs\exp15\val_predictions.csv ...`.
3. Real rig: once >= 200 distinct prints are photographed, compare exp15 / rig1 (with and without AdaBN) on them.

Rig tools (2026-12-05, PR after rig1; mechanics checks in the cloud, NOT results):
- `rig/rig_screen.py` end to end on 544 made-up full rig frames (1640x1232, simulated print + rig at `typical`, lens
  rim and glints around the disc, turned 180): `crop.py calibrate` found the circle (830, 609, r 378 vs true 830, 610,
  r 380); set-up on 400 FIVES frames, screen on 144 JSIEC frames with a dev copy of rig1 whose cutoff came from FIVES
  clean photos (not EyePACS). Answers: healthy 56 -> clear 7, unsure_refer 46, refer 3, retake 0; sick 88 -> refer 66,
  unsure_refer 2, retake 20, clear 0. AUC of the score 0.997 (JSIEC is easy). Finding: all 20 "retake" were SICK
  prints, flagged "unfamiliar"/"unusual eye area" by the OLD gate (no version-2 quality_ref.pt: one feature cloud
  re-measured on set-up photos from another source), the 2026-11-26 pilot problem again. So rig_screen.py setup now
  refuses a run without a version-2 quality_ref.pt (`--allow-old-gate` for quick tests); set-up and scored prints
  should come from the same source (print_sheets.py does that).
- Found and fixed: rig1's best.pt held torch's version as a TorchVersion object, which tta.py/screen.py
  (`torch.load` with weights_only) refuse; rig_finetune.py now stores it as text, and the copy in
  `/mnt/project-files/rig1_2026-12-05/best.pt` was re-saved (same weights).
- `rig/export_model.py` on rig1 (64 simulated rig photos): TorchScript identical, ONNX within 0.000005 score units,
  same refer/clear answer on 64/64; 8-view file 32/32. CPU (cloud, 4 cores) per photo: PyTorch 0.25 s, ONNX Runtime
  0.09 s (8 views: 2.0 s / 0.66 s). Files: `/mnt/project-files/rig1_2026-12-05/export_1view/`, `export_8view/`.

On-device software (2026-12-06; cloud, mechanics checks, NOT results): rig1's own version-2 gate fitted in the cloud
(quality_check.py fit with the EyeQ arguments, same EyePACS subset as exp15's fit): flags 5.0% of validation-patient
Good, 52% of Usable and 94% of Reject photos; probe_flag_share 0.295. `rig/pi_bundle.py build --run rig1` (1 view;
rig1_tta does not exist yet): cutoff -0.2239, tiers clear < -0.4113 / refer > +0.5540 (standardized). Check on 200
EyePACS validation photos: Pi path vs PyTorch tools, score difference 2.4e-06 raw units, same gate decision and same
answer 200/200. Cloud CPU (4 cores) per full 4608x2592 frame: ~0.65 s with 1 view (PNG load 0.2 s, crop + preprocess
0.25 s), ~0.9 s with 8 views; the Pi 4 is not measured yet. Files: `/mnt/project-files/rig1_pi_bundle_2026-12-06/`.
Note: with the EyePACS quality share (~0.30), site limits sent ~30% of set-up-like prints to "retake" by design.
Changed 2026-12-06 (andrew's choice, before any real rig print was photographed; the rig arm is outside PREREG.md):
`pi_screen.py setup --quality-share` now defaults to 0.05, mirroring the clinic gate's amendment 5, and rig1's gate was
refitted with `quality_check.py fit` (default `--probe-limit-on all`; same photos, clouds and probe weights as the first
fit, only the limit moves): probe_max -2.412 -> 4.839, probe_flag_share 0.295 -> 0.050; flags 0% of validation-patient
Good, 0% of Usable and 25% of Reject photos; 3.4% of the 2,000-photo validation sample flagged by the whole gate (was
33.1%). Bundle rebuilt: model.onnx and gate.npz byte-identical, only bundle.json's limits change; Pi path vs PyTorch on
200 validation photos: same gate decision and answer 200/200; at the EyePACS limits 8 of them "retake" (old gate: 66). pi_bundle.py now
warns about a gate fitted under the old rule. Files: `/mnt/project-files/rig1_pi_bundle_q05_2026-12-06/`.

Both eyes on the device (2026-12-22; cloud, EyePACS validation scores only, no test set; first step of the device-model
plan, a separate arm outside PREREG.md). The both-eyes blend that every frozen system used (w = 0.40) had never reached
the Pi, which judged each photo alone. `analyze.py runs\rig1_tta --both-eyes` (5,268 validation eyes, 2,634 patients):

| rig1 on EyePACS validation | AUC alone | AUC both eyes | Gain [95% range, patient bootstrap] | Spec at 90% sens |
|---|---|---|---|---|
| 8 views (rig1_tta) | 0.9185 | **0.9340** | +0.0155 [+0.011, +0.020], 100% of resamples | 73.8% -> 80.1% |
| 1 view | 0.9155 | 0.9327 | +0.0172 [+0.013, +0.022] | 70.8% -> 77.0% |

w = 0.40 again (flat peak 0.35-0.45). No seed noise enters (the same weights), so check 1 alone applies, as for TTA.
`pi_bundle.py both-eyes` on rig1's two bundles: blended cutoff -0.0869 (8 views; tiers clear < -0.3604 / refer >
+0.4189) and -0.1320 (1 view; -0.3514 / +0.4018); the Pi's blend = analyze.py's on 5,268 eyes (largest difference
5e-06, rounding), same side of the cutoff 5,267/5,267 (one eye sits on it). Files: `/mnt/project-files/rig1_both_eyes_2026-12-22/`.
Caveats: measured on CLEAN EyePACS photos; whether the gain holds on rig photos needs prints of both eyes (the first
print sheets are one eye per person). w is picked on the same eyes, so expect a little less on new ones (earlier
systems lost 0.003-0.008 AUC from validation to test). The 40 JSIEC test frames give the same single-photo answers as
before (12 of 20 healthy clear, 0 sick clear, 3 retake). `pi_screen.py bench`, cloud CPU (4 cores), 4608x2592 frames,
8 views: 0.50 s per photo = network 0.28 s (57%), crop 0.10 s (21%), preprocess 0.05 s, file read 0.04 s; on ONE core
the network takes 1.02 s (83%). The Pi 4 is not measured yet (1.8 s per photo with 1 view on 2026-12-07).

8-bit copy of the device model (2026-12-22; cloud, EyePACS validation only; a test, nothing on the device reads it).
rig1's model.onnx turned into 8-bit whole numbers with ONNX Runtime's static quantization (convolutions, ReLU, adds
and max-pooling in 8 bits, per-channel weights; the GeM pooling and the output stay 32-bit; value ranges measured on
300 TRAINING-patient photos). 1 view, all 5,268 validation eyes, paired ranges by patient bootstrap:

| rig1, 1 view | AUC | Sens / spec at the bundle's cutoff | Sick told clear (tiers) | File |
|---|---|---|---|---|
| model.onnx (32-bit) | 0.9155 | 90.0% / 70.8% | 4.89% | 44.7 MB |
| 8-bit copy | 0.9150 | 89.5% / 71.2% | 4.89% | 11.3 MB |
| difference | -0.0006 [-0.0018, +0.0006] | | | 4x smaller |

Scores correlate 0.9984 (difference sd 0.06 standardized units, largest 0.70); 97.5% of eyes on the same side of the
cutoff, 95.6% in the same clear / unsure / refer tier, none flipped between clear and refer; the gate (it reads the
512 features) made the same decision on 99.6% of 2,000 photos. So ranking is a tie, but about 1 photo in 23 near a
tier edge changes its answer. Speed on the cloud's x86 CPU (`pi_screen.py bench --also`, 8 views): network step 0.27 s
-> 0.12 s (2.3x; one core 0.98 -> 0.32 s, 3.1x). x86 has special 8-bit instructions the Pi 4's processor lacks, so
the Pi's speed-up is UNKNOWN until `bench --also` runs there. Not adopted: an 8-bit bundle would need its own cutoffs,
tiers and gate limits re-chosen on its own validation scores (and a `pi_bundle.py` option), worth doing only if the Pi
shows a real speed-up. The file and the throwaway scripts: `/mnt/project-files/poi1_2026-12-22/int8_test/`.

Points of interest v0: lesion marks (2026-12-22; cloud CPU; device arm, outside PREREG.md; research use only).
`lesion_head.py` on FROZEN rig1 (88,132 new weights, 30 epochs, ~25 min on 4 cores; best epoch 23 by validation mean
AP; mark cutoffs = best F1 on validation). Data: DDR's lesion set (757 photos with pixel outlines of MA / HE / EX /
SE; 383 train, 149 validation, 225 test), prepared through preprocess.py's own steps. Test scored ONCE:

| DDR lesion set, per 4 x 4 px cell | MA | HE | EX | SE | mean |
|---|---|---|---|---|---|
| Average precision, validation | 0.341 | 0.589 | 0.681 | 0.657 | 0.567 |
| Average precision, TEST (once) | 0.190 | 0.496 | 0.686 | 0.441 | 0.453 |
| Photo has the kind: AUC, test | 0.640 | 0.929 | 0.911 | 0.860 | |
| Strongest cell within one cell of a true lesion, test | 72.6% | 94.8% | 92.4% | 71.4% | |
| Precision / recall of the marks, test | 23% / 40% | 67% / 40% | 74% / 60% | 45% / 49% | |

Against the Grad-CAM heat map (does the strongest spot, on the heat map's own 16 x 16 grid, hold a graded lesion?):
test, lesion head 96.9% vs heat map 69.3%, difference +27.6 points [+21.8, +33.8] (photo bootstrap; chance 15.4%);
validation 91.9% vs 57.0%. Reading: (1) haemorrhages and hard exudates are found well; microaneurysms are weak, as
expected at 512 px with 4 px cells (a microaneurysm is 1-3 px here), and soft exudates fell a lot from validation
to test (only 42 test photos have one). Validation picked the epoch and the cutoffs, so the test row is the honest
one. (2) The head points at lesions far more reliably than the heat map, which was never meant to localize.
(3) rig1's answers cannot change: the head only reads the frozen network's feature maps (checked: weights and score
identical before/after; model_marks.onnx gives model.onnx's score and features exactly, 0.0 difference on 32 photos).
Cost on the cloud CPU: network step 0.05 -> 0.08 s per photo with 1 view (the head works on a 128 x 128 map; with 8
views it still runs once). Caveats: DDR's lesion photos are also in DDR's grading folders, which exp14/exp15 (and
so rig1's teacher) trained on with their GRADE, never with outlines: numbers a little optimistic; an untouched
lesion test (IDRiD segmentation, 81 photos) needs a download with a login. Licence: the DDR repository states
CC BY-NC-SA 4.0 (non-commercial, share-alike); a Hugging Face copy labels it CC BY 4.0, which is wrong. Since
exp14/exp15/rig1 already train on DDR's graded photos, the device model as a whole is research-only until DDR is
replaced or licensed: something to settle before any commercial use, not before a bench demo.
On the device: `pi_bundle.py marks` on both rig1 bundles (same two files for both), then `pi_screen.py screen --marks`
on the 40 simulated rig frames (JSIEC prints, never used for the head): the same answers as without marks. Marks on
the 37 readable prints: haemorrhages on 17 of 17 referable and 1 of 20 not-referable prints, hard exudates 12 of 17
and 0 of 20; but soft exudates on 12 of 20 NOT-referable prints (the simulator's round glare spots are ringed as
cotton-wool spots) and a few microaneurysm cells on 16 of 20. So on rig photos HE and EX marks are usable as a
visual aid; SE and MA marks are not trustworthy yet (next: teach the head the rig's glare with rig_sim.py, as rig1
learned it). Simulated rig only; no real print yet. On the Aetheris screen since the same day (`run --marks`, HE and EX only). Disc and macula marks need other
data (IDRiD localization, REFUGE). Files: `/mnt/project-files/poi1_2026-12-22/` (head, results, sheets, bundle files).
Glare follow-up (same day; the 40 rig frames are DEVELOPMENT frames for the marks from here on, since they were
looked at). Rule set before the run: a second head replaces the first if DDR validation mean AP is not more than
0.02 lower AND soft-exudate marks appear on fewer not-referable rig prints. `lesion_head.py train --quality-mix 0.5`
(half of every training batch gets one of quality_mix.py's made-up camera faults, lesion maps unchanged; poi2):
DDR validation mean AP 0.562 (first head 0.567: fine), but soft-exudate marks still on 12 of 20 not-referable rig
prints (and now on 13 of 17 referable ones, from 7). NOT adopted: quality_mix's glare (wide soft blobs added to the
processed photo) does not look like rig_sim's (small burnt-out white spots made before preprocessing), so the head
learned nothing about the latter. The option stays in lesion_head.py, off by default. Also measured, not built: a
hand rule "no mark within 3 cells of a burnt-out white cell (darkest colour channel > 235)" would cut those prints
from 12 to 4 of 20 and cost 4 points of soft-exudate recall on DDR validation (59% -> 55%; the optic disc is often
burnt-out white too). Both are guesses about a simulator's glare; the rig's real glare (behind crossed polarizers)
is unknown, so this waits for real prints. poi2's files: `/mnt/project-files/poi2_2026-12-22/`.

The retrain loop's tools, dry run (2026-12-22; cloud, simulated rig frames; mechanics, NOT results; plan phase 3).
`rig/improve_loop.py` on the JSIEC rig frames: the 240 set-up prints taken in by hash (train 166, gate 41, sealed
33), the 40 scored prints assigned to the gate set (standing in for the EyePACS validation prints) and graded from
their key; `pick` on the one-view champion's set-up answers chose 139 of 240 prints (unsure 43, unfamiliar 2, near
the cutoff 10, random 10, and all 74 gate / sealed ones); 53 of them have a DR grade in JSIEC, 23 of those in the
train split = the export. `challenge`, champion = rig1 with 1 view, challenger = rig1 with 8 views (the same
network, so not a real challenger): clean PASS (EyePACS validation 0.9155 -> 0.9185, +0.0030 [+0.0003, +0.0057]),
gain FAIL (both rank the 37 readable gate prints perfectly, AUC 1.000, so no gain can show: JSIEC prints are too
easy to be a gate set), safety PASS (0 of 20 referable told clear), fair gate PASS (retake 3 of 20 referable, 0 of
20 not, the same as the champion), pi path PASS, speed NOT CHECKED (8 views were never timed on the Pi), code PASS.
Verdict: NOT PROMOTED, as it should be; a second judging of the same challenger and a sign-off for it were both
refused; the sealed report ran once (14 graded sealed prints) and refused a second time. What the loop still
lacks is a challenger: the first real one is plan phase 4 (student v1, needs a GPU) or a `rig2` fine-tune, and its
training prints must come from TRAINING patients (the 440 planned prints are validation eyes = gate set only).
Files: `/mnt/project-files/loop_dryrun_2026-12-22/`.

Student v1 plan (2026-12-22; device plan phase 4; fixed BEFORE any run; device arm, outside PREREG.md).
Why: rig1 learned the rig from 1,130 photos without grades and lost 0.014 AUC on clean EyePACS photos. The first
real challengers use what the project already knows helps: all ~24,600 EyePACS TRAINING-split photos with their
grades (the `rig2` recipe above), and a stronger teacher. Two students in one Kaggle session
(`kaggle_student1.ipynb`), identical except for the teacher's targets: `rig2a` = exp15's plain view of the clean
photo; `rig2b` = exp15's 8-view average blended with the fellow eye (w = 0.40, the weight every both-eyes system
chose). Both: a copy of exp15, clean + one simulated rig view per photo (`rig_sim.py make --variants 1 --seed 0`,
random strength), grade loss on the rig view, 3 epochs, batch 24 pairs (smaller only if the GPU's memory forces
it), lr 1e-4, seed 0, last epoch kept. Checks on EyePACS VALIDATION eyes only (5,268; plain view): clean, and seen
through the simulated rig (`typical` seed 1000, `harsh` seed 2000, as rig1's check). No test-patient photo is
opened; no clinic-study photo is used.
Rule: (1) which teacher: rig2b is taken over rig2a only if its paired AUC gain on `typical` rig views has a 95%
range above 0 AND on clean photos it is not worse (lower end above -0.007); otherwise rig2a, the simpler one.
(2) the chosen student is the challenger CANDIDATE only if, against rig1, it is not worse on clean photos (lower
end above -0.007) and better on `typical` rig views (range above 0); otherwise rig1 stays. `harsh` views, exp15's
numbers and sens/spec are report only. Expectation stated now: both students beat rig1 on clean photos (they see
EyePACS itself) and on rig views; whether the stronger targets add anything is open, since the student sees one
view of one eye. A candidate changes nothing on the device: it still needs its own gate and bundle
(`quality_check.py fit`, `pi_bundle.py build`, lesion head retrained on it) and every gate of
`rig/improve_loop.py challenge` on real gate prints. Caveats: the rig views in training and checking come from the
same simulator (other photos and draws); one seed per student, so differences under ~0.007 are noise; the
validation eyes are the ones exp15's epoch and cutoff were chosen on.

Laptop steps for the rig tools (after steps 1 above):
- `python tta.py --run runs\rig1 --images $env:USERPROFILE\retina-data\processed_512_enhanced_tight` (validation only)
- version-2 gate for rig1: `python quality_check.py fit --run runs\rig1 ...` with the same EyeQ arguments as for exp15
  (or copy `/mnt/project-files/rig1_pi_bundle_q05_2026-12-06/rig1_quality_ref.pt` to `runs\rig1\quality_ref.pt`).
- prints: `python rig/print_sheets.py --images $env:USERPROFILE\retina-data\data\train --labels runs\exp15\val_split.csv
  --exclude runs\exp15\test_split.csv --n-setup 240 --n-scored 200 --out prints\batch1 --credit "EyePACS (Kaggle 2015), research use"`
  (scored prints are EyePACS VALIDATION eyes, so each print pairs with its clean score; print at home, actual size, matte).
- at the rig: `python rig/crop.py calibrate`, then `python rig/rig_screen.py setup --calib rig_calib.json --frames <setup
  frames> --tta-run runs\rig1_tta --out runs\rig_site1`, then `python rig/rig_screen.py screen --site runs\rig_site1
  --frames <session> --out rig_results\session1`; compare answers with `prints\batch1\scored_grades.csv` afterwards.

## exp15 results run in the cloud (2026-12-05; CPU, 4 cores; each job run once, as registered)

The laptop jobs above, run in a cloud session on exp15's own run files. The EyePACS photos they read came from the
laptop through `pack_eyepacs_subset.py` (5,268 validation photos, the quality fit's 2,000 training photos and its 8,000
EyeQ training-patient photos; no test photo). Outputs: `/mnt/project-files/clinics_exp15_2026-12-05/` and
`/mnt/project-files/exp15_cloud_jobs_2026-12-05/`.

- **Reference check**: the 5,268 validation eyes rescored on the cloud CPU: AUC 0.92996 vs the run's 0.92995, score
  correlation 0.99999991, 90%-sensitivity cutoff -1.0717 vs -1.0723, same sens/spec (90.0% / 76.8%). clinic_suite.py ran
  without `--val-images` (reference = val_predictions.csv), so this check stands in for its self-check.
- **Clinic study (E1-E4 grid, clinic_suite.py)**: summary.md in the folder above. Every label-free method kept median
  sensitivity >= 97% at every clinic and rate; tiers told <= 2% of sick photos "clear" (promise kept in 100% of draws).
  Mean of the clinics' median specificity at 5% / 20% sick: M0 63 / 63, M1 AdaBN 68 / 78 (rate-dependent; on Paraguay
  below M0: 78-85 vs 87), M6 TENT 82 / 87, M4 stated rate 77 / 78, M7/M8 62-66 (EM rate estimate +22 to +33 points too
  high on DeepDRiD and SUSTech, about right on Paraguay). REF (graded, N 200): spec 94-100 but sens 82-93, >= 90% in only
  15-60% of draws.
- **Robustness (amendment 4b step 1)**: quality gap (AUC EyeQ good - usable+reject) **+0.0046 [-0.033, +0.044]**: below the
  0.015 bar and the range includes 0, so **exp18 is NOT trained**. Good 0.927, usable 0.902, reject 0.941; but reject photos
  are referred far more (spec 56% vs 83% on good). Fixed faults: blur costs 0.026 AUC (sens 80%), others < 0.01; the E0
  camera pushes scores up (spec 62%).
- **Quality gate fit (EyeQ)**: the quality score flags 5% of validation-patient Good, 54% of Usable and 96% of Reject
  photos. Because ~30% of EyePACS validation photos are Usable/Reject, `probe_flag_share` is 0.30: site limits therefore
  flag ~30% of a clinic's photos.
- **Gate study, DeepDRiD open part (development clinic, report only)**: quality score AUC for low quality 0.73
  [0.70-0.76] (sick 0.48); site limits flag 29.7%: low quality 43.5% vs good 14.3%, healthy 28.7% vs sick 31.0%. Fixed
  EyePACS limits flag 60% (70% with AdaBN). The feature distance tracks DISEASE here (AUC sick 0.90). DR AUC good vs low
  quality 0.982 vs 0.957. Screener (AdaBN + site gate): sick told clear 0.3%, cannot read 30.5%, to a person 74.5%.
- **rig1 validate** (separate arm): EyePACS val AUC 0.9155 vs exp15 0.9300, paired -0.0144 [-0.020, -0.009], both checks
  passed: rig1 is worse on normal photos (spec at 90% sens 70.8% vs 76.8%); use it only for rig photos.

## Quality gate: amendment 5 (2026-12-06, before any sealed DeepDRiD photo; chosen on EyePACS validation)

Problem: the exp15 EyeQ fit placed the quality-score limit at the 95th percentile of validation-patient "Good"
photos only. That limit also caught 54% of "Usable" and 96% of "Reject" photos, 30% of all validation photos, and
site limits copy that share, so every clinic got "cannot read" for ~30% of its photos. New default
(`quality_check.py fit --probe-limit-on all`): the limit is the 95th percentile of ALL validation-patient EyeQ photos,
the 5% the design always stated. Validation evidence (exp15, 1,876 EyeQ photos of validation patients: 1,233 Good,
273 Usable, 370 Reject; exp15's 90%-sensitivity cutoff on all validation eyes; `/mnt/project-files/gate_a5_2026-12-06/`):

| Flag share | Flagged Good / Usable / Reject | Flagged healthy / sick | DR AUC passed / flagged | Sens passed / flagged |
|---|---|---|---|---|
| 5% (new) | 0% / 0% / 25% | 4.1% / 8.7% | 0.928 / 0.903 | 89.6% / 100% |
| 10% | 0% / 3% / 49% | 8.4% / 17.1% | 0.928 / 0.914 | 89.2% / 96.7% |
| 20% | 1% / 25% / 81% | 17.1% / 32.5% | 0.923 / 0.929 | 87.1% / 97.4% |
| 30% (old) | 5% / 54% / 96% | 26.7% / 44.0% | 0.926 / 0.926 | 86.5% / 95.5% |

Reading: exp15 reads the photos near the old limit as well as the rest (AUC ~0.93), so a 30% gate sent readable
photos away. On EyePACS the quality score flags sick photos about twice as often as healthy ones at every limit
(EyeQ "Reject" photos are sicker, or the score partly sees lesions); at 5% the gap is +4.6 points, close to G2's
+5-point bound on the sealed run (stated in the amendment, G1/G2 unchanged).
Refit (`--probe-limit-on all`): probe_max 4.832 (old -2.581), probe_flag_share 0.050; 3.6% of the 2,000-photo
validation sample flagged by the whole gate (old 34.1%). The old reference is kept as `runs\exp15\quality_ref_rule_good.pt`.
DeepDRiD OPEN part (development clinic, report only, run AFTER the amendment was pushed; `gate_study.py`, patient
bootstrap 95% ranges; old rule in brackets):

| Site gate on DeepDRiD open | Cannot read | Low quality - good | Sick - healthy | Sick told clear | To a person |
|---|---|---|---|---|---|
| plain features | 5.8% (29.7%) | +6.5 [+4.1, +9.1] (+29.2) | +4.9 [+2.0, +7.9] (+2.3 [-3.7, +8.1]) | 0.1% | 78.7% |
| screener as set up (AdaBN, gate on plain features) | 6.1% (30.5%) | +7.7 [+5.4, +10.3] (+35.3) | +6.8 [+3.9, +9.9] (+9.3 [+3.3, +15.3]) | 0.3% | 67.8% (74.5%) |

Reading: "cannot read" falls five-fold, as predicted. Low-quality photos are still flagged ~4-5x as often as good
ones (9.7% vs 2.0%), so G1's direction holds. G2 (upper bound below +5 points) would FAIL on this development clinic
under both rules: the few photos flagged now are mostly sick ones (9.9% vs 3.2%). Not tuned away (standing choice 1):
the sealed run judges G2 as registered. A flagged sick photo still goes to a person, so it is a cost, not a missed case.
Files: `/mnt/project-files/gate_a5_2026-12-06/`.

## Working with me

I'm learning ML through this project. Explain what you change and why, keep code well commented,
and don't swap my hand-written components for library versions without asking.

## Roadmap

1. Stage 1: from-scratch CNN for referable DR. Done: test AUC 0.915, sens 89.9%, spec 71.7% (see above).
2. Stage 2: self-supervised pretraining (masked autoencoder, written from scratch) on pooled unlabeled retinal images.
   Stage 2a (chosen): SimMIM-style masked image modeling with the Stage 1 ResNet-18 + GeM (`pretrain.py`), so the
   only difference from exp8 is the starting weights. Pool: the unused EyePACS `test` folder (~53k) plus the
   training split's images (labels unused); validation/test patients excluded. Plan: preprocess `data\test` with
   `--enhance --tight-mask` at 512 px, pretrain ~50 epochs (~6-7 min/epoch, ~6 h), fine-tune with the exp8 recipe
   and `--init`, compare paired with exp8 (`analyze.py --noise-floor 0.007`), then with the tricks vs the frozen
   0.915. pre1 done (laptop, GPU): 50 epochs, 8.0 min/epoch (162 img/s, ~6.7 h); masked-pixel L1 loss
   0.495 -> 0.401 (epoch 2) -> 0.356 (5) -> 0.339 (10) -> 0.320 (30) -> 0.309 (50), still easing down at the end
   (no collapse, no blow-up). Watch out: if `train.py`/`pretrain.py` print `Device: cpu`, the NVIDIA driver is not
   visible (check `nvidia-smi`, power mode, restart); stop at once. Fine-tuned as exp10 (see the table): confirmed better than exp8. With both eyes: val 0.924, TEST 0.921 / 89.9% / 71.9% with one model (see "Stage 2a result"); with TTA too
   (Stage 2a v2): TEST 0.925 / 90.3% / 73.5%. With 3x the labeled photos (exp12, Stage 2 v3): TEST 0.936 / 88.0% /
   83.3%. Two seeds of that recipe (Stage 2 v4): TEST 0.941 / 88.6% / 84.4%, the current best.
   External (Messidor-2, Stage 4): AUC 0.951; at the EyePACS cutoff sens 97.6%, spec 62.5% (see "Stage 4 result").
   Stage 2b (later): a Vision Transformer + MAE, written from scratch, once more unlabeled photos exist.
   Building blocks done in code (`vit.py`, CPU checks only); next: an MAE mode in pretrain.py and a ViT option in
   train.py, then a GPU run.
3. Stage 3: fine-tune that model on multiple diseases (fundus multi-disease, glaucoma, OCT). Long-term goal: a
   general scan, one output per condition (as many as labeled data allows), plus an image-quality / "not
   something I recognize" check, since today's model sees every photo only as a DR score. Predicted DR grade
   (0-4) from the ordinal cutpoints: code done (`grade_report.py`), not yet run on a real model.
4. Stage 4: external validation (e.g. Messidor-2) and comparison with published benchmarks.
5. Stage 5 (idea): a public demo page where people upload a photo and get the scores plus heat maps. Clearly an
   educational demo, not a diagnosis; store nothing; refuse images that are not usable retina photos.
6. Hardware arm (Aetheris handheld / bench rig; separate from the DR paper; MODEL EYE ONLY). Done in code, checked on
   simulated frames only: capture, crop, on-device screening (pi_screen.py), screen UI, halo, results page, aiming
   preview, heat maps, case design, and point-and-shoot auto-capture (cues, beeps, burst, sharpest frame; PR 47,
   2026-12-08). Light safety by design DONE in software and on paper (PR 48, 2026-12-08): exposure estimate against
   ISO 15004-2 / ANSI Z80.36, per-eye light budget + watchdogs + logging (`rig/light_safety.py`), aiming light 5%, and
   the light-safety board design (PI_SETUP.md section 10). Nothing has run on the real camera, LCD, LED strip or buzzer.
   Remaining, in order: (1) build the light-safety board (~$12) and pass `light_safety.py hwtest`; (2) measure the real
   LED (radiance or retinal-plane power + spectrum, borrowed meter) and rerun `estimate` with `--measured-*`; (3) check
   the limit values against purchased ISO 15004-2 / ANSI Z80.36 copies; (4) on the first real prints, the auto-capture
   checks in PI_SETUP.md section 11 (direction words, lock limits, Pi frame rate, lock-to-shot time, burst choice,
   print swap, light timeout); (5) >= 200 distinct set-up prints through the rig, then compare exp15 / rig1 (with and
   without AdaBN) on real rig prints. Not started (andrew's 2026-12-08 idea list): self-screening kiosk mode, federated
   fleet learning. Any human eye only after a qualified lab measurement, an adult mentor's sign-off and an approved
   study protocol (IRB).
