# Aetheris device UI

What the handheld's 2-inch screen shows, and what its two buttons do. Bench demo on prints in a model eye: not a
diagnosis. Wiring and Pi set-up: `rig/PI_SETUP.md` section 7.

![All screens](previews/contact_sheet.jpg)

## Try it

```
python rig/aetheris_ui.py demo                 # any computer: a window, made-up answers (Space, F, M, Q)
python rig/aetheris_ui.py render --out ui_previews [--gif]    # every screen as a PNG (+ an animated demo)
python rig/aetheris_ui.py check                # CPU checks, also in selftest.py
python rig/aetheris_ui.py demo --halo preview  # the lit ring drawn beside the screen
python rig/aetheris_ui.py halo --gif halo.gif --sheet halo.png   # the ring's patterns, no hardware
```

On the Pi with the LCD: add `--display lcd` (buttons on GPIO) or `--display lcd --buttons terminal`.
The real screener: `run --site <pi_screen.py setup folder> --settings rig_settings.json` (+ `--fake <frames>` with no
camera). The answers are `rig/pi_screen.py`'s own; the UI only shows them and writes the same answers.csv.

## The results page on a phone (`--web`)

Add `--web` to `demo` or `run` and open `http://<the Pi's address>:8080/` (e.g. `http://192.168.50.139:8080/`) on a
phone or laptop on the same Wi-Fi: Alejandro's page (`src/screenings.html`) shows each answer with its photo, and its
Ready screen picks the eye (left / right) that is saved with the next answer. Details: `rig/results_web.py`.

## The two buttons

| Screen | TRIGGER | FOCUS | FOCUS held 1 s |
|---|---|---|---|
| Ready | take the photo | session summary | menu |
| Result | next print (RETAKE: shoot the same print again) | retake this print | menu |
| Menu | choose | next item | close |

Print ids count up from `--first` (S001, S002, ...) or follow `--names`; a RETAKE keeps the id, and repeated shots
of one print are saved as S017_1, S017_2 as with `pi_screen.py live`.

## The halo (lit ring)

![Halo patterns](previews/halo_patterns.jpg)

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

## How it is built (to extend it)

| File | What it does | Change it to... |
|---|---|---|
| `theme.py` | colours, fonts, words on screen | restyle, rename, translate |
| `screens.py` | one `draw_<name>(c, data, t)` per screen, on a 320 x 240 Canvas | add or redesign a screen |
| `app.py` | the state machine: which screen, what each button does; a worker thread for slow work | add a flow (e.g. a settings page) |
| `engines.py` | `DemoEngine` (made-up) and `RigEngine` (pi_screen.py + capture.py) | another source of answers |
| `displays.py` | desktop window (Tk), the ST7789 LCD (hand-written SPI driver), PNG | another screen |
| `buttons.py` | GPIO buttons, terminal keys, scripted presses | another input |
| `halo.py` | the lit ring: one light pattern per state, the WS2812 strip on SPI1 (hand-written), previews | change a pattern or colour (`pattern()`) |

A new screen: write `draw_myscreen` in `screens.py`, add it to `SCREENS` and an example to `samples()`, run
`render` to see it, then switch to it from `app.py` with `self._set("myscreen", {...})`. Keep the slow work in the
worker thread (`self._work(...)`) so the screen keeps moving, and run `check` before pushing.

Fonts: Inter if installed (`sudo apt install fonts-inter` on the Pi, or put `Inter-*.otf` in `rig/aetheris/fonts/`),
else DejaVu Sans, Segoe UI or Arial. The retina pictures in demo mode and in the previews are drawn by code
(`engines.demo_photo`): cartoons, no dataset photos.
