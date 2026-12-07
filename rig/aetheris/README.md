# Aetheris device UI

What the handheld's 2-inch screen shows, and what its two buttons do. Bench demo on prints in a model eye: not a
diagnosis. Wiring and Pi set-up: `rig/PI_SETUP.md` section 7.

![All screens](previews/contact_sheet.jpg)

## Try it

```
python rig/aetheris_ui.py demo                 # any computer: a window, made-up answers (Space, F, M, Q)
python rig/aetheris_ui.py render --out ui_previews [--gif]    # every screen as a PNG (+ an animated demo)
python rig/aetheris_ui.py check                # CPU checks, also in selftest.py
```

On the Pi with the LCD: add `--display lcd` (buttons on GPIO) or `--display lcd --buttons terminal`.
The real screener: `run --site <pi_screen.py setup folder> --settings rig_settings.json` (+ `--fake <frames>` with no
camera). The answers are `rig/pi_screen.py`'s own; the UI only shows them and writes the same answers.csv.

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
| Ready | take the photo | session summary | menu |
| Result | next print (RETAKE: shoot the same print again) | retake this print | menu (Heat map on/off) |
| Menu | choose | next item | close |

Print ids count up from `--first` (S001, S002, ...) or follow `--names`; a RETAKE keeps the id, and repeated shots
of one print are saved as S017_1, S017_2 as with `pi_screen.py live`.

## How it is built (to extend it)

| File | What it does | Change it to... |
|---|---|---|
| `theme.py` | colours, fonts, words on screen | restyle, rename, translate |
| `screens.py` | one `draw_<name>(c, data, t)` per screen, on a 320 x 240 Canvas | add or redesign a screen |
| `app.py` | the state machine: which screen, what each button does; a worker thread for slow work | add a flow (e.g. a settings page) |
| `engines.py` | `DemoEngine` (made-up) and `RigEngine` (pi_screen.py + capture.py) | another source of answers |
| `displays.py` | desktop window (Tk), the ST7789 LCD (hand-written SPI driver), PNG | another screen |
| `buttons.py` | GPIO buttons, terminal keys, scripted presses | another input |

A new screen: write `draw_myscreen` in `screens.py`, add it to `SCREENS` and an example to `samples()`, run
`render` to see it, then switch to it from `app.py` with `self._set("myscreen", {...})`. Keep the slow work in the
worker thread (`self._work(...)`) so the screen keeps moving, and run `check` before pushing.

Fonts: Inter if installed (`sudo apt install fonts-inter` on the Pi, or put `Inter-*.otf` in `rig/aetheris/fonts/`),
else DejaVu Sans, Segoe UI or Arial. The retina pictures in demo mode and in the previews are drawn by code
(`engines.demo_photo`): cartoons, no dataset photos.
