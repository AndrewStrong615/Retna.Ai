# Bench rig v1: Raspberry Pi setup

Bench test rig with **printed retinas in a model eye only**. It is not a medical device and gives no diagnosis.
No human eye goes in front of it before a light-safety check (ISO 15004-2), an adult mentor and an approved
study protocol. Section 10 has the light limits built into the software and the light-safety board (hardware
current and time limits), with an exposure estimate: neither clears the rig for human use.

What runs where:

| Step | Program | Where |
|---|---|---|
| **Do the real parts work?** Camera, screen, flash | `rig/device_test.py` | Pi |
| Camera and light: focus, lock exposure and white balance, take photos | `rig/capture.py` | Pi (laptop: `--fake`) |
| **Move the lens by hand and be told, live, when it is in focus** | `rig/focus_live.py` | Pi (laptop: `--fake`) |
| Find the aerial-image circle once | `rig/crop.py calibrate` | Pi or laptop |
| Crop, preprocess, model, quality gate, answer | `rig/pi_screen.py` | Pi (laptop works too) |
| Pack the model for the Pi (needs PyTorch) | `rig/pi_bundle.py build` | laptop or cloud, once per model |
| Light budget, light log, exposure estimate, hardware self-test | `rig/light_safety.py` | Pi (estimate: anywhere) |

The Pi needs no PyTorch: only numpy, Pillow, ONNX Runtime, picamera2 and gpiozero.

## 1. Parts and wiring (v1)

Pi 4 2GB, Camera Module 3 (standard), one white LED, 220 Ohm resistor, PN2222 transistor, 1 kOhm resistor.

```
Pi pin 2 (5 V) ── 220 Ω ── LED long leg (+)   LED short leg (−) ── PN2222 collector
Pi pin 32 (GPIO12) ── 1 kΩ ── PN2222 base
Pi pin 14 (GND) ── PN2222 emitter
```

- This is the v1 wiring: the light is limited by software only (section 10a). The light-safety board (section 10b)
  replaces the 220 Ω resistor and this single transistor with hardware current and time limits.
- **The LED is on GPIO12 (pin 32), not GPIO27 (pin 13) as before 2026-12-07**: the handheld's 2-inch LCD uses
  GPIO27 for its reset line (section 7). If you already wired pin 13, move that one wire to pin 32.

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
   `python rig/capture.py check` and `python rig/light_safety.py check` (no camera needed; every line should say PASS).

Light test: `python -c "from gpiozero import LED; import time; l = LED(12); l.on(); time.sleep(2); l.off()"`.

## 2b. Test the real parts (after wiring, and whenever something seems dead)

```bash
cd ~/Retna.Ai && git pull && source ~/rig-venv/bin/activate
sudo systemctl stop aetheris-ui            # only if the device's screen program starts by itself (it holds the pins)
python rig/device_test.py                  # camera, screen, flash; or name parts: python rig/device_test.py camera flash
```

It takes a photo, puts a test picture and then the device's own screens on the LCD (the last one with the live camera
picture), fires the white LED twice and measures from the photos whether it lit up. The handheld's extra parts are tested only
when named: `python rig/device_test.py buttons halo buzzer`. It asks you what it cannot see itself (y / n / x = not connected, Enter = not sure). Each part ends as WORKS, BROKEN, NOT CONNECTED or
NOT SURE, with the wire or setting to check. Report and photos: `~/aetheris_tests/<date-time>/`.
The flash waits until you press Enter: point it at a wall or a print, **never at an eye**. With the light-safety board
add `--aim-pin 13`: the board's timers are then tested first. The `check` commands of the other programs use pretend
parts and say nothing about your wiring.

## 2c. Put the lens in focus by hand, live (`rig/focus_live.py`)

```bash
cd ~/Retna.Ai && git pull && source ~/rig-venv/bin/activate
python rig/focus_live.py --name F1             # F1 = the print in the model eye; then open http://retina-pi.local:8090/
```

Add `--show` to see the live picture on the rig's own 2-inch screen, and in a window on a monitor plugged into the Pi (also
over SSH; the Pi's desktop must be running). It shows all the camera sees, in focus or not, brightened when dark;
the button **Only the retina** zooms in on the retina and blacks out the rest.
If it circles the wrong thing, click the print in the live picture (**Start over** forgets the click).
Start with `--crop` to have that on from the beginning: once a print is in view, the camera also finds its focus by itself.
Small screen upside down: `--lcd-rotate 270`; dark: `python rig/device_test.py screen`.

Print pitch black through the lens: `--aim-light 0.25` makes the live light five times brighter (the most it allows; model
eye only; no effect with `--aim-pin 13`). If **Take photo**, which uses the full light, is black too, the light is not
getting through the pupil and back: put the LED right beside the camera lens, both in line with the pupil.

LED still too weak: `--flashlight` keeps the rig's LED off, and you hold a phone flashlight right beside the camera lens,
pointing at the practice eye. Everything else works the same. **Model eye only:** a lamp has no timer or light budget.

The camera has to stand about 23 cm (9 1/4 inches) from the practice eye with a true 20 D lens (the two distances below
added up). Much closer, the image floats nearer than the camera can focus and stays blurred wherever the lens is.

**Check the lens first.** Point it at a far lamp or window and measure from the lens to the sharp picture on a wall: a 20 D
gives about 5 cm (2 inches), a 30 D about 3.3 cm. **The V1 bench lens's focal length is unconfirmed** (2026-12-29): andrew says it
is a 20 D, but also measured about 1 inch, which would make it 30-40 D. It is 38 mm wide and 12.7 mm thick, which does not
settle it (the thickness may include the ring). The 20 D distances below hold only if this check gives about 5 cm.

In the whole picture, at 16 cm, a 38 mm wide lens covers about a fifth of the width and a 50 mm wide one a quarter.
Much wider = the camera is too near the lens. White spots are the LED mirrored in the glass; the helper ignores them.

You see the eye but it is blurred: hold the lens still and press **Find focus** (the camera tries every distance from 1 m to
as near as it goes, ~30 seconds, and keeps the sharpest), then **Focus nearer** / **Focus farther** one step at a time.

Open the page on a laptop or phone on the same Wi-Fi, switch **Sound** on, dim the room, and move the lens slowly. Go
through the sharpest point once and out the other side (only then can it know which point was the best), then come back
until it says **IN FOCUS: hold still** and the beeps run together. **Take it for me** shoots by itself at that moment.
Each photo also gets
a retina-only copy in `frames/live/retina/`: full resolution, upright, black around it. A black paper tube between lens and
camera and a dark room keep other things out of the picture. **Fine-tune camera**: hold the lens still and the camera corrects the last bit. Photos, `rig_settings.json` and the light
log land in `frames/live/`.

| Start from (calculated, not measured) | Model eye to lens | Lens to camera | Print width |
|---|---|---|---|
| 20 D lens | about 73 mm | about 160 mm | 18-19 mm (`print_sheets.py --diameter 18`) |
| 30 D lens | about 45 mm | about 145 mm | 21 mm |

### The first clear picture, without a 3D printer (calculated 2026-12-29, not yet tried)

Do one step, look at the picture, and only then go on. Put everything at the same height: tape a ruler to the table, stand
the print against a book, and stand the lens in a slot cut into a small cardboard box (or between two stacks of books with
a bit of clay). Turn the ceiling light off and shine a lamp on the print from the side. Each step adds one thing, so when a picture goes bad you know why.

1. **Which lens is it?** In daylight, hold the lens between white paper and a window across the room. Move it until the far-away view
   is sharp on the paper. Measure lens to paper. About 2 inches = lens A (a real 20 D). About 1 inch = lens B (a 40 D).
   Never point it at the sun.
2. **Camera only.** Print 8 inches (200 mm) from the camera, no lens. It must be sharp. If not, the camera's focus is the problem.
3. **Add the hand lens** (no practice eye): use the "flat print" row.
4. **Add the practice eye:** use the "practice eye" row, with the print 20 mm behind its small lens.

| | Lens A: 50 mm (20 D) | Lens B: 25 mm (40 D) |
|---|---|---|
| Flat print: print to lens | 120 mm (4 3/4 in) | 60 mm (2 3/8 in) |
| Flat print: lens to camera | 196 mm (7 3/4 in) | 154 mm (6 in) |
| Practice eye: eye to lens | 73 mm (2 7/8 in) | 31 mm (1 1/4 in) |
| Practice eye: lens to camera | 160 mm (6 1/4 in) | 135 mm (5 3/8 in) |

**For step 4 the white LED must be 8 mm (5/16 in) from the camera, centre to centre**, just above the camera's lens, and the
practice eye's hole centred between the two. The hand lens shrinks the camera and the LED into that small hole; at 14 mm apart,
with the camera centred, none of the LED's light gets in (`python hardware/optics.py`). Another lens: `python hardware/optics.py --f 48 --clear 32`.

The camera's own focus is held at 11 cm while you move the lens (`--camera-cm`), so the picture can only get sharp at one
lens position. **Model eye only, never a person's eye.** The limits are guesses until real photos exist (`LIMITS`).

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

### Both eyes of one person

When the bundle has a `both_eyes` block (section 6) and a session holds a readable photo of BOTH eyes of one person,
the two are also read together: each eye's score is blended with the other eye's (60% own, 40% other) and judged
with cutoffs chosen for the blended score. On EyePACS validation this is worth +0.0155 AUC for rig1 (0.9185 ->
0.9340; healthy eyes cleared at 90% sensitivity 73.8% -> 80.1%). The single-photo answer is still given; the
pair answer is printed on its own line and goes into the last columns of `answers.csv` (`person`, `pair_with`,
`pair_score`, `pair_answer`, `pair_fellow_answer`).

Which photos belong together: the same person, eyes left and right. Name the prints `21_left` / `21_right` or
`P012-L` / `P012-R`, or (with `--web`) shoot the same print id twice and pick the eye on the results page each time.
A "retake" photo is never blended; photograph that eye again and the pair is made with the new photo.
Not yet on the handheld's screen (the Aetheris UI shows the single-photo answer), and the first print sheets hold
one eye per person, so a both-eyes bench test needs prints of both eyes.

### Where the time goes

```bash
python rig/pi_screen.py bench --site sites/rig_site1 --frames frames/setup
```

prints the median seconds of each step of one photo (read the file, crop, preprocess, JPEG, the network, picture
checks, gate + answer) over 10 saved frames, and writes nothing. Run it on the Pi: the cloud's shares (8 views:
the network 57%, the crop 21%, 0.5 s in all) say little about the Pi's. `--threads 1` shows the network alone on
one core.

`--also <other.onnx>` times a second copy of the network on the same photos and prints how far its scores are from
the bundle's (in cutoff units, and how many photos land on the same side of the cutoff). Made for the 8-bit copy of
rig1 (`model_int8.onnx`, see CLAUDE.md "8-bit copy of the device model"): on EyePACS validation it ranks as well as
the normal file and is 4x smaller, but whether it is FASTER on the Pi's processor is only known once this is run
on the Pi:

```bash
python rig/pi_screen.py bench --site sites/rig_site1 --frames frames/setup --also ~/bundles/model_int8.onnx
```

Nothing reads an 8-bit file for answers yet: the bundle's model.onnx stays the model.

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

### Heat maps ("where the model looked"), optional

```powershell
python rig/pi_bundle.py heatmap --bundle bundles\rig1 --run runs\rig1 --images $env:USERPROFILE\retina-data\processed_512_enhanced_tight
```

adds `model_cam.onnx` (the same network with a third output, the Grad-CAM map) and `heatmap.json` to the bundle and
changes nothing else: model.onnx, bundle.json and every rig set-up stay valid, so no new `setup` is needed. Its check
shows model_cam.onnx gives model.onnx's scores and features (so the answers do not change) and PyTorch's own
Grad-CAM maps. The map comes out of the same model pass (about 5% more model time). Copy both files into EVERY folder
of that bundle on the Pi (e.g. `~/bundles/rig1` and `~/bundles/rig1_8view`: same network, so the same two files).
Then the Aetheris UI shows the map on the result screen (menu: "Heat map: on/off"; `run --no-heatmap` to skip it),
and `pi_screen.py screen --heatmaps` writes `<out>/heatmaps/<frame>.png`. A heat map is a visual aid (where the
evidence the model used sits), not a lesion detector and not a diagnosis.

### Lesion marks (points of interest), optional

```powershell
python rig/pi_bundle.py marks --bundle bundles\rig1 --head runs\poi1 --data <folder from lesion_head.py prepare>
```

adds `model_marks.onnx` and `marks.json` to the bundle and changes nothing else, so no new `setup` is needed.
model_marks.onnx is the same network as model.onnx with two more outputs: the heat map and the lesion head's maps
(`lesion_head.py`: a small extra part that reads the network's feature maps and draws, per lesion kind, a grid of
4 x 4 px cells). Its check shows the scores and features are model.onnx's, so the answers do not change. Copy both
files into the bundle folder(s) on the Pi, then

```bash
python rig/pi_screen.py screen --site sites/rig_site1 --frames frames/session1 --out results/session1 --marks
```

also writes `results/session1/marks/<frame>.png`: the processed photo with rings around what the head takes for
microaneurysms (cyan), haemorrhages (red), hard exudates (yellow) and soft exudates (pink), and prints the kinds
found per photo. Add `--heatmaps` for the heat maps from the same pass. What it is not: a finding. The head learned
from 383 outlined photos (DDR's lesion set, CC BY-NC-SA 4.0: research use only, not commercial), it misses lesions
and marks some things that are not lesions, and it has never seen a photo of a print. A photo without marks is NOT
shown to be healthy, and no answer depends on the marks. On the handheld's screen: add `--marks` to `rig/aetheris_ui.py run` (rings for haemorrhages and hard exudates; menu "Lesion marks: on/off").

### Both eyes, optional

```powershell
python rig/pi_bundle.py both-eyes --bundle bundles\rig1_8view --val runs\rig1_tta
python rig/pi_bundle.py both-eyes --bundle bundles\rig1 --val runs\rig1
```

writes a `both_eyes` block into the bundle's bundle.json: the fellow-eye weight (0.40) and the cutoffs of the blended
score, all chosen on the SAME validation scores the bundle's own cutoff came from (the run's folder for a 1-view
bundle, its `_tta` folder for an 8-view one; any other folder is refused). model.onnx and gate.npz are not touched, so
no new `setup` is needed: copy the new bundle.json over the old one on the Pi. Its check: the Pi's own blend gives
`analyze.py --both-eyes`'s score on every validation eye. Ready-made rig1 files: project files, `rig1_both_eyes_2026-12-22/`.

## 7. The screen and the buttons (Aetheris UI, `rig/aetheris_ui.py`)

The handheld shows each answer on a 2-inch 240 x 320 SPI LCD (ST7789, Waveshare-style) behind the back "visor",
and has two buttons: the **trigger** (the lever microswitch under the index finger) and the **focus** button (thumb).
The UI runs on top of `rig/pi_screen.py`: same answers, same answers.csv and rig_log.csv as `live`.

Wiring (BCM GPIO, physical pin in brackets). Nothing here clashes with the camera ribbon or the LED (GPIO12):

| Part | Wire | Pi pin |
|---|---|---|
| LCD | VCC / GND | 3.3 V (1) / GND (6) |
| LCD | DIN / CLK / CS | GPIO10 MOSI (19) / GPIO11 SCLK (23) / GPIO8 CE0 (24) |
| LCD | DC / RST / BL | GPIO25 (22) / GPIO27 (13) / GPIO18 (12) |
| Trigger microswitch | COM / NO | GND (34) / GPIO5 (29) |
| Focus button | either leg / other leg | GND (39) / GPIO6 (31) |
| White LED transistor base (1 kΩ) | | GPIO12 (32) |

The buttons need no resistors (the Pi's own pull-ups). The halo LED strip goes on GPIO20 (38), SPI1's data pin: section 9.

Once, on the Pi:

```bash
sudo raspi-config nonint do_spi 0         # turn SPI on, then: sudo reboot
sudo apt install -y python3-spidev fonts-inter
cd ~/Retna.Ai && git pull && source ~/rig-venv/bin/activate
python rig/aetheris_ui.py check           # every line PASS (no screen or camera needed)
python rig/aetheris_ui.py fonts           # should list Inter
```

Try it (Ctrl-C or `q` + Enter to stop):

```bash
python rig/aetheris_ui.py demo --display lcd --buttons terminal       # made-up answers; Enter = trigger, f = focus, m = menu
python rig/aetheris_ui.py demo --display lcd                          # same, with the real buttons
python rig/aetheris_ui.py run --site sites/rig_site1 --settings rig_settings.json --display lcd --first S001
python rig/aetheris_ui.py run --site sites/rig_site1 --settings rig_settings.json --display lcd --fake frames/session1   # no camera yet
```

- Picture upside down: add `--lcd-rotate 270`. Colours negative: `--lcd-no-invert`. Red and blue swapped: `--lcd-bgr`.
  Noise or stripes: `--lcd-mhz 20`.
- On a desktop (Pi desktop, Windows, Mac): leave out `--display lcd` to get a window (Space = trigger, F = focus,
  M = menu, Q = quit). Windows PowerShell: `python rig\aetheris_ui.py demo`.
- Each `run` writes into `<site>/sessions/ui-<date-time>/` (frames, processed photos, answers.csv); `--out` to choose.

**Aiming (live preview).** Between shots the screen shows what the camera sees, zoomed on the calibrated circle
(`rig/crop.py calibrate`), under the white LED dimmed to 5% (`--aim-light`; 25% until 2026-12-08, lowered for the
light budget, section 10): move the print / model eye until the
glow sits in the ring and the screen says READY, then pull the trigger. FOCUS switches the aiming light off and on;
it also goes off by itself after 30 s without a press (`--aim-timeout`). Full brightness only for the photo, with the
locked settings, as before. `--no-aim` = the old still screen. Model eye only. Two Pi settings help it run smoothly:

```bash
sudo sed -i 's/$/ spidev.bufsiz=65536/' /boot/firmware/cmdline.txt     # once: whole SPI frames per call; then reboot
python rig/aetheris_ui.py bench          # how long each step of a preview frame takes on this Pi
```

Bench check once the LED is wired: in the aiming preview there should be no dark bands across the picture (if there
are, the LED's PWM beats with the rolling shutter: try `--aim-light 1` to confirm, and tell Claude), and a photo
taken after aiming should look exactly like one taken with `capture.py shoot` (capture_log.csv shows no warnings).

Start at power-on (optional): copy `rig/aetheris/aetheris-ui.service` to `/etc/systemd/system/`, change its paths
if yours differ, then `sudo systemctl enable --now aetheris-ui`. With `--allow-shutdown` in it, the menu's
"Shut down" powers the Pi off cleanly (pulling the power can damage the SD card).

## 8. The results page on a phone or laptop (`--web`)

Alejandro's results page (`src/screenings.html`) can show every answer live, with the photo, on any phone or laptop on
the same Wi-Fi as the Pi. The Pi serves it itself (Python's own web server, nothing to install). Add `--web`:

```bash
python rig/aetheris_ui.py demo --display lcd --buttons terminal --web     # made-up answers: try it now, no camera
python rig/aetheris_ui.py run --site sites/rig_site1 --settings rig_settings.json --display lcd --first S001 --web
python rig/pi_screen.py live --site sites/rig_site1 --settings rig_settings.json --out results/live1 --web
```

It prints the address; open it in the phone's browser: `http://192.168.50.139:8080/` (or `http://aetherisv1.local:8080/`).

- Before each print, tap **Left eye** or **Right eye** on the page's Ready screen (or press L / R on a keyboard).
  The choice stays until you change it and is saved with each answer (`eye` column in answers.csv and rig_log.csv).
- After a result, pressing TRIGGER for the next print puts the page back on Ready.
- Another port: `--web 8000`. Port taken: another screener is still running (`sudo systemctl stop aetheris-ui`).
- Home network only: no password. It serves only the page, the latest answer and the session's processed photos.
- `python rig/results_web.py serve --folder <session>/web` shows a finished session's last answer again.

## 9. The halo lights (`rig/aetheris/halo.py`)

The ring round the barrel shows the state without looking at the screen: cyan breathing = ready, dark while the
photo is taken, cyan spinning = analysing, then **green steady = CLEAR**, **red heartbeat = REFER**, **amber rocking
= UNSURE**, **blue blinks = RETAKE**. Each answer moves differently as well as having its own colour, for people who
cannot tell red from green. Try it with no parts: `python rig/aetheris_ui.py demo --halo preview` (the ring is drawn
beside the screen) or `python rig/aetheris_ui.py halo --gif halo.gif`.

Part (not in the v1 order): a **5 mm wide WS2812B-2020 LED strip, 5 V, 144 or 160 LEDs per metre** (eBay,
AliExpress or Amazon, ~$10-15 for 1 m; an SK6812-mini strip of the same width works too). The case's channel
(PR 37) takes ~165 mm of it: **24 LEDs at 144/m, 26 at 160/m** (cut on the copper pads between LEDs; tell the UI with
`--halo-leds`). Also a **74AHCT125** level shifter (~$1.50, e.g. Adafruit 1787), a 330 Ω resistor and a 100-470 µF
capacitor (6.3 V or more).

```
Pi pin 4  (5 V)  ──────────────────────────────── strip 5V   (+ capacitor + leg)
Pi pin 30 (GND)  ──────────────────────────────── strip GND  (+ capacitor − leg)
Pi pin 38 (GPIO20, SPI1 MOSI) ── 74AHCT125 1A │ 1Y ── 330 Ω ── strip DIN (the arrow on the strip points AWAY from DIN)
74AHCT125: pin 14 VCC → 5 V, pin 7 GND → GND, pin 1 (1OE) → GND
```

- Why the level shifter: the strip runs at 5 V and wants at least ~3.5 V for a "high"; the Pi gives 3.3 V. It often
  works without one, then flickers on a warm day. No shifter to hand: a 1N4001 diode in the strip's 5 V wire (strip
  at ~4.3 V) usually makes 3.3 V enough.
- Why GPIO20 and not GPIO13 (the earlier plan) or GPIO18: the usual library (rpi_ws281x) drives these strips from
  the PWM pins (12/13/18), but it needs root, turns off the Pi's audio, and GPIO12/18 are already the white LED
  and the screen's backlight. halo.py instead sends the LED bits down the Pi's second SPI bus (hand-written, about
  30 lines): no root, no extra library. The screen keeps SPI0; SPI1's data pin is GPIO20.
- Current: the UI caps the strip at 400 mA (`--halo-max-ma`) and runs it at 30% brightness (`--halo-brightness`);
  a colour pattern draws ~50-150 mA. Full white on every LED would be ~1 A, too much for the Pi's 5 V pin.

Once, on the Pi (turns on SPI1 with its unused chip-select moved off GPIO18, the backlight's pin, and keeps the
core clock steady, since the SPI clock comes from it and the LEDs need a steady 6.4 MHz):

```bash
echo "dtoverlay=spi1-1cs,cs0_pin=16" | sudo tee -a /boot/firmware/config.txt
echo "core_freq_min=500" | sudo tee -a /boot/firmware/config.txt
sudo reboot
ls /dev/spidev1.0                                   # should exist
python rig/aetheris_ui.py halo --halo spi           # every pattern in turn, 4 s each (Ctrl-C to stop)
python rig/aetheris_ui.py demo --display lcd --halo spi
```

- Wrong colours (green and red swapped): `--halo-order RGB`. An RGBW strip: `--halo-order GRBW`.
- The spinner starts at the wrong place or turns the wrong way: `--halo-first-deg` (where LED 0 sits, degrees
  clockwise from the top; default 180, the bottom, where the wires come in) and `--halo-reverse`.
- Nothing lights: check the strip's arrow (data goes in at DIN), the shared ground, and `ls /dev/spidev1.0`.
- Add `--halo spi` to the `ExecStart` line of `aetheris-ui.service` to have it at power-on.


## 10. Light safety (`rig/light_safety.py` and the light-safety board)

> **Model eye only. Nothing in this section clears the rig for a human eye.** The numbers are design estimates from
> catalogue values and worst-case assumptions, not measurements, and the limit values come from secondary sources
> (ISO 15004-2 and ANSI Z80.36 are paywalled; check them against a purchased copy). Before any person looks into the
> rig: a qualified lab measures it to ISO 15004-2 / ANSI Z80.36, an adult mentor signs off, and an approved study
> protocol (IRB) is in place.

Why this matters: the 30 D lens puts most of the LED's light that enters the pupil onto the retina, as an indirect
ophthalmoscope does. Retinal light damage comes in two kinds: **photochemical** (blue light; it adds up over time like
a sunburn, so what counts is the dose) and **thermal** (heating; what counts is the power per area). A white light
does not make the eye blink in time, and a dilated pupil lets everything in, so the device itself must limit the light.

**Status (2026-12-08):** the software limits (10a) and the estimate (10c) are done and checked on the CPU; the board
(10b) is designed but NOT built. Next, in order: (1) build the board and pass `python rig/light_safety.py hwtest`;
(2) measure the real LED with a borrowed meter and rerun `estimate` with the `--measured-*` values; (3) check the
limit values against purchased copies of ISO 15004-2 / ANSI Z80.36. None of these clears the rig for a human eye.

### 10a. What the software does now (works on the v1 wiring too)

Every program that switches the LED (`capture.py`, `pi_screen.py live`, `aetheris_ui.py run`) now goes through
`SafeLights`:

- **Light budget per eye.** Each period of light is timed and turned into an estimated retinal dose (A-weighted,
  J/cm²). Each eye (on the bench: each print id) may get **20% of the 2.2 J/cm² dose ceiling in 24 h** (0.44 J/cm²;
  the code never allows more than 50%). A flash that could go over is refused: the light stays off and no photo is
  taken (`LIGHT SAFETY: ...` in the terminal, "Light limit reached" on the screen). Aiming may not use the share kept
  for 3 photos.
- **Watchdogs.** The flash is switched off after **0.7 s** and aiming after **60 s** (or when its budget share is
  used) by a timer thread, even if the program hangs between "on" and "off".
- **Log.** Every period of light is a row in `light_log.csv` in the output folder (time, eye, flash/aim, level,
  seconds, dose, that eye's total, % of budget, and why it ended: normal, watchdog cut, refused) and in the running
  ledger `~/.aetheris/light_ledger.csv`, which also keeps the budgets across restarts. `python rig/light_safety.py
  ledger` lists each eye's total.
- **Aiming light 5% instead of 25%** (`--aim-light`). Under the worst-case estimate below, the white aiming light at
  25% would have been most of an eye's dose (its whole budget in ~13 s). Auto exposure (up to 1/10 s and more gain)
  makes up the dimmer preview.
- `capture.py focus` sweeps under the dim aiming light (not the flash), and `capture.py settings` lets auto exposure
  settle over a few 0.6 s flashes instead of one 2 s light. Both are bench steps on the model eye: their light is
  logged and cut by the watchdogs but not budgeted.
- No IR light is allowed (`--light ir` is refused): it has no exposure model, and IR causes no blink at all.

On the v1 wiring all of this is software. If the Pi or the program freezes in the wrong place, only the 220 Ω
resistor limits the light. That is why the board below adds hardware limits.

### 10b. The light-safety board (hardware limits)

Three hardware limits, each working whatever the software does:

1. **Current limit.** A constant-current sink (two PN2222s and a 68 Ω resistor) holds the flash at ~9 mA
   (Vbe ≈ 0.62 V / 68 Ω; 8-10 mA over temperature), whatever the 5 V supply or the LED's forward voltage does. The
   47 Ω and 68 Ω resistors stay in the path, so even with **every transistor shorted** the current cannot pass ~20 mA,
   the LED's own rating.
2. **Time limit with lock-out.** A dual 555 timer (TLC556). Timer A starts on each rising edge of GPIO12 and lets the
   flash be on for **at most ~1.1 s**, then cuts it **even if GPIO12 stays high** (the Pi hung). When timer A ends,
   timer B holds timer A in reset for **~2.0 s**: no new flash in that time, however the pin is toggled. A runaway
   program can light the flash at most ~45% of the time. The software's 0.7 s watchdog sits below timer A, and it
   waits 2.5 s between flashes so it never runs into the lock-out.
3. **A separate, fixed-dim aiming path.** GPIO13 (physical pin 33; not physical pin 13, which is GPIO27, the LCD's
   reset) switches the LED through 10 kΩ: ~0.25 mA, about 1/20 of the flash's
   light, set by the resistor. A stuck aiming light can never be bright, and the flash pin is never PWM-dimmed (each
   PWM pulse would restart timer A).

Plus a **self-test**: timer A's output is read back on GPIO26. `python rig/light_safety.py hwtest` holds GPIO12 high
and checks that timer A cuts the flash after 0.88-1.32 s, that an immediate new edge is locked out, and that the
lock-out lasts 1.6-2.5 s. With the board (`--aim-pin 13`), the programs refuse the flash until a self-test has passed in
the last 24 h.

Single faults (one part fails):

| Fault | What still limits the light |
|---|---|
| The program hangs with the flash on | Timer A (~1.1 s), then the lock-out; the software watchdog if only a thread hangs |
| The program fires flash after flash | The lock-out (≤ ~45% on), the per-eye budget (refused after ~7 photos) |
| GPIO13 (aiming) stuck on | The 10 kΩ resistor (~0.25 mA); the aiming watchdog |
| Q_A (GPIO switch) shorted | Timer A and the lock-out |
| Q1 (current limiter) shorted | GPIO12 via Q_A (software only, current ≤ ~20 mA): **not caught by the self-test**; the multimeter check is |
| Timer A output stuck high | Q_A (software); the self-test fails, so the programs refuse the flash |
| Wrong resistor fitted | The multimeter check before first use |

Schematic (PN2222: check the leg order on the seller's datasheet, as in section 1):

```
LED drive                                         5 V (Pi pin 2)
                                                    │
                                                  47 Ω   (backstop)
                                                    │
                                                   LED   long leg (+) up, short leg (−) down = node K
                               ┌────────────────────┴──────────────────────┐
                        FLASH  │                                    AIM     │
                         Q_A collector                                    10 kΩ
     GPIO12 (pin 32) ─ 1 kΩ ─ Q_A base                                      │
                         Q_A emitter                                    Q3 collector
                               │                 GPIO13 (pin 33) ─ 1 kΩ ─ Q3 base
                         Q1 collector                                   Q3 emitter ─ GND
  556 pin 5 (OUT A) ─ 4.7 kΩ ─ Q1 base ─────── Q2 collector
                         Q1 emitter ─ node S ─ Q2 base
                               │               Q2 emitter ─ GND
                             68 Ω  (sets the flash current)
                               │
                              GND

TLC556 (dual CMOS 555): pin 14 = 5 V, pin 7 = GND; 100 nF and 10 µF from pin 14 to GND, close to the chip.

  Timer A (max on-time, 1.1 x 100 kΩ x 10 µF = 1.1 s)     Timer B (lock-out, 1.1 x 180 kΩ x 10 µF = 2.0 s)
  pins 1 + 2 joined ─ 100 kΩ ─ 5 V                       pins 13 + 12 joined ─ 180 kΩ ─ 5 V
  pin 2 ─ 10 µF (− to GND) ─ GND                          pin 12 ─ 10 µF (− to GND) ─ GND
  pin 3 ─ 10 nF ─ GND                                    pin 11 ─ 10 nF ─ GND
  pin 4 (RESET A) = node ARM                             pin 10 (RESET B) ─ 5 V
  pin 6 (TRIG A) = node EDGE A                           pin 8 (TRIG B) = node EDGE B
  pin 5 (OUT A) ─ 4.7 kΩ ─ Q1 base (above)               pin 9 (OUT B) ─ 10 kΩ ─ Q_L base
  pin 5 (OUT A) ─ 10 kΩ ─ GPIO26 (pin 37) ─ 18 kΩ ─ GND   (read-back, ~3.2 V: never feed 5 V into a Pi pin)

  ARM:     GPIO12 ─ 10 kΩ ─ ARM;  ARM ─ Q_L collector;  Q_L emitter ─ GND      (lock-out pulls ARM low)
  EDGE A:  GPIO12 ─ 10 kΩ ─ Q_T base;  Q_T emitter ─ GND;  Q_T collector ─ 10 kΩ ─ 5 V;
           Q_T collector ─ 10 nF ─ EDGE A;  EDGE A ─ 10 kΩ ─ 5 V;  BAT85 from EDGE A (anode) to 5 V (cathode)
  EDGE B:  556 pin 5 ─ 10 nF ─ EDGE B;  EDGE B ─ 10 kΩ ─ 5 V;  BAT85 from EDGE B (anode) to 5 V (cathode)
  Pull-downs (LED off while the Pi boots): GPIO12 ─ 100 kΩ ─ GND;  GPIO13 ─ 100 kΩ ─ GND
  Grounds: Pi pin 39 (or 34) to the board's GND.
```

How the timer part works, step by step: GPIO12 goes high. Q_T turns on, its collector drops from 5 V to ~0 V, and
the 10 nF capacitor passes that drop to TRIG A as a ~0.1 ms low pulse, which starts timer A (OUT A high). OUT A feeds
the current limiter's base (Q1), and GPIO12 also turns on Q_A, so the LED lights. When the program switches GPIO12 low,
Q_A turns off and ARM goes low, which resets timer A at once. If the program does NOT switch it off, timer A ends on its
own after 1.1 s. Either way OUT A falls, the second 10 nF capacitor passes that fall to TRIG B, timer B starts and
turns on Q_L, which holds ARM (timer A's reset) low for 2 s. A held-high GPIO12 can never restart timer A: only a new
rising edge after the lock-out can. The BAT85 diodes stop the capacitor's upward kick from pushing the trigger pins
above 5 V.

Parts (prices are search snapshots, Dec 2026; check the cart). You already have the LED and PN2222s from v1 (6 are
needed: Q_A, Q1, Q2, Q3, Q_T, Q_L).

| Part | Qty | Example | Approx. price |
|---|---|---|---|
| TLC556CN dual CMOS timer, DIP-14 (CMOS: its output reaches 5 V, so the read-back works; a bipolar NE556 does not) | 1 | DigiKey 296-1859-5-ND | $2.03 |
| 14-pin DIP socket (optional, so the chip can be swapped) | 1 | any | $0.30 |
| Resistors 1/4 W, 1%: 47 Ω, 68 Ω, 4.7 kΩ, 18 kΩ, 180 kΩ (1 each); 1 kΩ (2); 100 kΩ (3); 10 kΩ (8) | 18 | DigiKey / Mouser, carbon or metal film | ~$2 |
| Electrolytic capacitors 10 µF, 16 V or more | 3 | any | ~$0.75 |
| Ceramic capacitors 10 nF (4), 100 nF (1) | 5 | any | ~$0.75 |
| BAT85 Schottky diodes (1N5817 also works) | 2 | any | ~$0.60 |
| PN2222 transistors, if you have fewer than 6 | 10 | Adafruit 756 | ~$4 |
| Half-size perma-proto board | 1 | Adafruit 1609 | ~$4.50 |
| Multimeter with a 200 mA DC range (if you have none) | 1 | any basic one | ~$15-25 |
| **Board total** | | | **~$12 + shipping (~$5-7), plus the multimeter if needed** |

To measure later (borrow, do not buy): a luminance meter or a calibrated camera (the LED's luminance), an optical power
meter with a 7 mm aperture (e.g. a Thorlabs PM100D + S120C, ~$1,300-1,500 new: a university optics or physics lab has
them), and a spectroradiometer. A formal ISO 15004-2 classification is done by an accredited test lab.

Build and test, in this order:

1. Build the board with the LED **not** yet in its socket in the case. Pi off.
2. **Multimeter check of the current** (catches a wrong resistor or a shorted transistor): put the meter (200 mA DC
   range) in series with the LED. `python -c "from gpiozero import LED; import time; l = LED(12); l.on(); time.sleep(0.5); l.off()"`
   shows the flash current for ~0.5 s: expect **8-10 mA**. Hold it longer (`time.sleep(3)`): the light must go out by
   itself after ~1.1 s. `... LED(13) ...`: expect **0.2-0.3 mA**. Anything above 11 mA or 0.4 mA: stop and check
   the 68 Ω and 10 kΩ resistors. Note the readings in your lab notebook (and in `light_safety.py estimate --at-ma`).
3. `python rig/light_safety.py hwtest` (pointing at a wall): every line PASS, saves `~/.aetheris/light_selftest.json`.
   Repeat it each day you use the rig (the programs refuse the flash with an older or failed result).
4. Use the board: add `--aim-pin 13` to `capture.py focus/settings/shoot`, `pi_screen.py live` and
   `aetheris_ui.py run` (also in the `ExecStart` line of `aetheris-ui.service`).

### 10c. The exposure estimate

`python rig/light_safety.py estimate` (board) and `--board v1`. How it is computed:

- **Source brightness, worst case:** the LED's catalogue intensity is a MINIMUM (15 cd at 20 mA, ±12° beam), so assume
  2x (30 cd); its light (~6 lm) is assumed to leave a bare 0.3 x 0.3 mm die. Luminance = flux / (π x area) = 2.1 x 10⁷
  cd/m². A real phosphor LED glows over its whole ~0.8 mm cup, so it is likely ~5x dimmer than this.
- **Retinal irradiance, an upper bound for ANY optics:** lenses cannot make a source look brighter than it is
  (radiance is conserved), so with the pupil completely filled with the LED's light: E = τ x L x π (d/2)² / f², with
  d = 7 mm (dilated), f = 17 mm, τ = 0.9. The crossed polarizer (~0.4) is not counted, in case it falls off.
- **Spectrum:** a model of a cool-white LED (blue chip at 452 nm + yellow phosphor), weighted with A(λ) (photochemical,
  aphakic) and R(λ) (thermal) as tabulated by ICNIRP. A spectrometer reading would replace it.
- **Current:** each light at its worst-case current, light output ∝ current^0.85.

Board, worst case:

| Light | Current | Retinal A-weighted (dose rate) | x Group 1 photochem | Retinal R-weighted | x Group 1 thermal | x Group 2 thermal at 1 s | Cornea x Group 1 | Seconds to the 2.2 J/cm² ceiling |
|---|---|---|---|---|---|---|---|---|
| flash | 10 mA | 130.8 mW/cm² | 595 | 1.53 W/cm² | 2.18 | 0.31 | 0.080 | 17 |
| aim | 0.26 mA | 5.8 mW/cm² | 26 | 0.07 W/cm² | 0.10 | 0.01 | 0.004 | 379 |
| fault: every transistor shorted | 20 mA | 234.3 mW/cm² | 1065 | 2.73 W/cm² | 3.90 | 0.55 | 0.143 | 9 |

Per-eye budget (20% of the ceiling, 0.44 J/cm² in 24 h): 3.4 s of flash (~7 photos of 0.5 s) or 76 s of aiming. With
the hardware timer the flash is on at most ~45% of the time even if the software runs away, so the ceiling would be
reached after ~37 s at the earliest (the software budget refuses long before). v1 wiring: flash 135 mW/cm², aiming at
5% PWM 6.7 mW/cm² (at the old 25%: ~34 mW/cm²).

Limits used (lower value where sources differ): Group 1 photochemical 220 µW/cm² (A-weighted; a 2024 draft is quoted
at 440); Group 1 thermal 0.7 W/cm² (R-weighted); Group 1 cornea/lens 4 W/cm²; photochemical dose ceiling 2.2 J/cm²
(ANSI Z80.36-2021, quoted; ISO 15004-2 is quoted at 10 J/cm²); thermal for 0.25-2500 s: 5.0 t^-0.25 W/cm² (ISO
15004-2:2024, quoted; ANSI: 6 t^-0.25).

Reading, under these worst-case assumptions:

- **The flash makes the rig a "Group 2" instrument**, like every fundus camera and indirect ophthalmoscope: its
  photochemical rate is far above the Group 1 ("no hazard at all") level, so the dose has to be limited in time. One
  0.5 s photo is ~65 mJ/cm², ~3% of the ceiling; the ceiling would take ~17 s of flash (~34 photos).
- **Thermal is not the limit for the flash:** 1.5 W/cm² for at most ~1.1 s is ~1/3 of the time-dependent limit at 1 s.
  It is above the Group 1 continuous level (0.7 W/cm²), which is one more reason the flash must stay short: the
  hardware timer makes that true even when the software fails.
- **The white aiming light is also above Group 1 for photochemical damage** (26x on the board), so aiming time is
  budgeted too. Real devices aim with near-infrared light; that needs a NoIR camera and its own IR limits.
- **The cornea and lens are far below their limit** (<0.15x even in the fault case).
- **The double fault** (every transistor shorted AND the software stuck) is the one case with no time limit: ~9 s to
  the ceiling. The multimeter check and the daily self-test are there to catch the parts of it they can.

What must be measured before these numbers mean anything (none of this is done yet):

1. LED current, flash and aim (multimeter, step 2 above): replaces the worst-case current.
2. Timer A and lock-out times (the self-test measures them every day).
3. The LED's luminance at its real current: `estimate --measured-luminance <cd/m²> --at-ma <mA>` (a luminance meter,
   or a lab). Expected to lower every number ~5x.
4. Optical power at the eye position through a 7 mm aperture, and the lit spot's diameter on the model-eye print:
   `estimate --measured-power-mw <P> --spot-mm <D> --at-ma <mA>` (the larger of the two estimates is used).
5. The spectrum (spectroradiometer): UV and blue content. White phosphor LEDs emit almost nothing below 400 nm, but the
   Group 1 UV limits are tiny, so it must be measured, not assumed.
6. Then the real thing: a lab measurement and classification to ISO 15004-2 / ANSI Z80.36, a mentor and an IRB-approved
   protocol, and the maximum exposure time written into the instructions, before anyone's eye is in front of it.

## 11. Point-and-shoot: auto-capture, the burst and the beeper (`rig/aetheris/autocapture.py`)

On by default (`--auto on`): on the aim screen the device says the one thing to fix ("Move left", "Move closer",
"Tilt: glare", "Find focus", "Hold still"), and once the aerial image is centred, the right size, glare-free, at its
sharpest and still for ~0.5 s, it takes the photo itself: white LED full, a burst of 3 full-resolution frames
(`--burst`), the sharpest kept. TRIGGER still shoots by hand at any time. After an answer it waits until the old print
is taken out (the picture goes dark for ~0.4 s) before it will shoot the next one. Menu: "Auto-capture: on/off".
`<session>/frames/burst_log.csv` lists every burst: auto or manual, each frame's sharpness, which was kept, and the
time from the lock to the first frame. Model eye and prints only.

The auto shot uses the same lights as every other shot (section 10): the flash goes through `SafeLights`, counts
against that print's light budget, and is refused ("Light limit reached", no photo) once the budget is used. The burst
keeps the flash short on purpose: its wait for the camera is cut so that the whole burst ends well inside the
0.7 s flash watchdog (`capture.BURST_FLASH_SHARE`).

Faster sharpness for the burst (Alejandro's `src/sharpness.cpp`), once per Pi; without it numpy is used (same number):

```bash
cd ~/Retna.Ai && g++ -O2 -shared -fPIC -o src/libsharpness.so src/sharpness.cpp   # or: python rig/fast_sharpness.py build
python rig/fast_sharpness.py check
```

Faster aiming preview (Alejandro's `src/aimfast.cpp`: the camera thread's YUV420 -> RGB and the ring's sharpness and
glare), once per Pi; without it numpy is used (same answers). `bench` prints numpy against C++ for both steps:

```bash
cd ~/Retna.Ai && g++ -O2 -shared -fPIC -o src/libaimfast.so src/aimfast.cpp       # or: python rig/fast_aim.py build
python rig/fast_aim.py check
python rig/aetheris_ui.py bench
```

Beeps (optional, `--beep buzzer`): ticks that speed up as the image comes in, quick ticks during the countdown, a
rising chirp when it shoots. Part: a **passive** piezo buzzer (~$1; an active one ignores the tone and only buzzes).

```
Pi pin 16 (GPIO23) ── 100 Ω ── buzzer + ;  buzzer − ── Pi pin 14 (GND)
```

```bash
python rig/aetheris_ui.py demo --display lcd --beep buzzer      # hear it with the cartoon demo
python rig/aetheris_ui.py run --site ~/sites/rig_site1 --settings ~/rig_settings.json --display lcd --beep buzzer
```

`--beep audio` plays the same tones through the Pi's sound output (3.5 mm jack or a USB speaker) with `aplay`.
`--auto off` gives the old behaviour (READY, then TRIGGER); `--burst 1` takes one frame per shot.
The limits (`autocapture.LOCK`, `aim.AIM_LIMITS`) and the direction words (`autocapture.GUIDE_WORDS`, `SIZE_CLOSER`)
are guesses until the real camera is tried: whether "Move left" means moving the device left or right depends on
the optics, so check it on the first prints and swap the words if needed.

**First real-print checks for auto-capture** (nothing below has run on the real camera yet; write down what you see):

1. Direction words: move the device by hand and check that "Move left/right/up/down" and "Move closer/back" point the
   right way. If they are mirrored, swap them in `autocapture.GUIDE_WORDS` or flip `SIZE_CLOSER`.
2. Lock limits: on ~20 prints, note how often it locks and how long it takes. If it never locks, loosen
   `autocapture.LOCK` (focus 0.90, steady 0.04) or `aim.AIM_LIMITS` (centre 8%, size 90-110%, ring 85%, glare 0.5%) one
   at a time; if it fires on blurry or off-centre shots, tighten them.
3. Speed: `python rig/aetheris_ui.py bench` with auto on (preview frames per second on the Pi 4), and the lock-to-first-
   frame time in `burst_log.csv` (want well under a second, or the hand has moved).
4. Burst choice: open a few bursts' frames and check that the kept one really is the sharpest.
5. Print swap: take a print out and put the next one in; it should not shoot until the new print is in and steady.
6. Light: the aiming light stays at its dim level (`AIM_LIGHT`, 5%) while aiming and goes off after 30 s without a
   press; each burst appears in `light_log.csv` as one flash under its print id, well inside the 0.7 s watchdog.
7. Build `src/libsharpness.so` and `src/libaimfast.so` on the Pi (`fast_sharpness.py check` and `fast_aim.py check`
   must pass) and, if fitted, try the buzzer.

## 12. The retrain loop: how a better model replaces this one (`rig/improve_loop.py`)

The device never changes itself. It runs one frozen bundle, the **champion**. A new model (a **challenger**) is trained
somewhere else from new and corrected photos, and it replaces the champion only if it passes seven gates that were
fixed before it was trained, and a person signs. `rig/improve_loop.py` keeps the books for that. Everything lives in
one folder (here `~/loop`); model eye and prints only.

After each session:

```bash
# 1. every new print gets its split for good (train 70%, gate 15%, sealed 15%, from a hash of its id)
python rig/improve_loop.py intake --ledger ~/loop/ledger.csv --answers ~/results/session1/answers.csv
# the first print sheets are EyePACS VALIDATION eyes: they may judge a model, never train one
python rig/improve_loop.py intake --ledger ~/loop/ledger.csv --answers ~/results/batch1/answers.csv \
    --assign gate --reason "EyePACS validation eyes"
# 2. the true grades, once somebody has looked them up (append-only; a changed grade is a new row)
python rig/improve_loop.py correct --ledger ~/loop/ledger.csv --grades prints/batch1/scored_grades.csv --by andrew
# 3. which prints to grade next: the ones the model found hard, a random 10%, and ALL gate and sealed prints
python rig/improve_loop.py pick --ledger ~/loop/ledger.csv --answers ~/sites/rig_site1/rig_log.csv \
    --site ~/sites/rig_site1 --near 20 --out ~/loop/pick1        # to_label.csv does not show the model's answer
# 4. the graded TRAIN prints, for the fine-tune (gate and sealed prints never come out of here)
python rig/improve_loop.py export --ledger ~/loop/ledger.csv --out ~/loop/train_labels.csv
```

Judging a challenger: set up a site for its bundle (section 3), screen the SAME session folder with both, then

```bash
python rig/improve_loop.py challenge --ledger ~/loop/ledger.csv \
    --champion ~/results/gate_champ/answers.csv --challenger ~/results/gate_chall/answers.csv \
    --champion-bundle ~/bundles/rig1 --challenger-bundle ~/bundles/rig2 \
    --clean-champion runs/rig1 --clean-challenger runs/rig2 \
    --pi-seconds 1.8 --selftest-log selftest.log --out ~/loop/challenge_rig2
```

(`--clean-*` need the two runs' `val_predictions.csv`, so this command usually runs on the laptop with the answers
copied over; `--pi-seconds` is the median from `pi_screen.py bench` ON the Pi.) Only graded gate-split prints count.

| Gate | Passes when |
|---|---|
| clean | on EyePACS validation the paired AUC difference's 95% range stays above -0.007 (not worse on normal photos) |
| gain | on the gate prints both could read, the paired AUC difference's 95% range is above 0 |
| safety | at most 5% of referable gate prints are told "clear" |
| fair gate | "retake" does not fall on referable prints more than with the champion |
| pi path | the challenger bundle's own check passed (`pi_bundle.py build`) |
| speed | at most 2 s per photo on the Pi |
| code | `selftest.py` passed |

A gate that was not checked is not passed. The verdict (`challenge.md`) is written once, and the same challenger is
never judged twice on the same ledger: a failed one is dropped, not tuned until it passes. If the champion is already
perfect on the gate prints, no challenger can show a gain there: the gate set has to be hard enough.

```bash
# an eligible challenger still needs a person: this only RECORDS the sign-off, it copies nothing
python rig/improve_loop.py promote --ledger ~/loop/ledger.csv --challenge ~/loop/challenge_rig2 --signed-by andrew
# then copy the bundle to the Pi yourself, run `pi_screen.py setup` for it, and KEEP the old bundle folder (rollback)
# the sealed prints: once per bundle, a report that decides nothing
python rig/improve_loop.py sealed --ledger ~/loop/ledger.csv --answers ~/results/sealed/answers.csv \
    --bundle ~/bundles/rig2 --out ~/loop/sealed_rig2
```

Status (2026-12-22): checked on made-up answers (`python rig/improve_loop.py check`) and in one dry-run cycle on
simulated rig frames in the cloud. No real print has gone through it, and no challenger has been trained yet.
