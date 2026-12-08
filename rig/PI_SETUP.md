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
Pi pin 32 (GPIO12) ── 1 kΩ ── PN2222 base
Pi pin 14 (GND) ── PN2222 emitter
```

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
   `python rig/capture.py check` (no camera needed; every line should say PASS).

Light test: `python -c "from gpiozero import LED; import time; l = LED(12); l.on(); time.sleep(2); l.off()"`.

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
(`rig/crop.py calibrate`), under the white LED dimmed to 25% (`--aim-light`): move the print / model eye until the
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


## 10. Point-and-shoot: auto-capture, the burst and the beeper (`rig/aetheris/autocapture.py`)

On by default (`--auto on`): on the aim screen the device says the one thing to fix ("Move left", "Move closer",
"Tilt: glare", "Find focus", "Hold still"), and once the aerial image is centred, the right size, glare-free, at its
sharpest and still for ~0.5 s, it takes the photo itself: white LED full, a burst of 3 full-resolution frames
(`--burst`), the sharpest kept. TRIGGER still shoots by hand at any time. After an answer it waits until the old print
is taken out (the picture goes dark for ~0.4 s) before it will shoot the next one. Menu: "Auto-capture: on/off".
`<session>/frames/burst_log.csv` lists every burst: auto or manual, each frame's sharpness, which was kept, and the
time from the lock to the first frame. Model eye and prints only.

Faster sharpness for the burst (Alejandro's `src/sharpness.cpp`), once per Pi; without it numpy is used (same number):

```bash
cd ~/Retna.Ai && g++ -O2 -shared -fPIC -o src/libsharpness.so src/sharpness.cpp   # or: python rig/fast_sharpness.py build
python rig/fast_sharpness.py check
```

Beeps (optional, `--beep buzzer`): ticks that speed up as the image comes in, quick ticks during the countdown, a
rising chirp when it shoots. Part: a **passive** piezo buzzer (~$1; an active one ignores the tone and only buzzes).

```
Pi pin 33 (GPIO13) ── 100 Ω ── buzzer + ;  buzzer − ── Pi pin 34 (GND)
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
6. Light: the aiming LED stays at 25% while aiming and goes off after 30 s without a press.
7. Build `src/libsharpness.so` on the Pi (`fast_sharpness.py check` must pass) and, if fitted, try the buzzer.
