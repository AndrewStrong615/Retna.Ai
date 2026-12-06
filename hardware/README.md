# Hardware: handheld case

`handheld_case.py` is the case for a handheld version of the bench rig, written as code with
[build123d](https://github.com/gumyr/build123d) (a free Python CAD library). **Model eye only, not for imaging people.**

```
pip install build123d
python hardware/handheld_case.py          # writes hardware/out/
```

Version 1 is one smooth shape: a round barrel that swells around the lens and flares into a rounded head,
and a lofted grip that widens where it meets the head. It is hollowed out and cut down the middle into a
left and a right half, like most plastic gadgets. (Version 0, built from boxes, is in git history.)

Output (`hardware/out/`, not committed):
- `stl/<part>.stl`: each printed part already lying flat for the slicer
- `step/<part>.step`: the same parts as STEP (exact shapes, best for Onshape)
- `handheld_case_assembly.step`: everything in place, plus simple stand-ins for the bought parts, named `ref_...`
- `summary.txt`: overall size and print size of each part

## Before printing: measure these

They are marked `MEASURE` in the script. Change the number and run it again.
1. `LENS_RING_DIA`, `LENS_RING_THICK`: the 30 D lens ring (most important).
2. `PB_L`, `PB_W`, `PB_T`: your power bank. A smaller bank makes the grip shorter.
3. `SCR_ACTIVE_DY`: whether the LCD's picture sits off-centre on its board.
4. `CAM_LENS_FROM_TOP`: Camera Module 3 lens centre below the board's top edge.

## Parts

| Part | Print | Notes |
|---|---|---|
| shell_left | cut face down, no supports outside | screw heads sink into this half |
| shell_right | cut face down | screws bite into this half |
| lens_hatch | arch standing on its flat face | 2 x M3 x 12 from the top |
| eyecup | rim down; TPU if you can | pushes onto the nose; its rim sets the 45 mm eye distance |
| filter_card | flat, 1.2 mm | tape crossed polarizer squares over its two windows |

The halves are about 250 x 228 mm, so they need a ~256 mm bed (Bambu A1/P1/X1, Prusa MK4 diagonally).
Clamshell screws: 12 x M3 (M3 x 16-20). Camera: M2 x 5 self-tapping into its posts. Pi 4: M2.5 x 6 into
the standoffs on the right half (the left half's two posts only support the board).

Assembly order: camera + LED on the camera wall (right half), Pi 4 on its standoffs, screen into the back
pocket (a dab of hot glue), buttons, power bank into the grip, close the left half and screw it shut.
Then felt into the lens slot, lens in, hatch on, eyecup on, filter card in.

The borrowed 30 D lens is never glued or taped: the felt goes on the plastic, and the hatch only presses on the ring.
Print the halves in a dark colour, or paint the inside of the tube matte black, so stray light does not bounce around.
