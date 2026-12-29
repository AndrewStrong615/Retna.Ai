"""
Lens slider for the bench rig (v1): holds the round 20 D lens upright and rides along
the long wooden beam, so the lens can be focused by hand (model eye only, not for people).

    side view (X = along the beam)          front view (looking along the beam)

      __ <- open top: the lens drops in          \\__   __/   <- rubber band hooks here
     |  |                                         |(   )|
     |  |\\                                        | '-' |    <- lens in a groove
     |  | \\  <- stiffening rib                     \\   /
     |__|__\\________                          ______|___|______
     |______________|  <- saddle             (__wing_______wing_)  <- hold it here
     |______________|  <- skirts                  |  beam |        <- skirts hug the beam

Why it looks like this:
 * The finger wings sit LOW, right on the beam. Pushing low slides the mount; pushing
   high up near the lens would tip it.
 * The saddle is much longer than it needs to be (60 mm), so it cannot twist on the beam.
 * The lens drops in from the top and rests by its own weight. Nothing presses on the
   glass: two thin lips hold only the outer ring. A rubber band over the ring's rim
   (never the glass) stops it from jumping out.
 * Every shape is a flat outline stretched along X, so it prints lying on its flat front
   face with NO supports. The STL is already turned that way.

Run (needs `pip install build123d`):
    python hardware/lens_slider.py --beam-width 38 --center-height 59.25
Writes lens_slider.stl (print this) and lens_slider.step to hardware/out/ and checks the
result with a stand-in lens and beam: it exits 1 if anything collides or is loose.
"""

import argparse
import os
import sys

from build123d import (Align, Box, Cone, Cylinder, Polyline, Pos, Rot, export_step,
                       export_stl, extrude, make_face)

# ---- MEASURE these on the real parts (all sizes in mm) ----------------------
LENS_D = 55.0          # outside diameter of the lens ring
LENS_T = 10.0          # thickness of the lens ring
BEAM_W = 38.0          # width of the wooden beam (a US "1x2" or "2x2" is 38 mm)
CENTER_H = 59.25       # top of the beam -> centre of the lens: its bottom edge sits 1.25 in (31.75) up, + half the lens

# ---- Gaps -------------------------------------------------------------------
LENS_GAP_D = 0.8       # added to the lens diameter: it must drop in without force
LENS_GAP_T = 0.8       # added to the lens thickness
BEAM_GAP = 0.4         # on EACH side of the beam: slides, but does not wobble

# ---- The mount's own sizes --------------------------------------------------
LIP = 1.5              # how far the lips reach over the lens ring (must stay off the glass)
LIP_T = 2.5            # thickness of the lips
RIM = 6.0              # plastic around the lens
RISE = 12.0            # the frame's arms end this far above the lens centre
SADDLE_L = 60.0        # length along the beam
SADDLE_T = 5.0         # thickness of the plate on top of the beam
SKIRT_T = 4.0          # thickness of the sides that hug the beam
SKIRT_H = 14.0         # how far they reach down (the beam must be thicker than this)
WING_W = 30.0          # finger wings: how far they stick out on each side
WING_H = 14.0          # ... and how tall they are
FLOOR = 3.0            # least plastic between the lens and the beam
BAND_R = 2.0           # half-round notch for the rubber band


def box(x0, x1, y0, y1, z0, z1):
    """A box given by its min/max corners."""
    return Pos(x0, y0, z0) * Box(x1 - x0, y1 - y0, z1 - z0, align=(Align.MIN,) * 3)


def cyl_x(radius, x0, x1, y=0.0, z=0.0):
    """A cylinder lying along X."""
    return Pos(x0, y, z) * Rot(0, 90, 0) * Cylinder(radius, x1 - x0, align=(Align.CENTER, Align.CENTER, Align.MIN))


def slot(radius, x0, x1, z):
    """A U-shaped hole: round at the bottom, straight up to the sky, so the lens can drop in."""
    return cyl_x(radius, x0, x1, 0, z) + box(x0, x1, -radius, radius, z, z + 200)


def build(lens_d=LENS_D, lens_t=LENS_T, beam_w=BEAM_W, h=CENTER_H):
    """The mount in use: X along the beam (front face at 0), Z up, the beam's top at z = 0."""
    r_pocket = (lens_d + LENS_GAP_D) / 2       # the groove the lens ring sits in
    r_view = lens_d / 2 - LIP                  # the opening the light passes through
    r_out = r_pocket + RIM                     # outside of the frame
    x_pocket = LIP_T, LIP_T + lens_t + LENS_GAP_T
    step = r_pocket - r_view                   # the back lip starts as a 45 degree slope ...
    frame_t = x_pocket[1] + step + 1.0         # ... so it prints without supports
    half = beam_w / 2 + BEAM_GAP               # inside of the skirts
    side = half + SKIRT_T                      # outside of the skirts

    # Low rigs : the groove may dip into the saddle, but a floor must stay under it.
    if h < r_pocket + FLOOR:
        sys.exit(f"--center-height must be at least {r_pocket + FLOOR:.1f} mm for this lens")

    # Saddle: plate on top of the beam plus a skirt down each side.
    part = box(0, SADDLE_L, -side, side, 0, SADDLE_T)
    for s in (-1, 1):
        part += box(0, SADDLE_L, min(s * half, s * side), max(s * half, s * side), -SKIRT_H, 0.01)
        # Finger wing: a flat bar with a round end, level with the saddle.
        tip = s * (side + WING_W - WING_H / 2)
        part += box(0, SADDLE_L, min(s * half, tip), max(s * half, tip), 0, WING_H)
        part += cyl_x(WING_H / 2, 0, SADDLE_L, tip, WING_H / 2)
    # The wings are taller than the saddle plate: fill the middle to the same height.
    part += box(0, SADDLE_L, -side, side, 0, WING_H)

    # Frame: a wall as wide as the lens, from the saddle up to just above the lens centre.
    foot = max(side, r_out)
    wall = Polyline((0, -foot, 0), (0, foot, 0), (0, r_out, h - 5), (0, r_out, h + RISE),
                    (0, -r_out, h + RISE), (0, -r_out, h - 5), close=True)
    part += extrude(make_face(wall), frame_t, dir=(1, 0, 0))

    # Rib behind the wall, below the light's path: keeps the frame from rocking.
    rib_top = h - r_out - 1
    if rib_top > WING_H + 5:
        rib = Polyline((frame_t - 0.1, -4, WING_H - 0.1), (SADDLE_L - 4, -4, WING_H - 0.1),
                       (frame_t - 0.1, -4, rib_top), close=True)
        part += extrude(make_face(rib), 8, dir=(0, 1, 0))

    # Cut the groove for the ring, its sloped back edge, and the opening for the light.
    part -= slot(r_pocket, *x_pocket, h)
    slope = Cone(r_pocket, r_view, step, align=(Align.CENTER, Align.CENTER, Align.MIN))
    part -= Pos(x_pocket[1], 0, h) * Rot(0, 90, 0) * slope
    wedge = Polyline((x_pocket[1], -r_pocket, h), (x_pocket[1], r_pocket, h),
                     (x_pocket[1] + step, r_view, h), (x_pocket[1] + step, -r_view, h), close=True)
    part -= extrude(make_face(wedge), 200, dir=(0, 0, 1))
    # The light opening runs the whole length, so a low lens does not look into the saddle or the wings.
    part -= slot(r_view, -1, SADDLE_L + 1, h)

    # Rubber band notches on the outside of both arms.
    for s in (-1, 1):
        part -= cyl_x(BAND_R, -1, frame_t + 1, s * r_out, h + 3)

    info = dict(r_pocket=r_pocket, r_view=r_view, r_out=r_out, frame_t=frame_t,
                lens_x=(x_pocket[0] + x_pocket[1]) / 2, half=half)
    return part, info


def check(part, info, lens_d, lens_t, beam_w, h):
    """Put a stand-in lens and beam into the finished shape and measure. Returns True if all is well."""
    def hit(shape):                    # volume two solids share, in mm3
        common = part & shape
        return 0.0 if common is None else getattr(common, "volume", sum(s.volume for s in common) if common else 0.0)

    x = info["lens_x"]
    lens = lambda dx=0, dz=0: cyl_x(lens_d / 2, x - lens_t / 2 + dx, x + lens_t / 2 + dx, 0, h + dz)
    beam = lambda dy=0: box(-50, 150, -beam_w / 2 + dy, beam_w / 2 + dy, -60, 0)
    light = cyl_x(info["r_view"] - 0.1, -50, 150, 0, h)
    rows = [
        ("one solid piece", len(part.solids()) == 1 and part.is_valid),
        ("the lens fits without touching", hit(lens()) < 0.01),
        ("the lens can drop in from the top", all(hit(lens(dz=z)) < 0.01 for z in (5, 15, 30, 60))),
        ("the lips hold it front and back", hit(lens(dx=-1.5)) > 1 and hit(lens(dx=3)) > 1),
        ("it rests on the groove", hit(lens(dz=-1)) > 1),
        ("the light's path is free", hit(light) < 0.01),
        ("the beam fits between the skirts", hit(beam()) < 0.01),
        ("the skirts stop it from moving sideways", hit(beam(1)) > 1 and hit(beam(-1)) > 1),
    ]
    for name, ok in rows:
        print("PASS" if ok else "FAIL", name)
    return all(ok for _, ok in rows)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--lens-diameter", type=float, default=LENS_D, help="outside diameter of the lens ring, mm")
    p.add_argument("--lens-thickness", type=float, default=LENS_T, help="thickness of the lens ring, mm")
    p.add_argument("--beam-width", type=float, default=BEAM_W, help="width of the wooden beam, mm")
    p.add_argument("--center-height", type=float, default=CENTER_H, help="top of the beam to the lens centre, mm")
    p.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "out"))
    a = p.parse_args()
    sizes = (a.lens_diameter, a.lens_thickness, a.beam_width, a.center_height)

    part, info = build(*sizes)
    ok = check(part, info, *sizes)
    # Turn it onto its flat front face (X becomes up): the way it is printed.
    printed = Rot(0, -90, 0) * part
    b = printed.bounding_box()
    printed = Pos(-b.min.X, -b.min.Y, -b.min.Z) * printed
    os.makedirs(a.out, exist_ok=True)
    export_stl(printed, os.path.join(a.out, "lens_slider.stl"), tolerance=0.05, angular_tolerance=0.1)
    export_step(part, os.path.join(a.out, "lens_slider.step"))
    s = printed.bounding_box().size
    print(f"print size {s.X:.0f} x {s.Y:.0f} x {s.Z:.0f} mm, {part.volume / 1000:.0f} cm3 of solid plastic")
    print(f"lens centre is {info['lens_x']:.1f} mm behind the flat front face")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
