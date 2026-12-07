# Glaucoma arm: plan fixed before any AIROGS photo is scored

Written 2026-12-07, after andrew chose glaucoma as the first disease beyond DR. This is a SEPARATE arm:
it never changes exp15, the DR paper, `PREREG.md` or any DR cutoff, gate or tier. Every rule of CLAUDE.md
holds: no outside pretrained weights, split by patient, choices on validation only, test touched once.
Plan doc with the dataset survey: https://claude.ai/artifact/2HS99q62hzrJHa3rsw6fLA

## Data

Training, validation and test: the JustRAIGS training set (Zenodo 10035093; the same 101k EyePACS photos as
the AIROGS train set, Zenodo 5793241). CC BY-NC-ND 4.0: research and education only, photos never
redistributed, never in the repo; cite the AIROGS and JustRAIGS papers. Labels: "RG" (referable glaucoma,
3,270 eyes, 3.2%) or "NRG" (98,153), decided by the Rotterdam Eye Hospital graders.
`convert_airogs.py` joins each eye with its fellow eye into one patient (55,262 people: 46,161 with both
eyes, 9,101 with one) and writes RG as level 2, NRG as level 0, so train.py's split and `--target binary`
work unchanged. Split: train.py's `split_by_patient`, `--split-seed 42` (70/15/15 by patient), for every
glaucoma run and the probe, so all compare on the same validation eyes.
Caveat: an eye whose fellow has no label stays its own patient; both come from EyePACS, so some AIROGS
people may also be in the Kaggle 2015 DR photos (step 4 checks it).

External, each scored ONCE by the final glaucoma system, never trained on or used to choose:
- Chákṣu (figshare 20123135; India, 1,345 photos, three cameras): label = the experts' majority decision.
- PAPILA (figshare 14798004; Spain, 488 photos of 244 patients, both eyes): glaucomatous vs
  non-glaucomatous; "suspect" eyes left out of the primary readout and reported apart.
Licences to confirm on each download page before downloading.

## Readouts (fixed now)

Glaucoma is rare in screening, so the operating point is high specificity, as in the AIROGS challenge:
- Primary: AUC, 95% range by patient bootstrap.
- Operating point: the cutoff that keeps 95% specificity on validation; report sensitivity there.
- Paired comparisons: `analyze.py A B` on the same validation eyes (check 1: 95% range of the difference
  above 0). Noise floor: measured by one seed repeat of the chosen recipe; until then 0.01 (fewer sick
  eyes than DR, so noisier than DR's 0.007).

## Steps

1. Code (cloud): `convert_airogs.py`, `glaucoma_probe.py`, `duplicate_check.py`, `train.py --init <run>\best.pt`. Done in the
   PR that adds this file.
2. Laptop: download the JustRAIGS label CSV and 6 zips (~55 GB); `convert_airogs.py --labels ... --zips ...
   --out <retina-data>\airogs`; `preprocess.py --src <retina-data>\airogs\photos --dst
   <retina-data>\airogs\processed_512_enhanced_tight --size 512 --enhance --tight-mask`.
3. Look at ~10 preprocessed photos (pictures only, no scores) for mask problems.
4. Duplicate check: `duplicate_check.py --run runs\exp15 --labels ...\airogs_labels.csv --images
   ...\processed_512_enhanced_tight --eyepacs <retina-data>\processed_512_enhanced_tight
   <retina-data>\processed_512_enhanced_tight_unlabeled --out runs\glc_dupes --move-to ...\airogs\duplicates_removed`.
   Photos found are moved out of the AIROGS folder, so they drop out of glaucoma validation and test while every
   other eye keeps its split; the count is recorded here.
5. Step-1 probe: `glaucoma_probe.py --run runs\exp15 --labels ...\airogs_labels.csv --images
   ...\processed_512_enhanced_tight --out runs\glc_probe` (validation only).
6. glc1 = `train.py --labels ...\airogs_labels.csv --images ...\processed_512_enhanced_tight --size 512
   --pool gem --target binary --init runs\exp15\best.pt --epochs 30 --out runs\glc1` (balanced sampling or
   pos_weight decided before the run, from the train split's class counts only).
   Readout: `analyze.py runs\glc_probe runs\glc1`.
7. Decision rule (fixed now): the glaucoma system is glc1 if its paired gain over the probe has a 95% range
   above 0 AND is >= 0.01; otherwise the probe (a second output on exp15's features, no extra cost on the Pi).
8. `tta.py` on the chosen network (validation), then the test split once.
9. External: Chákṣu and PAPILA once each, plain; Chákṣu also with AdaBN (report only, like IDRiD S15a).
10. Pi: add the glaucoma output to the rig bundle, check the Pi path against PyTorch, time it on the Pi 4.

## What the screener will say

"Glaucoma suspect: see an eye specialist" or nothing, beside the DR answer. Never "glaucoma": the labels
are referral decisions by graders who saw a suspicious optic disc, not diagnoses.
