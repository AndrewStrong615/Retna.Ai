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
- a loop handle: an arm sweeps from the grip's foot to the barrel, so the hand sits inside a closed loop and the
  camera stands up on its own;
- a halo ring set into the barrel (translucent plastic);
- hexagon vents that fade from big to small on both sides of the head;
- a lens hatch held by 4 small magnets, so there are no screws on the outside of the lens area;
- every clamshell screw on the left side, so the right side is clean;
- a real trigger: a curved blade that swings on a pin and clicks a microswitch inside the grip (see below).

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
| lens_hatch | arch standing on its flat face | held by 4 magnets (5 x 2 mm discs) |
| eyecup | rim down; TPU if you can | pushes onto the nose; its rim sets the 45 mm eye distance |
| filter_card | flat, 1.2 mm | tape crossed polarizer squares over its two windows |
| visor | flat, 1.2 mm, black | glued into the recess on the angled back |
| halo | flat ring, translucent PETG | trapped in its groove when the halves close |
| trigger | on its flat side, black | swings on an M3 screw across the grip |

The halves are about 248 x 244 mm, so they need a ~256 mm bed (Bambu A1/P1/X1). Clamshell screws: 10 x M3
(M3 x 12-20; the trigger's pin is one of them, M3 x 16). Magnets: 8 x 5 x 2 mm neodymium (4 in the hatch, 4 in the body; check they attract before the glue
sets). Camera: M2 x 5 self-tapping into its posts. Pi 4: M2.5 x 6 into the standoffs.

Assembly order: camera + LED on the camera wall, Pi 4 on its standoffs, screen into the back pocket (a dab of hot
glue), focus button, microswitch onto its pad in the right half (2 x M2), trigger onto its pin, power bank into
the grip, halo ring into its groove, close the left half and screw it shut. Then the
visor plate, felt into the lens slot, lens in, hatch on, eyecup on, filter card in.

## The trigger

The trigger is a curved blade (8 mm thick) that sticks out of a slot in the front of the grip, under the head. Its
finger face is concave and the tip hooks forward, so the index finger sits in it like on a drill or a spray gun.
Inside the grip it turns on a pin (an M3 screw across the grip, which also holds the halves together). A short tail
hangs down behind the pin. Pull the blade and the tail swings backwards into the lever of a small microswitch,
which clicks at about 10 degrees of pull (about 6 mm at the fingertip) and tells the Pi to shoot. The switch's lever
spring pushes the blade back, and a ledge under the tail stops it at rest. The switch body itself is the stop at
full pull. Wire the switch's common and normally-open pins to a GPIO pin and ground, as the old button was.
Checked in the script's geometry (not yet printed): the blade clears the shell from -3 to +15 degrees, and it
reaches the switch lever between 8 and 10 degrees. If yours clicks too early or too late, move `SWITCH_X`.

The borrowed 30 D lens is never glued or taped: the felt goes on the plastic, and the hatch only presses on the ring.
Print the outside white if you like, but paint the inside of the light tube matte black (or line it with black
flocking paper), so stray light does not bounce around.
