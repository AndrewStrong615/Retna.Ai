# Bench rig v1: Raspberry Pi setup

Bench test rig with **printed retinas in a model eye only**. It is not a medical device and gives no diagnosis.
No human eye goes in front of it before a light-safety check (ISO 15004-2), an adult mentor and an approved
study protocol.

What runs where:

| Step | Program | Where |
|---|---|---|
| Camera and light: focus, lock exposure and white balance, take photos | `rig/capture.py` | Pi (laptop: `--fake`) |
| Find the aerial-image circle once | `rig/crop.py calibrate` | Pi or laptop |
| Crop, preprocess, model, quality gate, answer | `rig/pi_screen.py` | Pi (laptop works too) |
| Pack the model for the Pi (needs PyTorch) | `rig/pi_bundle.py build` | laptop or cloud, once per model |

The Pi needs no PyTorch: only numpy, Pillow, ONNX Runtime, picamera2 and gpiozero.

## 1. Parts and wiring (v1)

Pi 4 2GB, Camera Module 3 (standard), one white LED, 220 Ohm resistor, PN2222 transistor, 1 kOhm resistor.

```
Pi pin 2 (5 V) ── 220 Ω ── LED long leg (+)   LED short leg (−) ── PN2222 collector
Pi pin 13 (GPIO27) ── 1 kΩ ── PN2222 base
Pi pin 14 (GND) ── PN2222 emitter
```

- LED current: (5 V − ~3.1 V LED − ~0.2 V transistor) / 220 Ω ≈ 8 mA, safely under a 5 mm LED's 20 mA.
- Base current: (3.3 V − 0.7 V) / 1 kΩ ≈ 2.6 mA, plenty to switch the transistor fully on.
- **Check the transistor's leg order on the seller's datasheet.** A PN2222A is usually E-B-C (flat face toward
  you, legs down, left to right), but the P2N2222A is C-B-E. Swapped legs mean the LED never lights.
- The LED runs from 5 V, not 3.3 V: through 220 Ω, 3.3 V would give well under 1 mA.
- Camera ribbon: Pi 4 "CAMERA" connector (between the HDMI and audio ports), metal contacts facing the HDMI
  ports. Lift the latch, push the ribbon in, press the latch down. Pi off while plugging in.
- Optics (from the build plan): print 21 mm wide in the model eye (Edmund 73-312 lens), 30 D lens ~4.5 cm in front
  of it, camera 13-14 cm behind the 30 D lens, crossed polarizers on the LED and the camera.

## 2. Pi software (once)

1. On the laptop, use **Raspberry Pi Imager** to write **Raspberry Pi OS (64-bit)** to the SD card. In the
   settings (gear icon): set a host name (e.g. `retina-pi`), user name and password, your Wi-Fi, and turn on SSH.
   The 64-bit system matters: ONNX Runtime has ready-made Pi packages only for 64-bit.
2. Start the Pi, then from PowerShell on the laptop: `ssh <user>@retina-pi.local`.
3. On the Pi:

```bash
uname -m                                  # must print aarch64 (64-bit)
sudo apt update
sudo apt install -y python3-picamera2 python3-gpiozero python3-numpy python3-pil
rpicam-hello --list-cameras               # should list the imx708 (Camera Module 3)
python3 -m venv --system-site-packages ~/rig-venv    # sees the apt packages (picamera2 is only there)
~/rig-venv/bin/pip install onnxruntime
~/rig-venv/bin/python -c "import picamera2, gpiozero, onnxruntime, numpy; print('ok', numpy.__version__)"
mkdir -p ~/Retna.Ai ~/bundles
```

If the last line fails with a numpy error (pip brought a newer numpy than picamera2 was built for), run
`~/rig-venv/bin/pip uninstall -y numpy` and try again: the venv then uses the system numpy.

4. From the laptop (PowerShell, in `C:\Users\a1str\Retna.Ai`), copy the code the Pi needs and the model bundle:

```powershell
scp -r rig preprocess.py <user>@retina-pi.local:~/Retna.Ai/
scp -r <bundle folder, e.g. rig1_pi_bundle> <user>@retina-pi.local:~/bundles/rig1
```

5. On the Pi: `cd ~/Retna.Ai && source ~/rig-venv/bin/activate`, then `python rig/pi_screen.py check` and
   `python rig/capture.py check` (no camera needed; every line should say PASS).

Light test: `python -c "from gpiozero import LED; import time; l = LED(27); l.on(); time.sleep(2); l.off()"`.

## 3. At the rig (every new build: camera, lens, LED or focus moved)

All on the Pi, in `~/Retna.Ai` with the venv active. Put any print in the model eye first.

```bash
python rig/capture.py focus --out rig_settings.json          # sweeps the focus, keeps the sharpest
python rig/capture.py settings --out rig_settings.json       # locks exposure, gain, white balance
python rig/capture.py shoot --settings rig_settings.json --out frames/calib --name calib
python rig/crop.py calibrate --image frames/calib/calib.png --out rig_calib.json
```

Look at `rig_calib_preview.png` (copy it to the laptop with `scp`): the green circle must sit on the retina picture.
If focus says the sharpest point is at the near end of the range, move the camera 1-2 cm further back and redo.

**Set-up prints (>= 200 different ones, no grades needed, never the prints you will score):**

```bash
for i in $(seq -w 1 240); do
  read -p "Put print U$i in the model eye, then Enter " _
  python rig/capture.py shoot --settings rig_settings.json --out frames/setup --name U$i
done
python rig/pi_screen.py setup --bundle ~/bundles/rig1 --calib rig_calib.json --frames frames/setup --out sites/rig_site1
```

Set-up places the quality gate's limits on this rig's own photos and prints how many frames the picture checks
flag; many flags there mean the circle or the focus is off (look at `sites/rig_site1/setup_processed/`).

About "retake": the learned quality score may flag the worst 5% of the set-up frames (`--quality-share 0.05`, the
default since 2026-12-06, the same rule as the clinic gate's PREREG amendment 5), so about 1 print in 20 gets "retake"
from it; the picture checks and the "unfamiliar photo" check add a little on top. Before, the rig copied the EyePACS
share (~30%, because the old limit sat at the 95th percentile of EyeQ "Good" photos only), so ~3 in 10 prints got
"retake". `--quality-share 0.1` (or `bundle` for the share stored in the bundle) changes it; decide before scoring
the prints you will report, and set up again (new `--out`) after changing it.

## 4. Screening prints

One at a time (type the print id, Enter shoots, the answer appears; an empty line stops):

```bash
python rig/pi_screen.py live --site sites/rig_site1 --settings rig_settings.json --out results/live1
```

Or a folder of frames shot earlier:

```bash
python rig/pi_screen.py screen --site sites/rig_site1 --frames frames/session1 --out results/session1
```

Answers: `clear`, `refer`, `unsure_refer` (treat as refer), `retake` (the gate could not read the photo; the
`reason` column says why). Each session writes `answers.csv` and the processed photos the model saw; every answer
is also added to `sites/rig_site1/rig_log.csv`. Compare with `scored_grades.csv` from print_sheets.py afterwards.

## 5. Dry run on the laptop (no parts needed)

PowerShell in `C:\Users\a1str\Retna.Ai` with the venv active (`pip install onnxruntime` once). `--fake synthetic`
is a pretend camera with cartoon rig frames; `--fake <folder>` uses saved frames instead (e.g. ones copied off the Pi).

```powershell
python rig/capture.py focus --out dry_settings.json --fake synthetic
python rig/capture.py settings --out dry_settings.json --fake synthetic
python rig/capture.py shoot --settings dry_settings.json --out dry\setup --name U01 --repeat 8 --fake synthetic
python rig/crop.py calibrate --image dry\setup\U01_1.png --out dry_calib.json
python rig/pi_screen.py setup --bundle <bundle> --calib dry_calib.json --frames dry\setup --out dry\site --min-photos 8 --allow-repeats
python rig/pi_screen.py live --site dry\site --settings dry_settings.json --out dry\live --fake synthetic --names S01 S02
```

Cartoon frames only test the plumbing: their answers mean nothing.

## 6. Making a bundle (laptop or cloud, needs PyTorch)

A ready rig1 bundle (1 view, built and checked in the cloud on 2026-12-06) is in the project files:
`rig1_pi_bundle_2026-12-06/` (model.onnx, gate.npz, bundle.json, bundle_check.csv; `rig1_quality_ref.pt` is the gate
it was made from, copy it to `runs\rig1\quality_ref.pt` on the laptop). To make one yourself:

```powershell
python quality_check.py fit --run runs\rig1 --images $env:USERPROFILE\retina-data\processed_512_enhanced_tight --eyeq-labels ...\Label_EyeQ_train.csv ...\Label_EyeQ_test.csv --eyeq-images $env:USERPROFILE\retina-data\processed_512_enhanced_tight $env:USERPROFILE\retina-data\processed_512_enhanced_tight_unlabeled
python rig/pi_bundle.py build --run runs\rig1 --images $env:USERPROFILE\retina-data\processed_512_enhanced_tight --out bundles\rig1
```

The gate must be fitted on the SAME run as the model (it reads that model's features). Add
`--tta-run runs\rig1_tta` (after `python tta.py --run runs\rig1 ...`) for an 8-view bundle: about 8x slower per photo
on the Pi, with cutoffs chosen on 8-view scores. The build ends with a check: the Pi's numpy + ONNX path must give
the PyTorch tools' scores, gate decisions and answers on real EyePACS validation photos, or it stops.
