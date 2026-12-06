# Hardware: handheld case v0

`handheld_case.py` is a first, rough case for a handheld version of the bench rig,
written as code with [build123d](https://github.com/gumyr/build123d) (a free Python CAD library).
**Model eye only, not for imaging people.**

```
pip install build123d
python hardware/handheld_case.py          # writes hardware/out/
```

Output (`hardware/out/`, not committed):
- `stl/<part>.stl`: each printed part already lying flat for the slicer
- `step/<part>.step`: the same parts as STEP (exact shapes, best for Onshape)
- `handheld_case_assembly.step`: everything in place, plus simple stand-ins for the bought parts
  (lens, camera, Pi, screen, power bank, buttons, model eye), named `ref_...`
- `summary.txt`: overall size and print size of each part

## Before printing: measure these

They are marked `MEASURE` in the script. Change the number and run it again.
1. `LENS_RING_DIA`, `LENS_RING_THICK`: the 30 D lens ring (most important).
2. `PB_L`, `PB_W`, `PB_T`: your power bank. A smaller bank makes the grip shorter.
3. `SCR_ACTIVE_DX`: whether the LCD's picture sits off-centre on its board.
4. `CAM_LENS_FROM_TOP`: Camera Module 3 lens centre below the board's top edge (official drawing:
   Raspberry Pi "camera-module-3-standard-mechanical-drawing").

## Parts and how they go together

| Part | What it does | Fixings |
|---|---|---|
| main_body | hood, lens cradle, light tube, camera wall, Pi bay | print with tree supports |
| lens_clamp | presses the lens ring into its felt-lined slot | 2 x M3 x 10 |
| back_plate | screen window + focus button (thumb) | 4 x M3 x 10 |
| side_lid | closes the Pi bay, vent slots | 4 x M3 x 8 |
| grip | power bank + shoot button (trigger) | 4 x M3 x 10 from inside the bay |
| grip_cap | bottom of the grip | 2 x M3 x 8 through the sides |
| filter_card | crossed polarizer squares in front of camera and LED | drops into the slot |

Camera: M2 x 5 self-tapping screws into the four posts on the back of the camera wall.
Pi 4: M2.5 x 6 self-tapping screws into the standoffs. LED: push-fit in the 5 mm hole above the camera.

The borrowed 30 D lens is never glued or taped: stick felt to the PLASTIC of the slot and the clamp's
tongue, then drop the lens in and screw the clamp down gently.

Print the main body in black (or paint the tube inside matte black) so stray light does not bounce around.
