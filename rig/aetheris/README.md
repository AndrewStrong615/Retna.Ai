# Aetheris device UI

What the handheld's 2-inch screen shows, and what its two buttons do. Bench demo on prints in a model eye: not a
diagnosis. Wiring and Pi set-up: `rig/PI_SETUP.md` section 7.

![All screens](previews/contact_sheet.jpg)

![Aiming](previews/aim_sheet.jpg)

## The look (restyled 2026-12-08)

The first version looked like a concept render (neon cyan, glowing rings, spinning arcs, a spaced-out wordmark,
key-cap hints scattered over each screen). The restyle aims at a clinical instrument instead, and keeps every
screen's behaviour, the buttons and the CSV output as they were (`check` 39/39):

- Three fixed bands on every screen, as patient monitors have: a status bar (mark, AETHERIS, a DEMO tag; the print,
  times and the aiming light on the right), the content, and a soft-key bar that says what the two physical buttons do
  on THIS screen (FOCUS on the left, TRIGGER on the right, the main action filled).
- Neutral near-black greys, hairline dividers, no glows; colour only for meaning. Each answer has its own icon
  (check, !, ?, circular arrow) as well as its colour and word, so colour is never the only cue.
- The photo as a square tile (the processed photo is square, black outside the eye) instead of a disc in a glowing
  ring; the score on a segmented Clear | Unsure | Refer scale with the answer's segment filled and a pointer.
- Grouped list rows for the menu, big numbers under small spaced labels for the session summary, list-row meters on
  the aiming screen with a plain status dot.

References studied on Mobbin (real shipped apps): Apple Health's assessment results (segmented scale with the result
named on it), Noom and Cal AI (labelled range bars), WHOOP (tinted status chips, range bars per marker), Oura and
Garmin Connect (small capital labels over large numbers, flat dark panels, hairlines), Stoic and DICE settings (dark
grouped list rows), and the Qantas / Revolut (Onfido) / Grab card scanners (a single instruction, a quality warning
with an icon). The web results page (`src/screenings.html`) uses the same palette, mark and answer words.

## Try it

```
python rig/aetheris_ui.py demo                 # any computer: a window, made-up answers (Space, F, M, Q)
python rig/aetheris_ui.py render --out ui_previews [--gif]    # every screen as a PNG (+ an animated demo)
python rig/aetheris_ui.py check                # CPU checks, also in selftest.py
python rig/aetheris_ui.py demo --halo preview  # the lit ring drawn beside the screen
python rig/aetheris_ui.py halo --gif halo.gif --sheet halo.png   # the ring's patterns, no hardware

python rig/aetheris_ui.py bench                # how long each step of an aiming frame takes (run it on the Pi)
```

On the Pi with the LCD: add `--display lcd` (buttons on GPIO) or `--display lcd --buttons terminal`.
The real screener: `run --site <pi_screen.py setup folder> --settings rig_settings.json` (+ `--fake <frames>` with no
camera). The answers are `rig/pi_screen.py`'s own; the UI only shows them and writes the same answers.csv.

## The results page on a phone (`--web`)

Add `--web` to `demo` or `run` and open `http://<the Pi's address>:8080/` (e.g. `http://192.168.50.139:8080/`) on a
phone or laptop on the same Wi-Fi: Alejandro's page (`src/screenings.html`) shows each answer with its photo, and its
Ready screen picks the eye (left / right) that is saved with the next answer. Details: `rig/results_web.py`.

## The screens on an ESP32 (no Pi)

To show the device screens on the same 2-inch LCD driven by an ESP32 (a look-and-feel demo: pictures only, no
camera, no model, no buttons), `python rig/esp32_screens.py export` packs every screen above into
`rig/esp32/aetheris_screens/screens.h`; then upload `rig/esp32/aetheris_screens/aetheris_screens.ino` from Arduino IDE
(board, partition and wiring steps at the top of the .ino). It plays all 21 screens in a loop, 2.5 s each.

## Heat map: where the model looked

![Result screen with a heat map (cartoon retina, pretend map)](previews/result_heatmap.png)

With a bundle that has a heat-map file (`rig/pi_bundle.py heatmap`, see `rig/PI_SETUP.md` section 6), the result
screen shows the photo with heatmap.py's Grad-CAM map over it: dark purple to yellow = little to strong evidence for
referable DR in that patch. Each map uses its own peak but is never stretched past a floor measured on EyePACS
validation, so a CLEAR photo usually shows almost no colour. Never shown on RETAKE. Turn it off and on in the menu
(hold FOCUS, "Heat map: on/off"); `run --no-heatmap` skips the heat-map file. The answers are the same either way.
The demo draws a PRETEND map over its cartoon lesions. A heat map is a visual aid, not a lesion detector.

## The two buttons

| Screen | TRIGGER | FOCUS | FOCUS held 1 s |
|---|---|---|---|
| Aim (live preview) | take the photo now (auto-capture shoots by itself once lined up) | aiming light off / on | menu (has the session summary, Auto-capture on/off) |
| Ready (`--no-aim`) | take the photo | session summary | menu |
| Result | next print (RETAKE: shoot the same print again; with auto-capture: aim it again, it retakes by itself) | retake this print | menu (Heat map on/off) |
| Menu | choose | next item | close |

Print ids count up from `--first` (S001, S002, ...) or follow `--names`; a RETAKE keeps the id, and repeated shots
of one print are saved as S017_1, S017_2 as with `pi_screen.py live`.

## The halo (lit ring)

![Demo session with the halo](previews/halo_demo.gif)

| State | Ring |
|---|---|
| Starting | cyan, filling round |
| Ready | cyan, slow breathing (blue if the next shot is a retake) |
| Photo being taken | off (no stray light in the shot) |
| Analysing | cyan comet spinning |
| CLEAR | green: quick wipe round, then steady |
| REFER | red: quick wipe, then a slow double "heartbeat" |
| UNSURE | amber: quick wipe, then the two halves rocking |
| RETAKE | blue: three blinks, then dim breathing |
| Menu, summary | dim cyan |
| Warning / error | amber / red slow blink |

Answers calm down after 10 s and stay until the next TRIGGER. Wiring and the part: `rig/PI_SETUP.md` section 9.

## Aiming: the live preview

Between shots the screen is a viewfinder (`aim.py`): a zoomed square of the camera's picture around the calibrated
circle (rig/crop.py: where the crop will cut), with that circle drawn as a ring. Line the print up until the glow sits
in the ring; the ring turns green and the screen says READY. If the image is off, an arrow points from its centre to
the ring's centre. Beside it, four live measures (limits in `aim.AIM_LIMITS`, educated guesses until real rig frames
exist):

| Measure | What it is | READY when |
|---|---|---|
| CENTRE | distance of the image's centre from the ring's centre, in ring radii | <= 8% |
| SIZE | image radius / ring radius (the model eye's distance from the lens changes it) | 90-110% |
| FOCUS | sharpness (variance of the Laplacian, as `capture.py focus`) / the best seen on this print | (shown only) |
| GLARE | share of the ring that is nearly white (reflections the polarizer missed) | <= 0.5% |

Also required: 85% of the ring lit. FOCUS is relative because sharpness depends on the print itself (more vessels =
more detail); focus is locked, so the bar drops when the print moves away from the distance focus was set for.

Light and heat:
- While aiming the white LED is dimmed by PWM to 5% (`--aim-light`, 0..1; 25% until 2026-12-08). Full brightness only
  for the shot, with the locked settings, exactly as `capture.py shoot`. With the light-safety board (`run --aim-pin
  13`) aiming uses its own fixed, dim path instead.
- Light safety (`rig/light_safety.py`, PI_SETUP.md section 10): each print's aiming and flash light is counted against
  a per-eye budget and logged to `<session>/light_log.csv`; aiming is cut when its share is used (the preview goes dark),
  and a shot over the budget shows "Light limit reached" instead of taking the photo.
- The light switches itself off after 30 s without a button press (`--aim-timeout`); the screen says PAUSED and FOCUS
  turns it back on. It is also off on every other screen (analysing, answer, menu).
- MODEL EYE ONLY. A visible light shining steadily into a real eye is a different matter: that needs an infrared aiming
  light (invisible; the pupil stays open), a camera without an IR-cut filter (Camera Module 3 **NoIR**, not the standard
  module in the v1 parts) and a light-safety assessment (ISO 15004-2) before anyone's eye goes in front of it.
- Heat: the v1 LED takes ~9 mA (~45 mW with its resistor): nothing to worry about even at full. The Pi's CPU works
  harder while previewing; above 75 °C the preview slows to 5 frames/s and the status bar says so (the Pi 4 throttles
  itself at 80 °C).

How it keeps up on the Pi 4 (estimates from `bench` in the cloud, NOT yet measured on the Pi):
- The camera stays in the photo's own full-resolution mode and also hands out a small 640 x 360 stream (`lores`,
  YUV420) at ~14 frames/s, so the shot needs no camera restart. A second thread turns it into RGB, cuts the square
  and measures it.
- The text and bars on the right are redrawn at most 5 times a second (cached); each frame only the 184 x 184 camera
  square is drawn, and the LCD is sent only that window: 67.7 kB instead of 153.6 kB over SPI (~14 ms instead of
  ~31 ms of wire time at 40 MHz).
- Expected: the camera's ~14 frames/s is the limit, not the screen. The top bar shows the real rate while aiming.
  `bench` on the Pi gives the real numbers; `spidev.bufsiz=65536` in `/boot/firmware/cmdline.txt` lets spidev send a
  frame in one call (default: 4,096 bytes per call).

With `--fake <frames>` the pretend camera shows the next frame it will hand out, with a slow made-up hand tremor; in
`demo` a cartoon aerial image drifts into the ring over ~4 s (`previews/aim_sheet.jpg`, `render --gif` -> aim.gif).

## Point-and-shoot: auto-capture (`autocapture.py`, on by default)

The device lines the shot up with you and takes it itself, so nobody has to judge "now" with a shaking hand:

1. **Guide.** One cue at a time on the right, in the order to fix things: centre ("Move left / right / up / down",
   with the arrow on the picture), size ("Move closer / back", four chevrons on the ring), glare ("Tilt: glare"),
   focus ("Find focus": the picture must reach the sharpest seen on this print), steadiness ("Hold still").
   With `--beep buzzer|audio` ticks speed up as the image comes in (a parking sensor; `beeper.py`).
2. **Lock.** Everything right and the image still (centre and size moving < 4% of the ring over 0.4 s): a green arc
   fills the ring for 0.5 s. Any slip cancels it.
3. **Shoot.** The white LED goes to full, the locked camera settings are applied at the same moment, and once the
   camera reports them, a burst of 3 full-resolution frames is taken; the sharpest is kept (`capture.do_burst`,
   sharpness by Alejandro's `src/sharpness.cpp` when built, else numpy). `burst_log.csv` records it.
4. **Next print.** After an answer it will not shoot again until the old print is taken out (the picture goes dark),
   so a print is never photographed twice under two ids. A RETAKE answer sends you back to aim the same print.

TRIGGER always shoots by hand (the fallback); the menu turns auto-capture off (the cues stay). Someone lining up
counts as activity, so the aiming light does not time out under their hands. The limits are guesses until the real
camera is tried (`autocapture.LOCK`, `aim.AIM_LIMITS`). Model eye and prints only: a real eye would need an infrared
aiming light, a NoIR camera and a light-safety assessment before any automatic flash.

![Point-and-shoot](previews/auto_sheet.jpg)

## How it is built (to extend it)

| File | What it does | Change it to... |
|---|---|---|
| `theme.py` | colours, fonts, words on screen | restyle, rename, translate |
| `screens.py` | one `draw_<name>(c, data, t)` per screen, on a 320 x 240 Canvas | add or redesign a screen |
| `aim.py` | the live aiming preview: measures, the Viewfinder thread, the aim screen (drawn its own faster way) | change the READY limits, the look of the viewfinder |
| `autocapture.py` | point-and-shoot: one cue at a time, steadiness, the countdown, "fire", the print-swap rule | change when it shoots (`LOCK`) or the words |
| `beeper.py` | sound cues: buzzer (GPIO23), the Pi's audio, or a recording (demo video, checks) | change the tones or the rhythm |
| `app.py` | the state machine: which screen, what each button does; a worker thread for slow work | add a flow (e.g. a settings page) |
| `engines.py` | `DemoEngine` (made-up) and `RigEngine` (pi_screen.py + capture.py) | another source of answers |
| `displays.py` | desktop window (Tk), the ST7789 LCD (hand-written SPI driver, whole or part of the screen), PNG | another screen |
| `buttons.py` | GPIO buttons, terminal keys, scripted presses | another input |
| `halo.py` | the lit ring: one light pattern per state, the WS2812 strip on SPI1 (hand-written), previews | change a pattern or colour (`pattern()`) |

A new screen: write `draw_myscreen` in `screens.py`, add it to `SCREENS` and an example to `samples()`, run
`render` to see it, then switch to it from `app.py` with `self._set("myscreen", {...})`. Keep the slow work in the
worker thread (`self._work(...)`) so the screen keeps moving, and run `check` before pushing.

Fonts: Inter if installed (`sudo apt install fonts-inter` on the Pi, or put `Inter-*.otf` in `rig/aetheris/fonts/`),
else DejaVu Sans, Segoe UI or Arial. The retina pictures in demo mode and in the previews are drawn by code
(`engines.demo_photo`): cartoons, no dataset photos.
