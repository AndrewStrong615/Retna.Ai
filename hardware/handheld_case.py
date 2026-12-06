r"""
Handheld retina camera case, version 1: one smooth shell (model eye only, not for people).

Parametric CAD code written with build123d (pip install build123d). Every size is
a named variable in the PARAMETERS section: change a number, run the script
again, and every part follows.

    python hardware/handheld_case.py                 # parts + assembly -> hardware/out/
    python hardware/handheld_case.py --out somewhere

Version 0 (in git history) was built from boxes. Version 1 is shaped like a
product: a round barrel that swells around the lens and flares into a rounded
head, and a lofted grip that widens where it meets the head. The whole outside
is ONE solid, hollowed out, then cut down the middle (the plane y = 0) into a
left and a right half, the way most plastic gadgets are made. Each half prints
lying on its flat cut face, so the curved outside needs no supports.

It reuses the bench rig parts: Raspberry Pi 4, Camera Module 3 (standard), one
white 5 mm LED, the borrowed 30 D lens, a USB-C power bank, a 2-inch SPI LCD
(Waveshare-style 58 x 35 mm board) and two 12 mm push buttons (focus = thumb on
the back, shoot = trigger on the grip).

Side view (model eye on the left, user on the right):

    model eye  eyecup  lens   round barrel        head: camera | Pi 4 | screen
       ( )    (====(  (|)  )=================(=====[cam]  [Pi]   [LCD]=====)
                                                   \                  /
                                                    \   grip with    /  <- trigger on the front
                                                     \  power bank  /

Axes: X = along the optical axis, from the model eye (-X) towards the user
(+X). Y = left/right. Z = up. The centre of the 30 D lens is the origin, so the
optical axis is the line y = 0, z = 0.

Printed parts (each exported lying flat for a slicer):
    shell_left   left half of the barrel + head + grip (screw heads go in here)
    shell_right  right half (the screws bite into this half)
    lens_hatch   curved lid over the lens slot; part of the barrel's outside
    eyecup       soft cup on the nose (TPU if you can, PLA works); sets the eye distance
    filter_card  card with two windows for the crossed polarizer squares

The borrowed lens is NEVER glued or taped: it sits in a slot lined with felt
(glue the felt to the plastic, not to the lens) and the hatch presses on its
ring only.

Sizes that come from guesses or generic parts are marked "MEASURE".
"""

import argparse
from pathlib import Path

from build123d import (
    Axis,
    Box,
    Color,
    Compound,
    Cylinder,
    GeomType,
    Location,
    Plane,
    Polyline,
    Pos,
    RectangleRounded,
    Rot,
    export_step,
    export_stl,
    loft,
    make_face,
    revolve,
)

# =============================================================================
# PARAMETERS (all sizes in millimetres)
# =============================================================================

# ---- 3D printing ------------------------------------------------------------
WALL = 3.0            # shell wall thickness
FIT = 0.3             # gap added where two things must slide together (FDM)
SCREW_PILOT = 2.5     # hole an M3 screw bites into
SCREW_CLEAR = 3.4     # hole an M3 screw passes through
SCREW_HEAD = 6.2      # counterbore for the M3 screw head (sits below the surface)

# ---- 30 D indirect ophthalmoscopy lens (dad's lens: MEASURE) ----------------
LENS_RING_DIA = 52.0    # MEASURE: outer diameter of the lens ring (housing)
LENS_RING_THICK = 16.0  # MEASURE: thickness of the ring along the optical axis
LENS_RIM_LIP = 4.0      # how much the slot's end walls overlap the ring's edge
FELT = 1.0              # sticky-back felt lining, glued to the PLASTIC
LENS_TO_EYE = 45.0      # lens centre -> model-eye pupil (bench rig: ~4.5 cm)
CAM_DIST = 135.0        # lens centre -> front of the camera lens (rig: 13-14 cm)

# ---- Raspberry Pi Camera Module 3, standard lens ----------------------------
# Board 25 x 23.86 mm, same holes as Camera Module 2 (2.2 mm, 21 mm apart
# sideways, 12.5 mm up/down, 2 mm from the top edge); 11.5 mm tall with the lens.
CAM_W = 25.0
CAM_H = 23.86
CAM_HOLE_DX = 21.0
CAM_HOLE_DZ = 12.5
CAM_HOLE_FROM_TOP = 2.0
CAM_LENS_FROM_TOP = 9.46    # MEASURE: lens centre below the board's top edge
CAM_LENS_LEN = 10.5         # board front face -> front of the lens
CAM_WINDOW = 11.5           # square window in the camera wall for the lens
CAM_BOSS_H = 2.0            # posts that keep the board's parts off the wall
CAM_SCREW_PILOT = 1.8       # M2 self-tapping screws

# ---- White LED --------------------------------------------------------------
LED_DIA = 5.0
LED_ABOVE_AXIS = 14.0   # just above the camera board

# ---- Polarizer filter card --------------------------------------------------
FILTER_T = 1.2
FILTER_GAP = 4.0        # gap between the card and the camera lens front
FILTER_TAB = 8.0        # how far the card sticks out of the top of the head

# ---- Barrel (round) ---------------------------------------------------------
TUBE_IN = 44.0          # inside diameter of the light tube (print black or paint matte black)
HOOD_IN = 46.0          # inside diameter of the nose in front of the lens
BARREL_R = 30.0         # outside radius of the barrel
LENS_BULGE_R = 34.0     # the barrel swells to this radius around the lens
NOSE_R = 27.0           # outside radius of the nose the eyecup slides over
NOSE_FRONT = -35.0      # front end of the nose (x)
NOSE_LEN = 10.0         # length of the nose that the eyecup covers
FLARE_R = 32.0          # the barrel flares to this radius where it meets the head
SMOOTH_R = 6.0          # how round the barrel's curves are

# ---- Head (rounded box: camera, Pi 4, screen) -------------------------------
HEAD_X0 = 118.0         # front face of the head (x); it wraps the end of the barrel
HEAD_DEPTH = 86.0       # deep enough for the grip to sit under it
HEAD_W = 72.0
HEAD_TOP = 42.0         # top of the head (z)
HEAD_ROUND = 8.0        # corner/edge radius of the head
TUBE_IN_HEAD_R = 25.0   # outside radius of the light tube inside the head

# ---- Raspberry Pi 4 (stands upright behind the camera) ----------------------
PI_L = 85.0             # board length (goes up/down)
PI_W = 56.0             # board width (goes left/right)
PI_HOLE_INSET = 3.5
PI_HOLE_DX = 58.0       # hole spacing along the board
PI_HOLE_DY = 49.0       # hole spacing across the board (M2.5)
PI_HOLE_PILOT = 2.2
PI_STANDOFF = 10.0      # camera wall -> Pi board (the camera sits in between)
PI_PCB_T = 1.5
PI_TOP_GAP = 2.0        # gap between the board's top edge and the head's roof

# ---- 2-inch SPI LCD (Waveshare-style 240 x 320, ST7789) ---------------------
SCR_W = 58.0
SCR_H = 35.0
SCR_ACTIVE_W = 40.8
SCR_ACTIVE_H = 30.6
SCR_ACTIVE_DY = 0.0     # MEASURE: sideways offset of the picture from the board centre
SCR_THICK = 7.0
SCR_POCKET = 1.2        # how deep the board sits into the back wall
SCR_CZ = 14.0           # height of the screen centre (z)

# ---- Buttons ----------------------------------------------------------------
BUTTON_HOLE = 12.0      # 12 mm panel-mount momentary push buttons
FOCUS_Z = -20.0         # focus button on the back, under the screen (thumb)

# ---- USB-C power bank (MEASURE yours) ---------------------------------------
PB_L = 92.0             # e.g. a 10,000 mAh "PowerCore"-size bank: 92 x 60 x 22
PB_W = 60.0
PB_T = 22.0

# ---- Grip -------------------------------------------------------------------
GRIP_ANGLE = 10.0       # backwards lean, like a pistol grip (degrees)
GRIP_TOP_ZONE = 30.0    # room above the power bank for the trigger and the cable plug
GRIP_BOTTOM_T = 8.0     # thick bottom (holds the lowest screw)
GRIP_FLARE = 6.0        # the grip widens by this much where it meets the head
TRIGGER_DOWN = 20.0     # trigger centre below the top of the grip (along the grip)

# =============================================================================
# DERIVED SIZES (no need to edit)
# =============================================================================

SLOT_DIA = LENS_RING_DIA + 2 * FELT + FIT
SLOT_W = LENS_RING_THICK + 2 * FELT + FIT
LENS_AP = LENS_RING_DIA - 2 * LENS_RIM_LIP
SLOT_END_WALL = 4.0
HATCH_HALF_X = SLOT_W / 2 + SLOT_END_WALL       # the hatch covers this much of the barrel's length
HATCH_SCREW_Y = (SLOT_DIA / 2 + LENS_BULGE_R) / 2

CAM_WALL_T = 3.0
CW_R = CAM_DIST + CAM_LENS_LEN - CAM_BOSS_H     # back face of the camera wall
CW_F = CW_R - CAM_WALL_T                        # front face
CAM_TOP = CAM_LENS_FROM_TOP
CAM_BOTTOM = CAM_LENS_FROM_TOP - CAM_H
CAM_HOLE_Z_TOP = CAM_LENS_FROM_TOP - CAM_HOLE_FROM_TOP
CAM_HOLE_Z_BOT = CAM_HOLE_Z_TOP - CAM_HOLE_DZ
FILTER_X = CAM_DIST - FILTER_GAP - FILTER_T / 2

HEAD_X1 = HEAD_X0 + HEAD_DEPTH
HEAD_IN_TOP = HEAD_TOP - WALL
PI_TOP = HEAD_IN_TOP - PI_TOP_GAP
PI_BOTTOM = PI_TOP - PI_L
HEAD_IN_BOTTOM = PI_BOTTOM - 2.0
HEAD_BOTTOM = HEAD_IN_BOTTOM - WALL
HEAD_CX = (HEAD_X0 + HEAD_X1) / 2
PI_X = CW_R + PI_STANDOFF                       # front face of the Pi board

GRIP_CAV_X = PB_W + 2 * FIT
GRIP_CAV_Y = PB_T + 2 * FIT
GRIP_OUT_X = GRIP_CAV_X + 2 * 2.5
GRIP_OUT_Y = GRIP_CAV_Y + 2 * 2.5
GRIP_LEN = GRIP_TOP_ZONE + PB_L + FIT           # top of grip -> top of its thick bottom
GRIP_X = HEAD_CX

# Clamshell screws, all running along Y across the cut at y = 0: (x, z).
# Head ones sit in gaps between the camera wall, the Pi and the screen; barrel
# ones in the barrel's thick wall above and below the light tube.
BARREL_SCREWS = [(50.0, 26.0), (50.0, -26.0), (105.0, 26.0), (105.0, -26.0)]
HEAD_SCREWS = [(HEAD_X0 + WALL + 3.0, 32.0), (HEAD_X0 + WALL + 3.0, -32.0),
               (CW_R + 5.0, 24.0), (CW_R + 5.0, HEAD_IN_BOTTOM + 8.0),
               (HEAD_X1 - 18.0, 30.0), (HEAD_X1 - 18.0, HEAD_IN_BOTTOM + 8.0)]
HEAD_BOSS_R = 4.5
GRIP_SCREWS_LOCAL = [(20.0, -12.0), (0.0, -GRIP_LEN - GRIP_BOTTOM_T / 2)]   # (x, z) in the grip's frame


# =============================================================================
# SMALL HELPERS
# =============================================================================

def box(x0, x1, y0, y1, z0, z1):
    """A box given by its min/max corners (easier to read than centre + size)."""
    return Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * Box(x1 - x0, y1 - y0, z1 - z0)


def cyl_x(radius, x0, x1, y=0.0, z=0.0):
    """Cylinder lying along X (a Cylinder is built along Z, so turn it 90 degrees about Y)."""
    return Pos((x0 + x1) / 2, y, z) * Rot(0, 90, 0) * Cylinder(radius, x1 - x0)


def cyl_y(radius, y0, y1, x=0.0, z=0.0):
    return Pos(x, (y0 + y1) / 2, z) * Rot(90, 0, 0) * Cylinder(radius, y1 - y0)


def cyl_z(radius, z0, z1, x=0.0, y=0.0):
    return Pos(x, y, (z0 + z1) / 2) * Cylinder(radius, z1 - z0)


def rounded_box_z(sx, sy, z0, z1, r):
    """Box along Z with rounded vertical edges."""
    body = box(-sx / 2 + r, sx / 2 - r, -sy / 2, sy / 2, z0, z1)
    body += box(-sx / 2, sx / 2, -sy / 2 + r, sy / 2 - r, z0, z1)
    for cx in (-sx / 2 + r, sx / 2 - r):
        for cy in (-sy / 2 + r, sy / 2 - r):
            body += cyl_z(r, z0, z1, cx, cy)
    return body


def rounded_box(x0, x1, y0, y1, z0, z1, r):
    """Box with EVERY edge rounded (like a phone or a remote control)."""
    b = box(x0, x1, y0, y1, z0, z1).solids()[0]
    return b.fillet(r, b.edges())


def union(shapes):
    result = shapes[0]
    for s in shapes[1:]:
        result = result + s
    return result


def try_fillet(shape, edges, radius, what):
    """Round the edges where two shapes meet. If the CAD kernel cannot (odd
    geometry), keep the sharp joint and say so: the part is still fine."""
    if not edges:
        return shape
    try:
        return shape.solids()[0].fillet(radius, edges)
    except Exception:
        print(f"  note: could not round the {what} joint; left it sharp")
        return shape


def grip_location():
    """The grip's own frame: its top centre sits at the head's underside, and it
    leans back by GRIP_ANGLE (a negative turn about Y moves its bottom to +X)."""
    return Location((GRIP_X, 0, HEAD_BOTTOM)) * Rot(0, -GRIP_ANGLE, 0)


def pi_holes():
    """Pi 4 holes in body coordinates (y, z). The board stands upright: its
    mounting-hole end at the top, the USB/Ethernet end at the bottom."""
    pts = []
    for along in (PI_HOLE_INSET, PI_HOLE_INSET + PI_HOLE_DX):
        for across in (PI_HOLE_INSET, PI_HOLE_INSET + PI_HOLE_DY):
            pts.append((-PI_W / 2 + across, PI_TOP - along))
    return pts


# =============================================================================
# THE OUTSIDE SHAPE
# =============================================================================

def make_barrel_outer():
    """The barrel is a revolved profile: draw the outline (radius vs x) once and
    spin it around the optical axis. The corners are then rounded."""
    x_bulge0, x_bulge1 = -HATCH_HALF_X - 4.0, HATCH_HALF_X + 4.0
    pts = [
        (NOSE_FRONT, NOSE_R),
        (NOSE_FRONT + NOSE_LEN, NOSE_R),               # end of the eyecup's sleeve
        (x_bulge0 - 3.0, LENS_BULGE_R),                # swell around the lens
        (x_bulge1 + 3.0, LENS_BULGE_R),
        (x_bulge1 + 12.0, BARREL_R),                   # back down to the barrel
        (HEAD_X0 - 14.0, BARREL_R),
        (HEAD_X0, FLARE_R),                            # flare into the head
        (HEAD_X0 + 10.0, FLARE_R),                     # (ends inside the head)
    ]
    outline = [(NOSE_FRONT, 0, 0)] + [(x, 0, r) for x, r in pts] + [(pts[-1][0], 0, 0)]
    solid = revolve(make_face(Polyline(*outline, close=True)), axis=Axis.X).solids()[0]
    round_at = [p[0] for p in pts[1:6]]
    edges = [e for e in solid.edges() if e.geom_type == GeomType.CIRCLE
             and any(abs(e.center().X - x) < 0.01 for x in round_at)]
    solid = solid.fillet(SMOOTH_R, edges)
    # soften the front rim of the nose a little
    front = [e for e in solid.edges() if e.geom_type == GeomType.CIRCLE and abs(e.center().X - NOSE_FRONT) < 0.01]
    return solid.fillet(1.5, front)


def make_head_outer():
    return rounded_box(HEAD_X0, HEAD_X1, -HEAD_W / 2, HEAD_W / 2, HEAD_BOTTOM, HEAD_TOP, HEAD_ROUND)


def make_grip_outer_local():
    """A loft: rounded-rectangle slices at a few heights, joined smoothly. It
    flares out at the top (blends into the head) and the bottom is rounded."""
    slices = [
        (14.0, GRIP_OUT_X + GRIP_FLARE, GRIP_OUT_Y + GRIP_FLARE),       # inside the head
        (0.0, GRIP_OUT_X + GRIP_FLARE * 0.6, GRIP_OUT_Y + GRIP_FLARE * 0.6),
        (-30.0, GRIP_OUT_X + 1.0, GRIP_OUT_Y + 0.8),
        (-GRIP_LEN - GRIP_BOTTOM_T, GRIP_OUT_X, GRIP_OUT_Y),
    ]
    sections = [Plane.XY.offset(z) * RectangleRounded(w, d, d / 2 - 1.5) for z, w, d in slices]
    grip = loft(sections).solids()[0]
    bottom = grip.faces().sort_by(Axis.Z)[0]
    return grip.fillet(7.0, bottom.edges())


def make_outer():
    barrel = make_barrel_outer()
    head = make_head_outer()
    grip = grip_location() * make_grip_outer_local()
    outer = barrel + head
    # round the ring where the barrel meets the head's front face
    ring = [e for e in outer.edges() if abs(e.center().X - HEAD_X0) < 0.05
            and e.geom_type == GeomType.CIRCLE]
    outer = try_fillet(outer, ring, 3.0, "barrel-head")
    before = set(outer.edges()) | set(grip.edges())
    outer = outer + grip
    seam = [e for e in outer.edges() if e not in before and abs(e.center().Z - HEAD_BOTTOM) < 3.0]
    outer = try_fillet(outer, seam, 4.0, "grip-head")
    return outer


# =============================================================================
# THE WHOLE SHELL (before it is cut into halves)
# =============================================================================

def make_shell():
    shell = make_outer()

    # ---- hollow it out ----
    grip_cav = grip_location() * rounded_box_z(GRIP_CAV_X, GRIP_CAV_Y, -GRIP_LEN, 40.0, 5.0)
    grip_cav = grip_cav & box(HEAD_X0 - 100, HEAD_X1 + 100, -100, 100, -400, HEAD_IN_BOTTOM + 0.5)
    cuts = [
        cyl_x(HOOD_IN / 2, NOSE_FRONT - 1, -HATCH_HALF_X),                     # nose inside
        cyl_x(LENS_AP / 2, -HATCH_HALF_X - 1, HATCH_HALF_X + 1),                # clear view through the lens
        cyl_x(SLOT_DIA / 2, -SLOT_W / 2, SLOT_W / 2),                           # the lens slot...
        box(-SLOT_W / 2, SLOT_W / 2, -SLOT_DIA / 2, SLOT_DIA / 2, 0, LENS_BULGE_R + 1),  # ...open at the top
        cyl_x(TUBE_IN / 2, HATCH_HALF_X - 1, CW_F),                             # light tube
        # head inside: a rounded box one wall thinner than the outside
        rounded_box(HEAD_X0 + WALL, HEAD_X1 - WALL, -HEAD_W / 2 + WALL, HEAD_W / 2 - WALL,
                    HEAD_IN_BOTTOM, HEAD_IN_TOP, HEAD_ROUND - WALL),
        grip_cav,
    ]
    for c in cuts:
        shell = shell - c

    # ---- put back what lives inside the hollow head ----
    adds = [
        # the light tube continues inside the head up to the camera wall
        cyl_x(TUBE_IN_HEAD_R, HEAD_X0 + 1, CW_F) - cyl_x(TUBE_IN / 2, HEAD_X0, CW_F + 1),
        # the camera wall: a bulkhead across the head
        box(CW_F, CW_R, -HEAD_W / 2 + 1, HEAD_W / 2 - 1, HEAD_IN_BOTTOM - 1, HEAD_IN_TOP + 1)
        & rounded_box(HEAD_X0 + 1, HEAD_X1 - 1, -HEAD_W / 2 + 1, HEAD_W / 2 - 1,
                      HEAD_BOTTOM + 1, HEAD_TOP - 1, HEAD_ROUND - 1),
    ]
    # camera posts and a U-shaped lip that puts the board in the right place
    for hy in (-CAM_HOLE_DX / 2, CAM_HOLE_DX / 2):
        for hz in (CAM_HOLE_Z_TOP, CAM_HOLE_Z_BOT):
            adds.append(cyl_x(2.25, CW_R - 0.5, CW_R + CAM_BOSS_H, hy, hz))
    lip_out = box(CW_R - 0.5, CW_R + CAM_BOSS_H + 1.2, -CAM_W / 2 - FIT - 1.2, CAM_W / 2 + FIT + 1.2,
                  CAM_BOTTOM - FIT - 1.2, CAM_TOP + FIT + 1.2)
    lip_in = box(CW_R - 1, CW_R + CAM_BOSS_H + 2, -CAM_W / 2 - FIT, CAM_W / 2 + FIT, CAM_BOTTOM - 5, CAM_TOP + FIT)
    adds.append(lip_out - lip_in)
    # Pi standoffs, sticking back from the camera wall
    for (py, pz) in pi_holes():
        adds.append(cyl_x(3.0, CW_R - 0.5, PI_X, py, pz))
    # clamshell screw posts in the head (they span the full width; the cut splits each in two)
    for (sx, sz) in HEAD_SCREWS:
        adds.append(cyl_y(HEAD_BOSS_R, -HEAD_W / 2 + 1, HEAD_W / 2 - 1, sx, sz))
    # power-bank stop ribs and a screw post in the top of the grip
    for sy in (-1, 1):
        y_wall = sy * GRIP_CAV_Y / 2
        adds.append(grip_location() * box(-8, 8, min(y_wall, y_wall - sy * 2.0),
                                          max(y_wall, y_wall - sy * 2.0), -GRIP_TOP_ZONE, -GRIP_TOP_ZONE + 3))
    gx, gz = GRIP_SCREWS_LOCAL[0]
    adds.append(grip_location() * cyl_y(HEAD_BOSS_R, -GRIP_CAV_Y / 2 - 1, GRIP_CAV_Y / 2 + 1, gx, gz))
    shell = union([shell] + adds)

    # ---- holes ----
    holes = [
        # filter card slot: down through the head roof and into the tube
        box(FILTER_X - FILTER_T / 2 - 0.2, FILTER_X + FILTER_T / 2 + 0.2,
            -TUBE_IN / 2 - 1, TUBE_IN / 2 + 1, -TUBE_IN / 2 - 1, HEAD_TOP + 1),
        # camera window and LED hole
        box(CW_F - 1, CW_R + 1, -CAM_WINDOW / 2, CAM_WINDOW / 2, -CAM_WINDOW / 2, CAM_WINDOW / 2),
        cyl_x(LED_DIA / 2 + 0.15, CW_F - 1, CW_R + 1, 0, LED_ABOVE_AXIS),
        # cable gap in the camera wall (camera ribbon, LED wires) under the tube
        box(CW_F - 1, CW_R + 1, -20, 20, HEAD_IN_BOTTOM + 3, -TUBE_IN_HEAD_R - 3),
        # screen: window + a shallow pocket on the inside of the back wall
        box(HEAD_X1 - WALL - 1, HEAD_X1 + 1,
            SCR_ACTIVE_DY - SCR_ACTIVE_W / 2 - 0.3, SCR_ACTIVE_DY + SCR_ACTIVE_W / 2 + 0.3,
            SCR_CZ - SCR_ACTIVE_H / 2 - 0.3, SCR_CZ + SCR_ACTIVE_H / 2 + 0.3),
        box(HEAD_X1 - WALL - 5, HEAD_X1 - WALL + SCR_POCKET,
            -SCR_W / 2 - FIT, SCR_W / 2 + FIT, SCR_CZ - SCR_H / 2 - FIT, SCR_CZ + SCR_H / 2 + FIT),
        # focus button on the back
        cyl_x(BUTTON_HOLE / 2 + 0.15, HEAD_X1 - WALL - 1, HEAD_X1 + 1, 0, FOCUS_Z),
        # trigger on the front of the grip
        grip_location() * cyl_x(BUTTON_HOLE / 2 + 0.15, -GRIP_OUT_X / 2 - 10, -GRIP_CAV_X / 2 + 1, 0, -TRIGGER_DOWN),
    ]
    # cooling slots on both sides of the head (the Pi 4 gets warm)
    for i in range(5):
        vz = -38.0 + i * 6.0
        for side in (-1, 1):
            holes.append(box(HEAD_CX - 12, HEAD_CX + 18, side * HEAD_W / 2 - 4, side * HEAD_W / 2 + 4, vz - 1.5, vz + 1.5))
    for hy in (-CAM_HOLE_DX / 2, CAM_HOLE_DX / 2):
        for hz in (CAM_HOLE_Z_TOP, CAM_HOLE_Z_BOT):
            holes.append(cyl_x(CAM_SCREW_PILOT / 2, CW_R - 2.5, CW_R + CAM_BOSS_H + 1, hy, hz))
    for (py, pz) in pi_holes():
        holes.append(cyl_x(PI_HOLE_PILOT / 2, PI_X - 8, PI_X + 1, py, pz))
    for h in holes:
        shell = shell - h
    return shell


# =============================================================================
# CUTTING THE SHELL INTO PARTS
# =============================================================================

def clamshell_screw_holes(x, z, loc=None, y_out=60.0, head_depth=8.0, pilot_depth=14.0):
    """One screw across the cut: head sunk into the LEFT half (counterbore from
    the outside down to y = -head_depth), clearance hole to the cut, pilot hole
    into the RIGHT half. Returns (cuts for the left half, cuts for the right half)."""
    left = cyl_y(SCREW_HEAD / 2, -y_out, -head_depth, x, z) + cyl_y(SCREW_CLEAR / 2, -head_depth - 0.5, 0.5, x, z)
    right = cyl_y(SCREW_PILOT / 2, -0.5, pilot_depth, x, z)
    if loc is not None:
        left, right = loc * left, loc * right
    return left, right


def make_parts():
    shell = make_shell()

    # ---- lens hatch: the top half of the barrel over the lens ----
    # Cut from the solid OUTSIDE shape, then hollowed by the lens slot's circle,
    # so it is solid all round and holds the ring (through felt) from above.
    hatch_zone = box(-HATCH_HALF_X, HATCH_HALF_X, -60, 60, 0, 60)
    hatch = make_barrel_outer() & hatch_zone
    hatch = hatch - cyl_x(SLOT_DIA / 2, -SLOT_W / 2, SLOT_W / 2) - cyl_x(LENS_AP / 2, -HATCH_HALF_X - 1, HATCH_HALF_X + 1)
    body = shell - hatch_zone
    for sy in (-HATCH_SCREW_Y, HATCH_SCREW_Y):
        hatch = hatch - cyl_z(SCREW_CLEAR / 2, -1, 60, 0, sy) - cyl_z(SCREW_HEAD / 2, 7.0, 60, 0, sy)
        body = body - cyl_z(SCREW_PILOT / 2, -12, 1, 0, sy)

    # ---- left / right halves ----
    left = body & box(-200, 400, -100, 0, -400, 200)
    right = body & box(-200, 400, 0, 100, -400, 200)
    screws = []
    for (sx, sz) in BARREL_SCREWS:
        screws.append(clamshell_screw_holes(sx, sz, head_depth=6.0, pilot_depth=12.0))
    for (sx, sz) in HEAD_SCREWS:
        screws.append(clamshell_screw_holes(sx, sz))
    gx, gz = GRIP_SCREWS_LOCAL[0]
    screws.append(clamshell_screw_holes(gx, gz, grip_location(), head_depth=5.0, pilot_depth=9.0))
    gx, gz = GRIP_SCREWS_LOCAL[1]
    screws.append(clamshell_screw_holes(gx, gz, grip_location(), head_depth=6.0, pilot_depth=10.0))
    for cut_l, cut_r in screws:
        left = left - cut_l
        right = right - cut_r

    return {
        "shell_left": left,
        "shell_right": right,
        "lens_hatch": hatch,
        "eyecup": make_eyecup(),
        "filter_card": make_filter_card(),
    }


def make_eyecup():
    """Revolved cup: a sleeve that pushes onto the nose, flaring to a soft
    rounded rim. Resting its rim against the model eye's face sets the lens
    distance (the rim sits 5 mm short of the model-eye pupil)."""
    x_front = -LENS_TO_EYE + 5.0
    x_back = NOSE_FRONT + NOSE_LEN - 3.5          # stops before the rounded bend into the bulge
    r_in = NOSE_R + FIT
    t = 2.4
    outline = [
        (x_back, r_in), (x_back, r_in + t),            # back end of the sleeve
        (NOSE_FRONT - 1, r_in + t + 1.0),
        (x_front + 1.5, LENS_BULGE_R),                 # flare out to the rim
        (x_front, LENS_BULGE_R - 1.0),
        (x_front, HOOD_IN / 2 + 1.0),                  # front lip (clear of the light path)
        (NOSE_FRONT - 0.2, HOOD_IN / 2 + 1.0),
        (NOSE_FRONT - 0.2, r_in),                      # stop that rests on the nose's front
    ]
    pts = [(x, 0, r) for x, r in outline]
    cup = revolve(make_face(Polyline(*pts, close=True)), axis=Axis.X).solids()[0]
    rim = [e for e in cup.edges() if e.geom_type == GeomType.CIRCLE and abs(e.center().X - x_front) < 0.01]
    try:
        cup = cup.fillet(0.9, rim)
    except Exception:
        pass
    return cup


def make_filter_card():
    """Drops in through the slot in the top of the head. Tape one polarizer
    square over each window, the LED one turned 90 degrees to the camera one."""
    y_half = TUBE_IN / 2 + 1 - FIT
    z_bot = -TUBE_IN / 2 - 1 + FIT
    z_top = HEAD_TOP + FILTER_TAB
    card = box(FILTER_X - FILTER_T / 2, FILTER_X + FILTER_T / 2, -y_half, y_half, z_bot, z_top)
    card = card - box(FILTER_X - 1, FILTER_X + 1, -7, 7, -7, 7)                                   # camera window
    card = card - box(FILTER_X - 1, FILTER_X + 1, -5, 5, LED_ABOVE_AXIS - 5, LED_ABOVE_AXIS + 5)  # LED window
    card = card + box(FILTER_X - FILTER_T / 2, FILTER_X + FILTER_T / 2, -y_half - 4, y_half + 4,
                      HEAD_TOP + 1, z_top)                                                      # finger tab
    return card


# =============================================================================
# REFERENCE PARTS (not printed: stand-ins for the bought parts, for the
# assembly view and Onshape)
# =============================================================================

def make_reference_parts():
    ref = {}
    ref["model_eye"] = cyl_x(16, -LENS_TO_EYE - 40, -LENS_TO_EYE) - cyl_x(4, -LENS_TO_EYE - 1, -LENS_TO_EYE + 0.5)
    ref["lens_30D_ring"] = cyl_x(LENS_RING_DIA / 2, -LENS_RING_THICK / 2, LENS_RING_THICK / 2) - \
        cyl_x(LENS_RING_DIA / 2 - 3, -LENS_RING_THICK, LENS_RING_THICK)
    ref["lens_30D_glass"] = cyl_x(LENS_RING_DIA / 2 - 3, -4, 4)
    board_front = CW_R + CAM_BOSS_H
    ref["camera_board"] = box(board_front, board_front + 1.0, -CAM_W / 2, CAM_W / 2, CAM_BOTTOM, CAM_TOP)
    ref["camera_lens"] = box(CAM_DIST, board_front, -4.25, 4.25, -4.25, 4.25)
    ref["led"] = cyl_x(LED_DIA / 2, CW_F - 3, CW_R + 4, 0, LED_ABOVE_AXIS)
    # Pi 4 standing upright: board + USB/Ethernet blocks at the bottom end, GPIO along one side
    pi = box(PI_X, PI_X + PI_PCB_T, -PI_W / 2, PI_W / 2, PI_BOTTOM, PI_TOP)
    back = PI_X + PI_PCB_T
    pi += box(back, back + 16, -PI_W / 2 + 2, -PI_W / 2 + 18, PI_BOTTOM, PI_BOTTOM + 17.5)
    pi += box(back, back + 16, -PI_W / 2 + 20, -PI_W / 2 + 36, PI_BOTTOM, PI_BOTTOM + 17.5)
    pi += box(back, back + 13.5, -PI_W / 2 + 39, -PI_W / 2 + 54, PI_BOTTOM, PI_BOTTOM + 19)
    pi += box(back, back + 10, PI_W / 2 - 6, PI_W / 2 - 1, PI_BOTTOM + 27, PI_TOP - 7)
    ref["raspberry_pi_4"] = pi
    ref["lcd_2inch"] = box(HEAD_X1 - WALL + SCR_POCKET - SCR_THICK, HEAD_X1 - WALL + SCR_POCKET,
                           -SCR_W / 2, SCR_W / 2, SCR_CZ - SCR_H / 2, SCR_CZ + SCR_H / 2)
    ref["focus_button"] = cyl_x(BUTTON_HOLE / 2, HEAD_X1 - 20, HEAD_X1 + 4, 0, FOCUS_Z)
    pb = rounded_box_z(PB_W, PB_T, -GRIP_LEN, -GRIP_LEN + PB_L, 4.0)
    ref["power_bank"] = grip_location() * pb
    trig = cyl_x(BUTTON_HOLE / 2, -GRIP_OUT_X / 2 - 7, -GRIP_OUT_X / 2 + 16, 0, -TRIGGER_DOWN)
    ref["trigger_button"] = grip_location() * trig
    return ref


# =============================================================================
# EXPORT
# =============================================================================

PART_COLORS = {
    "shell_left": (0.93, 0.94, 0.95), "shell_right": (0.88, 0.89, 0.91),
    "lens_hatch": (0.36, 0.42, 0.85), "eyecup": (0.25, 0.26, 0.28), "filter_card": (0.95, 0.60, 0.15),
}
REF_COLORS = {
    "model_eye": (0.85, 0.45, 0.40), "lens_30D_ring": (0.15, 0.15, 0.15),
    "lens_30D_glass": (0.55, 0.80, 0.95), "camera_board": (0.10, 0.50, 0.25),
    "camera_lens": (0.12, 0.12, 0.12), "led": (1.0, 0.95, 0.6),
    "raspberry_pi_4": (0.10, 0.55, 0.25), "lcd_2inch": (0.25, 0.30, 0.85),
    "focus_button": (0.36, 0.42, 0.85), "power_bank": (0.20, 0.20, 0.22),
    "trigger_button": (0.36, 0.42, 0.85),
}

# How each printed part lies on the bed: rotation (x, y, z) in degrees.
PRINT_POSE = {
    "shell_left": (-90, 0, 0),    # cut face (facing +Y) down
    "shell_right": (90, 0, 0),    # cut face (facing -Y) down
    "lens_hatch": (0, 0, 0),      # its flat cut face (z = 0) is already the bottom
    "eyecup": (0, -90, 0),        # rim down
    "filter_card": (0, 90, 0),    # flat
}


def on_bed(shape):
    """Move a shape so it sits on z = 0, centred over x = y = 0."""
    bb = shape.bounding_box()
    return Pos(-(bb.min.X + bb.max.X) / 2, -(bb.min.Y + bb.max.Y) / 2, -bb.min.Z) * shape


def print_pose(name, shape):
    rx, ry, rz = PRINT_POSE[name]
    return on_bed(Rot(rx, ry, rz) * shape)


def build_all():
    return make_parts(), make_reference_parts()


def summary(printed):
    allp = union(list(printed.values()))
    bb = allp.bounding_box()
    lines = [
        f"Whole case: {bb.size.X:.0f} long x {bb.size.Y:.0f} wide x {bb.size.Z:.0f} tall (mm)",
        f"Lens centre -> camera lens front: {CAM_DIST:.0f} mm; lens -> model eye pupil: {LENS_TO_EYE:.0f} mm",
    ]
    for name, shape in printed.items():
        b = print_pose(name, shape).bounding_box()
        lines.append(f"  {name:12s} print size {b.size.X:6.1f} x {b.size.Y:6.1f} x {b.size.Z:6.1f} mm, "
                     f"volume {shape.volume / 1000:6.1f} cm3")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="Handheld retina camera case v1 (build123d)")
    ap.add_argument("--out", default=str(Path(__file__).parent / "out"))
    args = ap.parse_args()
    out = Path(args.out)
    (out / "stl").mkdir(parents=True, exist_ok=True)
    (out / "step").mkdir(parents=True, exist_ok=True)

    printed, ref = build_all()

    for name, shape in printed.items():
        if not shape.is_valid:
            raise SystemExit(f"{name}: the CAD kernel says this solid is not valid")
        flat = print_pose(name, shape)
        # fine tolerances so the curved surfaces stay smooth in the STL
        export_stl(flat, str(out / "stl" / f"{name}.stl"), tolerance=0.01, angular_tolerance=0.1)
        export_step(flat, str(out / "step" / f"{name}.step"))

    children = []
    for name, shape in printed.items():
        s = shape.moved(Location())
        s.label = name
        s.color = Color(*PART_COLORS[name])
        children.append(s)
    for name, shape in ref.items():
        s = shape.moved(Location())
        s.label = "ref_" + name
        s.color = Color(*REF_COLORS[name])
        children.append(s)
    export_step(Compound(label="handheld_case_v1", children=children), str(out / "handheld_case_assembly.step"))
    (out / "assembly_stl").mkdir(exist_ok=True)
    for name, shape in list(printed.items()) + [("ref_" + k, v) for k, v in ref.items()]:
        export_stl(shape, str(out / "assembly_stl" / f"{name}.stl"), tolerance=0.02, angular_tolerance=0.15)

    text = summary(printed)
    (out / "summary.txt").write_text(text + "\n")
    print(text)
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
