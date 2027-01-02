# Hardware: handheld case

`handheld_case.py` is the case for a handheld version of the bench rig, written as code with
[build123d](https://github.com/gumyr/build123d) (a free Python CAD library). **Model eye only, not for imaging people.**

```
pip install build123d
python hardware/handheld_case.py          # writes hardware/out/ (about 15 minutes)
```

## The optics first (2026-12-29)

`python hardware/optics.py` traces light rays from the camera and the LED through the hand lens and the model eye's pupil
to the print. `handheld_case.py` takes its distances from it. Calculated, with assumed lens shapes; no real photo has confirmed them.

| Lens | Eye to lens | Lens to camera | Print seen | Picture across | Eye may be off by |
|---|---|---|---|---|---|
| 20 D, 38 mm ring, if f = 50 mm | 73 mm | 160 mm | 9 mm (26 deg) | ~710 px | 0.8 mm |
| the same lens, if f = 25 mm | 31 mm | 135 mm | 22 mm (58 deg) | ~850 px | 1.8 mm |
| 20 D, full size (48 mm glass) | 73 mm | 160 mm | 13 mm (37 deg) | ~1020 px | 0.8 mm |
| 28 D (39 mm glass) | 48 mm | 142 mm | 17 mm (45 deg) | ~930 px | 1.2 mm |
| **30 D (41 mm clear), V2's lens** | 44 mm | 135 mm | 19 mm (52 deg) | ~1050 px | 1.2 mm |

What it changed:
- **The LED moved from 14 mm to 9.2 mm from the camera** (centre to centre), and the optical axis now runs between the two.
  It was 8 mm until 2027-01-02: the real camera's housing is 10.8 mm wide, and 9.2 mm is as close as the LED then gets. Traced with
  the 30 D: still all of the camera's light and 99% of the LED's through the pupil. The LED now sits below the camera.
  The old spot sent none of the LED's light through a 5.5 mm pupil.
- **Swappable lens fronts.** The view depends mostly on the lens, and V2 uses a 30 D that still has to be bought (2026-12-30). The two body
  halves are the same for every lens; only the small snout changes. `FRONTS` in the script holds one row per lens.
- **The eyecup slides** (+-6 mm on the 20 D front) and locks with one M3 screw, because a lens is rarely exactly its label.
- **Crossed polarizers stay.** One lens reflection of the LED is ~30-50 times as bright as the print; with them, less than 1 time.
- The snout and everything around the light are black, and the tube has shallow light-trap grooves.

Version 2 is one sculpted body. A loft runs a smooth surface through a row of cross-sections (`BODY_SLICES`):
small circles at the eyecup, a swell around the lens, a slim waist, then rounded squares ("squircles") that grow
into the head. Edit a row and the whole body reshapes without a crease. On top of that:
- an angled back face (the "visor", tilted up towards your eye) covered by one 2 mm black panel: printed with an opening
  for the screen, or laser-cut from smoked acrylic, which the screen shows through;
- a halo ring around the barrel (translucent plastic), lit from below by a hidden LED strip;
- a thin metal-look accent ring where the eyecup meets the body;
- hexagon vents that fade from big to small on both sides of the head;
- a lens hatch held by 4 small magnets, so there are no screws on the outside of the lens area;
- every clamshell screw on the left side, each head covered by a flush plug, so no screw shows anywhere;
- a small designed groove along the seam where the halves meet;
- "AETHERIS" inlaid in black on the right side of the head, and the lens's name engraved on its hatch;
- a trigger panel set into the grip's front, following its curve, 3.5 mm proud; you press it in (see below).

It is hollowed out and cut down the middle into a left and a right half, like most plastic gadgets.
(Version 0, built from boxes, and version 1, a revolved barrel + rounded box, are in git history.)

Output (`hardware/out/`, not committed):
- `stl/<part>.stl`: each printed part already lying flat for the slicer
- `step/<part>.step`: the same parts as STEP (exact shapes, best for Onshape)
- `handheld_case_assembly.step`: everything in place, plus simple stand-ins for the bought parts, named `ref_...`
- `visor_glass_2mm.dxf`: the smoked-acrylic version of the back panel (only the 16 mm button hole, no screen opening) for a laser cutter
- `summary.txt`: overall size, print size of each part, and the fit check (does any bought part, any printed part or the
  light itself run into anything?)

## V2 as decided on 2026-12-30: a 30 D lens and a wall cord

- **Back panel:** 16 mm hole for the focus button and an opening for the screen. The button itself has a 12 mm thread (PBS-33B
  type), so the shell keeps a 12.3 mm hole in a raised ring that fills the panel's 16 mm hole. The button clamps 3 mm of solid
  shell and never squeezes the panel. MEASURE the real button (one shop says it takes at most 3 mm) and where the picture
  sits on the real screen board (`SCR_ACTIVE_DY`; the maker's drawing was not available), then print the panel.
- **Screen opening:** 45.5 x 33 mm (`SCR_OPEN`), for a screen measured as 1.75 x 1.25 in with a ruler. It leaves 6 mm of panel over the
  board at each side and 1 mm above and below.
- **Which lens (picked 2026-12-31):** a low-cost 30 D double aspheric. Buy it first, measure its ring, then print the front.
- **Lens:** the `30d` front is built for a ring 48.3 mm across with 43 mm glass, the published sizes of the Volk 30D Large. Low-cost
  30 D lenses (~$50-60) do not publish theirs, so ask the seller for the ring's diameter AND thickness (16 mm is a guess),
  change `FRONTS["30d"]` and print only the front again.
- **Power:** a 5 V, 3 A USB-C wall supply plugs straight into the Pi through an opening in the left side (`POWER = "cord"`). The
  opening takes a plug body up to 14.5 x 9.5 mm (the USB standard allows 12.35 x 6.5). The grip is empty. `POWER = "bank"` brings the
  power bank back for later, but its plug does not fit under the trigger switch yet.
- **Light ring:** optional. Without the LED strip the halo is just a coloured ring; print it anyway, it fills the joint.
- **Mount plate:** camera, optics holder and Pi are screwed to one loose plate on the desk, where every screw can be reached; the
  plate drops into a groove in the right half and is trapped when the left half closes.

## Small printer: the body in four pieces (`--split`, 2027-01-02)

```
python hardware/handheld_case.py --split
```

Each body half is cut once, along the same line on both sides, so the biggest piece is ~166 x 166 x 36 mm: it fits a 180 x 180 mm
plate (Bambu A1 mini). The files are already turned on the plate. Everything else is the same, `mount_plate` and `optics_holder` included.
- The cut runs from under the head, in front of the trigger, to the back face between the screen and the button (`SPLIT_FROM`, `SPLIT_TO`).
  It misses every screw post and opening; the 24 of 76 vent holes next to it are left out.
- Two dovetail keys per side hold the pieces together lengthwise. A 2 mm ledge inside the lower piece gives the glue a wide face, and
  the glued-on back panel bridges the joint at the back. 0.05 mm is left on each side of the cut (the best of three printed tests), 0.35 mm at the ledge.
- Gluing (superglue gel works on PLA), before any electronics go in: lay the lower piece on baking paper with its open side down, put
  glue on the ledge and the cut edges, then lower the upper piece STRAIGHT DOWN onto it. It cannot go together the other way round.
- The pieces print open side down and need supports inside. Print one side's two pieces first and try the joint dry.
- PLA is fine for this first case, but it softens at about 55-60 C: keep it out of a hot car, and leave the vents free.
Calculated only: the joint has not been printed or loaded yet.

## Changing sizes with the case sizer

**Older than the 2026-12-29 redesign:** the page still draws the one-piece 30 D case, with the LED 14 mm away and no lens fronts.
Use it for the head, grip and power bank; its lens sizes only reach the `30d` front, and leave the camera distance alone.

`case_sizer.html` (open it in a browser; it loads three.js from a CDN) is a live 3D model of this case built from
the same numbers: sliders for the head (width, height, squareness, length, glass tilt), barrel, camera distance,
lens ring, grip (length, thickness, lean, position), wall thickness, power bank and computer board (Pi 4 or a
Pi Zero 2 W what-if). It shows the bought parts inside (X-ray and cut-in-half views) and runs 17 fit checks
(Pi, camera, screen, glass, focus button, screw posts, lens slot and magnets, light tube, halo strip, power bank,
grip floor, trigger switch, grip joint, camera focus distance, wall, print bed). The checks are measured on the
page's own drawing of the loft, so trust them to about 1 mm; the CAD run is the final word.

Its "Copy JSON" gives a file for this script:

```
python hardware/handheld_case.py --params my_case.json
```

`--params` replaces only the sizes named in the file (keys starting with `_` are notes), then recomputes every
derived size (`derive()`), so the slot, mount plate, Pi position and grip pocket follow. Unknown or derived names are
refused. "Copy Python" gives the same sizes as lines to paste over the PARAMETERS section instead.

## Before printing: measure these

They are marked `MEASURE` in the script. Change the number and run it again.
1. `FRONTS`: each lens's focal length, clear glass width, ring diameter and thickness (most important: they set every distance).
   Also the model eye's hole (`EYE_PUPIL` in `optics.py`, assumed 5.5 mm).
2. `BOARD_PLUGS`: how tall our circuit board's plugs are with their wires. `CAM_BODY`: the camera's square lens housing.
3. `USB_OPENING`: your wall supply's plug body. (`PB_L`, `PB_W`, `PB_T`: only for a power bank. The default is a slim 5,000 mAh "stick" (about 107 x 33 x 33 mm,
   Anker PowerCore 5000 size), which keeps the grip round and thin. A 10,000 mAh brick needs wider `GRIP_SLICES`.)
4. `SCR_ACTIVE_DY`: whether the LCD's picture sits off-centre on its board.
5. The camera (`CAM_...`): the first printed mount plate did not fit, because the lens was drawn 9.46 mm below the board's top edge.
   That is its distance from the ribbon edge; it is 14.4 mm below the top edge. Corrected 2027-01-02 from the numbers of Raspberry
   Pi's drawing RP-008153 (quoted by two other projects) and a photo of the real camera. Not test printed again yet.
6. `SWITCH_X`, `SWITCH_Z`, `SWITCH_HOLES`: the trigger's microswitch (default: a KW11-size lever switch, about
   20 x 10 x 6.4 mm, two M2 holes 9.5 mm apart).

## Parts

| Part | Print | Notes |
|---|---|---|
| shell_left | cut face down, no supports outside | all screw heads sink into this half |
| shell_right | cut face down | screws bite into this half; outside stays clean |
| front_*_snout | standing on its back face, nose up, black | holds the lens; slides 10.5 mm over the body's nose, two M3 x 6 screws from below |
| front_*_hatch | arch standing on its flat face, black | held by 4 magnets (5 x 2 mm discs) |
| front_*_eyecup | rim down; black PETG (its lock screw needs a firm plastic) | slides on the snout; its rim sets the eye distance; one M3 x 8 screw locks it |
| front_*_accent_ring | wide end down, silver or gunmetal "silk" PLA | slides over the snout's nose against the shoulder, a dot of glue |
| mount_plate | front face down, posts up, black | carries the camera, the optics holder and the Pi; drops into a groove in the right half |
| optics_holder | back face down, black | camera pocket, LED bore and the camera's polarizing film; two M2 x 6 screws |
| polarizer_dial | film side up, black | the LED's film, 7 mm disc; turns in the holder |
| visor | outside face down, black | the back panel, glued into the recess on the angled back; screen opening 42.8 x 32.6 mm, button hole 16 mm. Or laser-cut from 2 mm smoked acrylic (`visor_glass_2mm.dxf`, no screen opening) |
| halo | flat ring, translucent (natural/clear) PETG | slides over the body's nose, held by the lens front; the LED strip shines through it |
| screw_plugs | standing on their stems, caps up (8 small pieces in a row), white; a brim helps | one per screw head; the cap is the body's own surface, the stem rests on the screw head so it stops flush |
| trigger | on its flat side, black | tips on a 3 mm pin trapped between the halves |
| grip_pad_left, grip_pad_right | outside face down, pegs up, black TPU (or PLA/PETG); light supports under the curved edges | 1.6 mm panels set flush into each side of the grip; two pegs locate them, a few drops of glue hold them |

Colours: white for the two halves and the screw plugs, black for everything near the light, the grip pads, the trigger and the visor.
Each colour is a separate part, so any single-colour printer does it with two spools.

Finish (Andrew's pick, 2026-12-07): the look of a Tesla charging connector handle, a white satin plastic with a soft
sheen, not gloss and not chalky matte. Tesla does not publish the resin; injection-moulded charge handles are
usually an engineering plastic such as PC/ABS, which a home printer cannot mould. To get close on a printer:
print the white parts in PETG or ASA (ASA takes sanding and sun best; PLA works for a first fit check) with 0.12-0.16 mm
layers on the curved outside, then sand 220 -> 400 -> 600 grit, one coat of filler primer, sand 600 again, and spray a
satin white (two light coats). The black parts look best left as printed in a matte black filament.

Size: with the 30 D front the whole device is about 249 long x 72 wide x 241 mm tall (303 long with the 20 D front). Each body half needs about 196 x 241 mm
of print bed (a 256 mm printer; a 220 mm bed is too small; `--split` makes them fit 180 mm), the other parts fit on any printer. The script prints every
size and writes them to `summary.txt`, with the fit check: do any parts, bought parts or light beams run into each other?

Clamshell screws: 8 x M3 (M3 x 12-20). Lens front: 2 x M3 x 6. Eyecup: 1 x M3 x 8. Trigger pin: a 3 mm steel dowel (or rod)
about 27 mm long. Magnets: 4 in each hatch and 4 in its snout, 5 x 2 mm neodymium (check they attract before the glue sets).
Optics holder: 2 x M2 x 6. Camera: M2 x 5 self-tapping into its posts. Pi 4: M2.5 x 6 into the standoffs.

## Premium details

- **Hidden screws.** Every screw head sits deep in its counterbore under a white plug whose outside face is the body's
  own surface, so only a hairline circle shows (paint it with the halves and it almost disappears). The plug's stem
  rests on the screw head, so it always stops flush. A snug push fit holds it; add a dot of removable glue (glue
  dots, UHU Tac) if one is loose. To open the case, lever the plug out with a pin at its edge.
- **Seam groove.** Each half's outside edge along the cut has a 0.5 mm 45-degree chamfer, so the halves meet in a
  1 mm V-groove all round. A plain cut always shows a slightly uneven crack; a deliberate groove looks designed and
  hides small mismatches. Sand and paint up to it, not into it.
- **Black glass back (optional).** Instead of the printed panel: one piece of 2 mm smoked black acrylic (often sold as "grey/black transparent",
  ~10-20% light transmission). Send `visor_glass_2mm.dxf` to a laser cutting service (Ponoko, SendCutSend) or a
  school laser cutter. The LCD sits right behind it with no window frame: lit pixels show through, the rest stays
  black. For the cleanest look, mask the screen window on the BACK of the acrylic with tape and spray the rest of
  the back matte black, so the screen board's edges never show. Glue it in with a few dots of clear silicone or
  double-sided acrylic tape, not superglue (fumes fog acrylic).
- **Lit halo.** A 5 mm wide addressable LED strip (WS2812B-2020 or SK6812-mini, 144-160 LEDs/m, about 25 LEDs,
  ~165 mm) is wrapped round the body's nose under the halo, LEDs facing out. Three thin wires (5 V, ground, data; 28-30
  AWG) run back to the head in a 3 mm channel on the seam under the light tube. Wiring and software:
  `rig/PI_SETUP.md` section 9. Data goes from GPIO20 (physical pin 38, SPI1's data pin) through a 74AHCT125 level
  shifter and a 330 ohm resistor; NOT GPIO12, which is the white LED's pin (section 1), and not GPIO13, the
  light-safety board's aiming pin (section 10). The light patterns are written (`rig/aetheris/halo.py`); the software
  keeps the strip at 30% brightness and under 400 mA (25 LEDs at full white draw about 1 A, more than the Pi's 5 V pin
  should give). A strip of white paper behind the halo, or sanding the halo's inside, spreads the dots into an even
  glow. (The old GPIO27 clash is gone: the white LED moved to GPIO12 on 2026-12-07, so GPIO27 is the LCD's reset.)
- **Accent ring.** A 4 mm band where the black eyecup meets the white body, like the chrome ring on a camera lens.
  Print it in silver or gunmetal "silk" PLA, or paint it with a metallic spray, or wrap a printed ring in aluminium
  tape. It slides on from the front, before the eyecup.
- **Logo and markings.** "AETHERIS" (bold, ~47 mm long, 1 mm deep) on the right side of the head, above the vents,
  filled by the black `logo_inlay` letters (print them flat in black, press each into its slot with a dot of
  glue; sand flush if one stands proud), and the lens's name (0.5 mm) on the
  lens hatch, reading the right way for the person holding it. No inlay printed? Rub black paint into the logo instead; on the
  black hatch, rub white or silver paint into the letters and wipe the top clean. Change
  `LOGO_TEXT`, `FONT` (any installed font, bold) and `LOGO_AT` in the script.
- **Soft touch.** Print both grip pads in black TPU (95A; slow, ~20-30 mm/s, direct-drive extruder
  best). The grip pads then feel like a power tool's rubber
  grip. Matte black PLA or PETG works if TPU will not print; the shape is the same.

Assembly order: LED into the optics holder (file its flange flat on the camera's side if it touches), film into the holder,
dial in, holder onto the front of the mount plate; camera on the back of the plate, Pi 4 on its posts, circuit board on the Pi. Drop
the loaded plate into its groove in the right half. Then the screen into the back pocket (a dab of hot glue), focus button (screw its nut on first until 3 mm is left under the head, then drop the button into its half hole), microswitch onto its pad in the right half (2 x M2), trigger with
its pin into the right half's pin hole, LED strip (optional) round the nose (wires along the seam channel to the
Pi). Set the polarizers, close the left half and screw it shut. Slide the halo ring onto the nose, then the lens front, two
screws from below. Then the screw plugs, the grip pads (pegs into their holes, a few drops of glue), the black glass back, felt
into the lens slot, lens in, hatch on, accent ring and eyecup on.

## The polarizers (set once)

Before cutting the film, draw a line on the sheet along its polarizing direction (look at a phone screen through it and turn it:
the screen goes dark when the line is across the screen's own direction). Glue an 8 mm wide piece over the camera's hole in the
optics holder and a 7 mm disc into the dial. With the camera showing a live picture of the model eye, turn the dial with tweezers
in its two notches until the bright glare spots are darkest, then fix it with a dot of glue. With the lens front off you can
reach the dial through the open front of the body, so this can be redone without opening the case.

## The trigger

The trigger is a real, sculpted trigger (20 mm wide, 35 mm tall, black) set into the front of the grip just under the
head, with a thin 0.5 mm gap all round. Seen from the side it is shaped like a pistol trigger: a shallow curved finger
rest at the top, 4 mm out of the grip, with three fine grip grooves across it, sweeping forward into a 13.5 mm lip at
the bottom that your finger rests against (`TRIGGER_PROFILE`; changed 2026-12-08 from a panel 3.5 mm proud, which read as
a button). Across, its face is flat, like a trigger blade. You press it in with the index finger.
It tips on a 3 mm pin near its lower end, so the top (under your index finger) moves in most. The pin sits in blind
holes in the walls beside the panel and is trapped when the halves close, so there is no hole on the outside. A tab
on the panel's back pushes the lever of a small microswitch, which clicks after about 1 mm of tab travel (about 1.5 mm
at the top of the panel) and tells the Pi to shoot. The switch's lever spring pushes the panel back out, and a ledge
above the tab holds it at rest. The switch body is the stop at about 8 degrees (about 4 mm at the top). Wire the
switch's common and normally-open pins to a GPIO pin and ground.
Checked in the script's geometry (not yet printed): at rest nothing overlaps; pressed from 0 to 10 degrees the trigger
never touches the shell (rechecked for the sculpted shape 2026-12-08) or the power bank; it reaches the switch lever at about 3 degrees. If yours clicks too early or
too late, move `SWITCH_X` or `TRIGGER_TAB`.

The loop handle of the first v2 is gone (it is in git history). Without it the camera probably no longer stands up by
itself on its foot; lay it on its side.

A borrowed lens is never glued or taped: the felt goes on the plastic, and the hatch only presses on the ring.
The body halves are white, so paint the inside of the light tube matte black (or line it with black flocking paper):
stray light bouncing off white plastic washes the picture out.
