# Hardware: handheld case

`handheld_case.py` is the case for a handheld version of the bench rig, written as code with
[build123d](https://github.com/gumyr/build123d) (a free Python CAD library). **Model eye only, not for imaging people.**

```
pip install build123d
python hardware/handheld_case.py          # writes hardware/out/ (about 4 minutes)
```

Version 2 is one sculpted body. A loft runs a smooth surface through a row of cross-sections (`BODY_SLICES`):
small circles at the eyecup, a swell around the lens, a slim waist, then rounded squares ("squircles") that grow
into the head. Edit a row and the whole body reshapes without a crease. On top of that:
- an angled back face (the "visor", tilted up towards your eye) with a black plate that frames the screen;
- a halo ring set into the barrel (translucent plastic);
- hexagon vents that fade from big to small on both sides of the head;
- a lens hatch held by 4 small magnets, so there are no screws on the outside of the lens area;
- every clamshell screw on the left side, so the right side is clean;
- a trigger panel set into the grip's front, following its curve, 3.5 mm proud; you press it in (see below).

It is hollowed out and cut down the middle into a left and a right half, like most plastic gadgets.
(Version 0, built from boxes, and version 1, a revolved barrel + rounded box, are in git history.)

Output (`hardware/out/`, not committed):
- `stl/<part>.stl`: each printed part already lying flat for the slicer
- `step/<part>.step`: the same parts as STEP (exact shapes, best for Onshape)
- `handheld_case_assembly.step`: everything in place, plus simple stand-ins for the bought parts, named `ref_...`
- `summary.txt`: overall size and print size of each part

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
| eyecup | rim down; TPU if you can | pushes onto the nose; its rim sets the 45 mm eye distance |
| polarizer_ring | back face down, black | camera polarizer: 15 mm film disc glued in its front seat; turns +-25 degrees, clamped by one M2 x 4 screw |
| led_polarizer_cap | front face down, black | LED polarizer: 7 mm film disc glued in its front seat; pushes onto the LED, a pin keys it |
| visor | flat, 1.2 mm, black | glued into the recess on the angled back |
| halo | flat ring, translucent PETG | trapped in its groove when the halves close |
| trigger | on its flat side, black | tips on a 3 mm pin trapped between the halves |
| grip_pad_left, grip_pad_right | outside face up, black; light supports under the curved edges | 1.6 mm panels set flush into each side of the grip; two pegs locate them, a few drops of glue hold them |

Colours: white for the two halves (and the eyecup/halo as listed), black for the hatch, grip pads, trigger, visor
and both polarizer holders. Each colour is a separate part, so any single-colour printer does it with two spools.

Finish (Andrew's pick, 2026-12-07): the look of a Tesla charging connector handle, a white satin plastic with a soft
sheen, not gloss and not chalky matte. Tesla does not publish the resin; injection-moulded charge handles are
usually an engineering plastic such as PC/ABS, which a home printer cannot mould. To get close on a printer:
print the white parts in PETG or ASA (ASA takes sanding and sun best; PLA works for a first fit check) with 0.12-0.16 mm
layers on the curved outside, then sand 220 -> 400 -> 600 grit, one coat of filler primer, sand 600 again, and spray a
satin white (two light coats). The black parts look best left as printed in a matte black filament.

The halves are about 248 x 243 mm, so they need a ~256 mm bed (Bambu A1/P1/X1). Clamshell screws: 8 x M3
(M3 x 12-20). Trigger pin: a 3 mm steel dowel (or rod) about 27 mm long. Magnets: 8 x 5 x 2 mm neodymium (4 in the hatch, 4 in the body; check they attract before the glue
sets). Camera: M2 x 5 self-tapping into its posts. Pi 4: M2.5 x 6 into the standoffs.

Assembly order: camera + LED on the camera wall, Pi 4 on its standoffs, screen into the back pocket (a dab of hot
glue), focus button, microswitch onto its pad in the right half (2 x M2), trigger with its pin into the right half's pin hole, power bank into
the grip, halo ring into its groove, close the left half and screw it shut. Then the grip pads (pegs into their holes, a
few drops of glue), the
visor plate, felt into the lens slot, lens in, hatch on, eyecup on.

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

The trigger is a rounded panel (20 x 35 mm) set into the front of the grip just under the head, with a thin 0.5 mm
gap all round, like the buttons on a power drill or a hair dryer. Its front follows the grip's own curve but stands
3.5 mm proud of it (`TRIGGER_PROUD`), so you see it from the side and find it without looking. You press it in with the index finger.
It tips on a 3 mm pin near its lower end, so the top (under your index finger) moves in most. The pin sits in blind
holes in the walls beside the panel and is trapped when the halves close, so there is no hole on the outside. A tab
on the panel's back pushes the lever of a small microswitch, which clicks after about 1 mm of tab travel (about 1.5 mm
at the top of the panel) and tells the Pi to shoot. The switch's lever spring pushes the panel back out, and a ledge
above the tab holds it flush. The switch body is the stop at about 8 degrees (about 4 mm at the top). Wire the
switch's common and normally-open pins to a GPIO pin and ground.
Checked in the script's geometry (not yet printed): at rest nothing overlaps; pressed from 0 to 10 degrees the panel
never touches the shell or the power bank; it reaches the switch lever at about 3 degrees. If yours clicks too early or
too late, move `SWITCH_X` or `TRIGGER_TAB`.

The loop handle of the first v2 is gone (it is in git history). Without it the camera probably no longer stands up by
itself on its foot; lay it on its side.

The borrowed 30 D lens is never glued or taped: the felt goes on the plastic, and the hatch only presses on the ring.
Print the outside white if you like, but paint the inside of the light tube matte black (or line it with black
flocking paper), so stray light does not bounce around.
