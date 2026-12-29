# Hardware: handheld case

`handheld_case.py` is the case for a handheld version of the bench rig, written as code with
[build123d](https://github.com/gumyr/build123d) (a free Python CAD library). **Model eye only, not for imaging people.**

```
pip install build123d
python hardware/handheld_case.py          # writes hardware/out/ (about 7 minutes)
```

Version 2 is one sculpted body. A loft runs a smooth surface through a row of cross-sections (`BODY_SLICES`):
small circles at the eyecup, a swell around the lens, a slim waist, then rounded squares ("squircles") that grow
into the head. Edit a row and the whole body reshapes without a crease. On top of that:
- an angled back face (the "visor", tilted up towards your eye) covered by one sheet of smoked black acrylic: the
  screen shows through it, and when it is off the back is a single black glass face;
- a halo ring set into the barrel (translucent plastic), lit from below by a hidden LED strip;
- a thin metal-look accent ring where the eyecup meets the body;
- hexagon vents that fade from big to small on both sides of the head;
- a lens hatch held by 4 small magnets, so there are no screws on the outside of the lens area;
- every clamshell screw on the left side, each head covered by a flush plug, so no screw shows anywhere;
- a small designed groove along the seam where the halves meet;
- "AETHERIS" inlaid in black on the right side of the head, and "30 D" engraved on the lens hatch;
- a trigger panel set into the grip's front, following its curve, 3.5 mm proud; you press it in (see below).

It is hollowed out and cut down the middle into a left and a right half, like most plastic gadgets.
(Version 0, built from boxes, and version 1, a revolved barrel + rounded box, are in git history.)

Output (`hardware/out/`, not committed):
- `stl/<part>.stl`: each printed part already lying flat for the slicer
- `step/<part>.step`: the same parts as STEP (exact shapes, best for Onshape)
- `handheld_case_assembly.step`: everything in place, plus simple stand-ins for the bought parts, named `ref_...`
- `visor_glass_2mm.dxf`: the black glass back's outline (with the focus button's hole) for a laser cutter
- `summary.txt`: overall size and print size of each part

## Changing sizes with the case sizer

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
derived size (`derive()`), so the slot, camera wall, Pi position and grip pocket follow. Unknown or derived names are
refused. "Copy Python" gives the same sizes as lines to paste over the PARAMETERS section instead.

## Before printing: measure these

They are marked `MEASURE` in the script. Change the number and run it again.
1. `LENS_RING_DIA`, `LENS_RING_THICK`: the 30 D lens ring (most important).
2. `PB_L`, `PB_W`, `PB_T`: your power bank. The default is a slim 5,000 mAh "stick" (about 107 x 33 x 33 mm,
   Anker PowerCore 5000 size), which keeps the grip round and thin. A 10,000 mAh brick needs wider `GRIP_SLICES`.
3. `SCR_ACTIVE_DY`: whether the LCD's picture sits off-centre on its board.
4. `CAM_LENS_FROM_TOP`: Camera Module 3 lens centre below the board's top edge.
5. `SWITCH_X`, `SWITCH_Z`, `SWITCH_HOLES`: the trigger's microswitch (default: a KW11-size lever switch, about
   20 x 10 x 6.4 mm, two M2 holes 9.5 mm apart).

## Parts

| Part | Print | Notes |
|---|---|---|
| shell_left | cut face down, no supports outside | all screw heads sink into this half |
| shell_right | cut face down | screws bite into this half; outside stays clean |
| lens_hatch | arch standing on its flat face, black | held by 4 magnets (5 x 2 mm discs) |
| eyecup | rim down; black TPU 95A | pushes onto the nose; its rim sets the 45 mm eye distance |
| polarizer_ring | back face down, black | camera polarizer: 15 mm film disc glued in its front seat; turns +-25 degrees, clamped by one M2 x 4 screw |
| led_polarizer_cap | front face down, black | LED polarizer: 7 mm film disc glued in its front seat; pushes onto the LED, a pin keys it |
| visor | NOT printed: laser-cut from 2 mm smoked black acrylic (`visor_glass_2mm.dxf`) | glued into the recess on the angled back; a 1.2-2 mm black print is the stand-in until it is cut |
| halo | flat ring, translucent (natural/clear) PETG | trapped in its groove when the halves close; the LED strip shines through it |
| accent_ring | wide end down, silver or gunmetal "silk" PLA | 1.2 mm band behind the eyecup, trapped in its recess when the halves close |
| screw_plugs | caps down, stems up (8 small pieces in a row), white | one per screw head; the cap is the body's own surface, the stem rests on the screw head so it stops flush |
| trigger | on its flat side, black | tips on a 3 mm pin trapped between the halves |
| grip_pad_left, grip_pad_right | outside face up, black TPU (or PLA/PETG); light supports under the curved edges | 1.6 mm panels set flush into each side of the grip; two pegs locate them, a few drops of glue hold them |

Colours: white for the two halves (and the eyecup/halo as listed), black for the hatch, grip pads, trigger, visor
and both polarizer holders. Each colour is a separate part, so any single-colour printer does it with two spools.

Finish (Andrew's pick, 2026-12-07): the look of a Tesla charging connector handle, a white satin plastic with a soft
sheen, not gloss and not chalky matte. Tesla does not publish the resin; injection-moulded charge handles are
usually an engineering plastic such as PC/ABS, which a home printer cannot mould. To get close on a printer:
print the white parts in PETG or ASA (ASA takes sanding and sun best; PLA works for a first fit check) with 0.12-0.16 mm
layers on the curved outside, then sand 220 -> 400 -> 600 grit, one coat of filler primer, sand 600 again, and spray a
satin white (two light coats). The black parts look best left as printed in a matte black filament.

The halves are about 240 x 241 mm, so they need a ~256 mm bed (Bambu A1/P1/X1). The whole case is about
245 x 72 x 241 mm (was 253 x 78 x 243 before the 2026-12-07 slim-down). The head is now as small as the upright
Pi 4 allows (about 1 mm of air at the board's corners inside the 3 mm wall) and the barrel as small as the 30 D lens
slot and the hatch magnets allow; the grip is set by the power bank. A much smaller case needs a smaller computer:
a Pi Zero 2 W (65 x 30 mm) instead of the Pi 4 would let the head shrink by roughly a third. Clamshell screws: 8 x M3
(M3 x 12-20). Trigger pin: a 3 mm steel dowel (or rod) about 27 mm long. Magnets: 8 x 5 x 2 mm neodymium (4 in the hatch, 4 in the body; check they attract before the glue
sets). Camera: M2 x 5 self-tapping into its posts. Pi 4: M2.5 x 6 into the standoffs.

## Premium details

- **Hidden screws.** Every screw head sits deep in its counterbore under a white plug whose outside face is the body's
  own surface, so only a hairline circle shows (paint it with the halves and it almost disappears). The plug's stem
  rests on the screw head, so it always stops flush. A snug push fit holds it; add a dot of removable glue (glue
  dots, UHU Tac) if one is loose. To open the case, lever the plug out with a pin at its edge.
- **Seam groove.** Each half's outside edge along the cut has a 0.5 mm 45-degree chamfer, so the halves meet in a
  1 mm V-groove all round. A plain cut always shows a slightly uneven crack; a deliberate groove looks designed and
  hides small mismatches. Sand and paint up to it, not into it.
- **Black glass back.** The visor is one piece of 2 mm smoked black acrylic (often sold as "grey/black transparent",
  ~10-20% light transmission). Send `visor_glass_2mm.dxf` to a laser cutting service (Ponoko, SendCutSend) or a
  school laser cutter. The LCD sits right behind it with no window frame: lit pixels show through, the rest stays
  black. For the cleanest look, mask the screen window on the BACK of the acrylic with tape and spray the rest of
  the back matte black, so the screen board's edges never show. Glue it in with a few dots of clear silicone or
  double-sided acrylic tape, not superglue (fumes fog acrylic).
- **Lit halo.** A 5 mm wide addressable LED strip (WS2812B-2020 or SK6812-mini, 144-160 LEDs/m, about 25 LEDs,
  ~165 mm) lies in a channel under the halo's groove, LEDs facing out. Three thin wires (5 V, ground, data; 28-30
  AWG) run back to the head in a 3 mm channel on the seam under the light tube. Wiring and software:
  `rig/PI_SETUP.md` section 9. Data goes from GPIO20 (physical pin 38, SPI1's data pin) through a 74AHCT125 level
  shifter and a 330 ohm resistor; NOT GPIO12, which is the white LED's pin (section 1), and not GPIO13, the
  light-safety board's aiming pin (section 10). The light patterns are written (`rig/aetheris/halo.py`); the software
  keeps the strip at 30% brightness and under 400 mA (25 LEDs at full white draw about 1 A, more than the Pi's 5 V pin
  should give). A strip of white paper behind the halo, or sanding the halo's inside, spreads the dots into an even
  glow. (The old GPIO27 clash is gone: the white LED moved to GPIO12 on 2026-12-07, so GPIO27 is the LCD's reset.)
- **Accent ring.** A 4 mm band where the black eyecup meets the white body, like the chrome ring on a camera lens.
  Print it in silver or gunmetal "silk" PLA, or paint it with a metallic spray, or wrap a printed ring in aluminium
  tape. It is trapped in its recess when the halves close (no glue).
- **Logo and markings.** "AETHERIS" (bold, ~47 mm long, 1 mm deep) on the right side of the head, above the vents,
  filled by the black `logo_inlay` letters (print them face down in black, press each into its slot with a dot of
  glue; sand flush if one stands proud), and "30 D" (0.5 mm) on the
  lens hatch, reading the right way for the person holding it. No inlay printed? Rub black paint into the logo instead; on the
  black hatch, rub white or silver paint into the letters and wipe the top clean. Change
  `LOGO_TEXT`, `FONT` (any installed font, bold) and `LOGO_AT` in the script.
- **Soft touch.** Print the eyecup and both grip pads in black TPU (95A; slow, ~20-30 mm/s, direct-drive extruder
  best). The eyecup then feels like a real camera's rubber eyecup, and the grip pads like a power tool's rubber
  grip. Matte black PLA or PETG works if TPU will not print; the shape is the same.

Assembly order: camera + LED on the camera wall, Pi 4 on its standoffs, screen into the back pocket (a dab of hot
glue), focus button, microswitch onto its pad in the right half (2 x M2), trigger with its pin into the right half's pin hole, power bank into
the grip, LED strip into its channel (wires along the seam channel to the Pi), halo ring into its groove, accent ring
into its recess, close the left half and screw it shut. Then the screw plugs, the grip pads (pegs into their holes, a
few drops of glue), the black glass back, felt into the lens slot, lens in, hatch on, eyecup on.

## The polarizers (set once, inside)

There is no filter card any more: both polarizers live on the front of the camera wall, like the fixed optics of a
real retinal camera. Before cutting the film, draw a line on the sheet along its polarizing direction (look at a
phone screen through it and turn it: the screen goes dark when the line is across the screen's own direction).
Cut a 7 mm disc for the LED cap and a 15 mm disc for the camera ring. Glue the 7 mm disc into the cap with its line
on the notch, push the cap onto the LED (pin into its hole). Glue the 15 mm disc into the ring, set the ring on the
wall and put the M2 x 4 screw through its slot, loosely. With the right half open and the camera showing a live
picture of the model eye, turn the ring until the bright glare spots are darkest, then tighten the screw. The ticks
on the ear are 5 degrees apart: note the one at the screw, so the setting can be found again.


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

The borrowed 30 D lens is never glued or taped: the felt goes on the plastic, and the hatch only presses on the ring.
Print the outside white if you like, but paint the inside of the light tube matte black (or line it with black
flocking paper), so stray light does not bounce around.

## Lens slider for the bench rig (v1)

`python hardware/lens_slider.py --beam-width 38 --center-height 59.25` (mm) makes `out/lens_slider.stl`: a holder that keeps the round
20 D lens upright and slides along the wooden beam while you focus. Measure first: the beam's width, and the height from the top of the
beam to the middle of the print and the camera. Print it as it lies in the file, without supports, in matte black. The lens drops in from the top;
a rubber band over the ring's rim (never the glass) keeps it there. Model eye / prints only.
