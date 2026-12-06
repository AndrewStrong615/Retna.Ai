r"""
Handheld retina camera case, version 0 (model eye only, not for people).

A first rough case written as parametric CAD code with build123d
(pip install build123d). Every size is a named variable in the PARAMETERS
section below: change a number, run the script again, and every part follows.

    python hardware/handheld_case.py                 # parts + assembly -> hardware/out/
    python hardware/handheld_case.py --out somewhere

It reuses the bench rig parts: Raspberry Pi 4, Camera Module 3 (standard),
one white 5 mm LED, the borrowed 30 D lens, a USB-C power bank, a 2-inch
SPI LCD (Waveshare-style 58 x 35 mm board) and two 12 mm push buttons
(focus = thumb, shoot = trigger).

Layout (looking from the side, model eye on the left, user on the right):

    model eye   hood  30D lens          tube              camera | screen
       ( )=====[====| | |==========================|filter|[cam]|[LCD]
                    cradle         Pi 4 in the bay below the tube   |
                                   ______________________________ |
                                                          \  grip  \  <- trigger
                                                           \ power  \
                                                            \ bank   \

Axes used everywhere: X = along the optical axis, from the model eye (-X)
towards the user (+X). Y = left/right. Z = up. The centre of the 30 D lens
is the origin (0, 0, 0), so the optical axis is the line y = 0, z = 0.

Printed parts (each exported lying flat, ready for a slicer):
    main_body    hood + lens cradle + light tube + camera wall + Pi bay
    lens_clamp   bar that holds the lens ring down in its felt-lined slot
    back_plate   rear cover with the screen window and the focus button
    side_lid     closes the open side of the Pi bay
    grip         pistol grip holding the power bank, with the trigger button
    grip_cap     bottom cap of the grip
    filter_card  thin card with two windows for the crossed polarizer squares

The borrowed lens is NEVER glued or taped: it sits in a slot lined with felt
(glue the felt to the plastic, not to the lens) and the clamp presses on its
ring only.

Sizes that come from guesses or generic parts are marked "MEASURE": check
them with a ruler or calipers before printing (above all the lens ring).
"""

import argparse
import math
from pathlib import Path

from build123d import (
    Box,
    Color,
    Compound,
    Cylinder,
    Location,
    Pos,
    Rot,
    export_step,
    export_stl,
)

# =============================================================================
# PARAMETERS (all sizes in millimetres)
# =============================================================================

# ---- 3D printing ------------------------------------------------------------
WALL = 2.5            # normal wall thickness (2-3 mm is sturdy in PLA/PETG)
FIT = 0.3             # gap added where two things must slide together (FDM)
SCREW_PILOT = 2.5     # hole for an M3 screw to bite into plastic
SCREW_CLEAR = 3.4     # hole an M3 screw passes through freely

# ---- 30 D indirect ophthalmoscopy lens (dad's lens: MEASURE) ----------------
LENS_RING_DIA = 52.0    # MEASURE: outer diameter of the lens ring (housing)
LENS_RING_THICK = 16.0  # MEASURE: thickness of the ring along the optical axis
LENS_RIM_LIP = 4.0      # how much the cradle walls overlap the ring's edge
FELT = 1.0              # felt lining (sticky-back felt, glued to the PLASTIC)
LENS_TO_EYE = 45.0      # lens centre -> model-eye pupil (bench rig: ~4.5 cm)
CAM_DIST = 135.0        # lens centre -> front of the camera lens (rig: 13-14 cm)

# ---- Raspberry Pi Camera Module 3, standard lens ----------------------------
# Board 25 x 23.86 mm; the mounting holes are the same as Camera Module 2
# (2.2 mm holes, 21 mm apart sideways, 12.5 mm apart up/down, 2 mm from the
# top edge). Total height with the lens is 11.5 mm (Raspberry Pi product page).
CAM_W = 25.0
CAM_H = 23.86
CAM_HOLE_DX = 21.0
CAM_HOLE_DZ = 12.5
CAM_HOLE_FROM_TOP = 2.0
CAM_LENS_FROM_TOP = 9.46    # MEASURE: lens centre below the board's top edge
CAM_LENS_LEN = 10.5         # board front face -> front of the lens
CAM_WINDOW = 11.5           # square window in the camera wall for the lens
CAM_BOSS_H = 2.0            # little posts that keep the board's parts off the wall
CAM_SCREW_PILOT = 1.8       # M2 self-tapping screws

# ---- White LED --------------------------------------------------------------
LED_DIA = 5.0
LED_ABOVE_AXIS = 14.0   # just above the camera board; light goes out through the 30 D

# ---- Polarizer filter card --------------------------------------------------
FILTER_T = 1.2          # card thickness (print it, tape a polarizer square on each window)
FILTER_GAP = 4.0        # gap between the card and the camera lens front
FILTER_TAB = 10.0       # finger tab that sticks out above the tube

# ---- Light tube and hood ----------------------------------------------------
TUBE_IN = 44.0          # inside of the square light tube (print in black, or paint it matte black)
HOOD_IN = 46.0          # inside diameter of the round hood in front of the lens
HOOD_GAP = 5.0          # the hood stops this far short of the model-eye pupil

# ---- Raspberry Pi 4 ---------------------------------------------------------
PI_L = 85.0
PI_W = 56.0
PI_HOLE_INSET = 3.5     # holes are 3.5 mm in from the edges...
PI_HOLE_DX = 58.0       # ...58 mm apart along the board...
PI_HOLE_DY = 49.0       # ...and 49 mm apart across it (M2.5)
PI_HOLE_PILOT = 2.2     # M2.5 self-tapping screws
PI_STANDOFF_H = 5.0
PI_PCB_T = 1.5
PI_HEADROOM = 22.0      # space above the board: USB/Ethernet (~16) and jumper wires on the GPIO
PI_X_FRONT = 30.0       # where the USB/Ethernet end of the board sits (x)

# ---- 2-inch SPI LCD (Waveshare-style 240 x 320, ST7789) ---------------------
SCR_W = 58.0            # board width (landscape)
SCR_H = 35.0            # board height
SCR_ACTIVE_W = 40.8     # visible display area
SCR_ACTIVE_H = 30.6
SCR_ACTIVE_DX = 0.0     # MEASURE: sideways offset of the display from the board centre
SCR_THICK = 7.0         # board + display + connector
SCR_POCKET = 1.5        # how deep the board sits into the back plate

# ---- Buttons ----------------------------------------------------------------
BUTTON_HOLE = 12.0      # 12 mm panel-mount momentary push buttons

# ---- USB-C power bank (MEASURE yours) ---------------------------------------
PB_L = 92.0             # e.g. a 10,000 mAh "PowerCore"-size bank: 92 x 60 x 22
PB_W = 60.0
PB_T = 22.0

# ---- Grip -------------------------------------------------------------------
GRIP_ANGLE = 15.0       # backwards rake of the grip, like a pistol (degrees)
GRIP_TOP_ZONE = 30.0    # space above the power bank for the trigger button and the cable plug
GRIP_X = 125.0          # where the top of the grip sits under the body (x)
GRIP_FLANGE_T = 6.0
GRIP_CORNER_R = 8.0
CAP_T = 3.0
CAP_PLUG_H = 6.0

BACK_T = 3.0            # back plate thickness
REAR_DEPTH = 16.0       # room behind the camera wall for the camera board and the screen

# =============================================================================
# DERIVED SIZES (worked out from the parameters above; no need to edit)
# =============================================================================

TUBE_OUT = TUBE_IN + 2 * WALL
TUBE_TOP = TUBE_OUT / 2
TUBE_BOTTOM = -TUBE_OUT / 2

# Lens cradle: a slot the ring drops into from above, lined with felt.
SLOT_DIA = LENS_RING_DIA + 2 * FELT + FIT
SLOT_W = LENS_RING_THICK + 2 * FELT + FIT
LENS_AP = LENS_RING_DIA - 2 * LENS_RIM_LIP          # clear opening in front/behind the lens
CRADLE_END_WALL = 4.0
CRADLE_SIDE_WALL = 7.5                               # thick enough for the clamp screws
CRADLE_X0 = -SLOT_W / 2 - CRADLE_END_WALL
CRADLE_X1 = SLOT_W / 2 + CRADLE_END_WALL
CRADLE_HALF_Y = SLOT_DIA / 2 + CRADLE_SIDE_WALL
CRADLE_HALF_Z = SLOT_DIA / 2 + CRADLE_END_WALL

HOOD_FRONT = -LENS_TO_EYE + HOOD_GAP

# Camera wall: the camera board screws to its back face, lens poking through.
CAM_WALL_T = 3.0
CW_R = CAM_DIST + CAM_LENS_LEN - CAM_BOSS_H          # back face of the camera wall
CW_F = CW_R - CAM_WALL_T                             # front face
CAM_TOP = CAM_LENS_FROM_TOP                          # board top edge (z), lens at z = 0
CAM_BOTTOM = CAM_LENS_FROM_TOP - CAM_H               # board bottom edge (ribbon side)
CAM_HOLE_Z_TOP = CAM_LENS_FROM_TOP - CAM_HOLE_FROM_TOP
CAM_HOLE_Z_BOT = CAM_HOLE_Z_TOP - CAM_HOLE_DZ
FILTER_X = CAM_DIST - FILTER_GAP - FILTER_T / 2       # centre of the filter slot

REAR_IN = CW_R + REAR_DEPTH                          # where the back plate starts
BODY_W = PI_W + 8.0 + 2 * WALL
BODY_HALF_Y = BODY_W / 2
BAY_X0 = CRADLE_X1                                   # bay starts right behind the cradle
BAY_IN_H = PI_STANDOFF_H + PI_PCB_T + PI_HEADROOM + 2.0
BAY_FLOOR = TUBE_BOTTOM - BAY_IN_H                   # top of the bay floor
BAY_BOTTOM = BAY_FLOOR - WALL                        # underside of the body

PI_X_REAR = PI_X_FRONT + PI_L
PI_Y0 = -PI_W / 2                                    # USB-C / HDMI edge faces the side lid (-Y)

# Back-plate screw posts in the four inside corners
BP_Y = BODY_HALF_Y - WALL - 4.0
BP_Z_TOP = TUBE_TOP - WALL - 4.0
BP_Z_BOT = BAY_FLOOR + 4.0
SCR_CZ = BP_Z_TOP - 4.0 - 1.0 - SCR_H / 2            # screen sits just under the top posts
FOCUS_Z = (BAY_FLOOR + TUBE_BOTTOM) / 2 - 2.0        # thumb button under the screen

# Side-lid screw blocks
LID_BLOCK = 7.0
LID_X = (BAY_X0 + WALL + 4.0, REAR_IN - 18.0)
LID_Z = (BAY_FLOOR + LID_BLOCK / 2, TUBE_BOTTOM - LID_BLOCK / 2)

# Grip cross-section (in the grip's own frame: x front/back, y left/right, z along the grip)
GRIP_CAV_X = PB_W + 2 * FIT
GRIP_CAV_Y = PB_T + 2 * FIT
GRIP_OUT_X = GRIP_CAV_X + 2 * WALL
GRIP_OUT_Y = GRIP_CAV_Y + 2 * WALL
GRIP_LEN = GRIP_TOP_ZONE + PB_L + FIT + CAP_PLUG_H   # the cap's plug sits under the bank
GRIP_FLANGE_HALF_X = 36.0
GRIP_FLANGE_HALF_Y = GRIP_OUT_Y / 2 + 6.0
GRIP_SCREW_DX = 24.0
GRIP_SCREW_DY = 13.0
GRIP_CABLE_X = 8.0          # cable hole sits towards the back of the grip
GRIP_CABLE = (24.0, 14.0)
TRIGGER_DOWN = 20.0         # trigger centre below the grip's pivot point (along the grip)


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
    """Box along Z with rounded vertical edges (used for the grip, comfier in the hand)."""
    body = box(-sx / 2 + r, sx / 2 - r, -sy / 2, sy / 2, z0, z1)
    body += box(-sx / 2, sx / 2, -sy / 2 + r, sy / 2 - r, z0, z1)
    for cx in (-sx / 2 + r, sx / 2 - r):
        for cy in (-sy / 2 + r, sy / 2 - r):
            body += cyl_z(r, z0, z1, cx, cy)
    return body


def union(shapes):
    result = shapes[0]
    for s in shapes[1:]:
        result = result + s
    return result


def pi_hole_positions():
    """Pi 4 mounting holes in body coordinates. The holes are at the SD-card end
    of the board, so they sit near the rear (x = PI_X_REAR)."""
    pts = []
    for px in (PI_HOLE_INSET, PI_HOLE_INSET + PI_HOLE_DX):
        for py in (PI_HOLE_INSET, PI_HOLE_INSET + PI_HOLE_DY):
            pts.append((PI_X_REAR - px, PI_Y0 + py))
    return pts


def grip_location():
    """Where the grip's own frame sits in the body: its pivot (top centre) is at
    the underside of the body, and it leans back by GRIP_ANGLE. A negative turn
    about Y moves the bottom of the grip towards +X (back, towards the user)."""
    return Location((GRIP_X, 0, BAY_BOTTOM)) * Rot(0, -GRIP_ANGLE, 0)


# =============================================================================
# PRINTED PARTS (built in assembly position)
# =============================================================================

def make_main_body():
    # --- outside shapes ---
    hood = cyl_x(HOOD_IN / 2 + WALL, HOOD_FRONT, CRADLE_X0 + 0.5)
    cradle = box(CRADLE_X0, CRADLE_X1, -CRADLE_HALF_Y, CRADLE_HALF_Y, -CRADLE_HALF_Z, CRADLE_HALF_Z)
    tube = box(CRADLE_X1 - 0.5, CW_F + 0.5, -TUBE_OUT / 2, TUBE_OUT / 2, TUBE_BOTTOM, TUBE_TOP)
    bay = box(BAY_X0, REAR_IN, -BODY_HALF_Y, BODY_HALF_Y, BAY_BOTTOM, TUBE_BOTTOM + WALL)
    rear = box(CW_F, REAR_IN, -BODY_HALF_Y, BODY_HALF_Y, BAY_BOTTOM, TUBE_TOP)
    body = union([hood, cradle, tube, bay, rear])

    # --- hollow it out ---
    cuts = [
        cyl_x(HOOD_IN / 2, HOOD_FRONT - 1, CRADLE_X0),                     # hood inside
        cyl_x(LENS_AP / 2, CRADLE_X0 - 1, CRADLE_X1 + 1),                   # clear view through the lens
        cyl_x(SLOT_DIA / 2, -SLOT_W / 2, SLOT_W / 2),                        # the lens slot...
        box(-SLOT_W / 2, SLOT_W / 2, -SLOT_DIA / 2, SLOT_DIA / 2, 0, CRADLE_HALF_Z + 1),  # ...open at the top
        box(CRADLE_X1 - 1, CW_F, -TUBE_IN / 2, TUBE_IN / 2, -TUBE_IN / 2, TUBE_IN / 2),   # light tube
        # Pi bay, open on the -Y side (closed later by the side lid) and at the back
        box(BAY_X0 + WALL, REAR_IN + 1, -BODY_HALF_Y - 1, BODY_HALF_Y - WALL, BAY_FLOOR, TUBE_BOTTOM),
        # room behind the camera wall (camera board, LED legs, screen)
        box(CW_R, REAR_IN + 1, -BODY_HALF_Y + WALL, BODY_HALF_Y - WALL, TUBE_BOTTOM - 1, TUBE_TOP - WALL),
    ]
    for c in cuts:
        body = body - c

    # --- things added inside ---
    adds = []
    # Camera posts on the back of the camera wall (one per mounting hole)
    for hy in (-CAM_HOLE_DX / 2, CAM_HOLE_DX / 2):
        for hz in (CAM_HOLE_Z_TOP, CAM_HOLE_Z_BOT):
            adds.append(cyl_x(2.25, CW_R - 0.5, CW_R + CAM_BOSS_H, hy, hz))
    # U-shaped lip around the camera board so it drops into the right place
    # (open at the bottom, where the ribbon cable leaves the board)
    lip_out = box(CW_R - 0.5, CW_R + CAM_BOSS_H + 1.2,
                  -CAM_W / 2 - FIT - 1.2, CAM_W / 2 + FIT + 1.2,
                  CAM_BOTTOM - FIT - 1.2, CAM_TOP + FIT + 1.2)
    lip_in = box(CW_R - 1, CW_R + CAM_BOSS_H + 2,
                 -CAM_W / 2 - FIT, CAM_W / 2 + FIT, CAM_BOTTOM - 5, CAM_TOP + FIT)
    adds.append(lip_out - lip_in)
    # Back-plate screw posts
    for py in (-BP_Y, BP_Y):
        for pz in (BP_Z_TOP, BP_Z_BOT):
            adds.append(cyl_x(4.0, REAR_IN - 12, REAR_IN, py, pz))
    # Side-lid screw blocks (on the open -Y side)
    for lx in LID_X:
        for lz in LID_Z:
            adds.append(box(lx - 4, lx + 4, -BODY_HALF_Y, -BODY_HALF_Y + LID_BLOCK,
                            lz - LID_BLOCK / 2, lz + LID_BLOCK / 2))
    # Pi standoffs
    for (hx, hy) in pi_hole_positions():
        adds.append(cyl_z(3.0, BAY_FLOOR - 0.5, BAY_FLOOR + PI_STANDOFF_H, hx, hy))
    body = union([body] + adds)

    # --- holes ---
    holes = [
        # filter card slot: through the roof, small grooves in the side and bottom walls
        box(FILTER_X - FILTER_T / 2 - 0.2, FILTER_X + FILTER_T / 2 + 0.2,
            -TUBE_IN / 2 - 1, TUBE_IN / 2 + 1, -TUBE_IN / 2 - 1, TUBE_TOP + 1),
        # camera lens window and LED hole in the camera wall
        box(CW_F - 1, CW_R + 1, -CAM_WINDOW / 2, CAM_WINDOW / 2, -CAM_WINDOW / 2, CAM_WINDOW / 2),
        cyl_x(LED_DIA / 2 + 0.15, CW_F - 1, CW_R + 1, 0, LED_ABOVE_AXIS),
        # power cable hole from the grip
        box(GRIP_X + GRIP_CABLE_X - GRIP_CABLE[0] / 2, GRIP_X + GRIP_CABLE_X + GRIP_CABLE[0] / 2,
            -GRIP_CABLE[1] / 2, GRIP_CABLE[1] / 2, BAY_BOTTOM - 1, BAY_FLOOR + 1),
    ]
    for hy in (-CAM_HOLE_DX / 2, CAM_HOLE_DX / 2):
        for hz in (CAM_HOLE_Z_TOP, CAM_HOLE_Z_BOT):
            holes.append(cyl_x(CAM_SCREW_PILOT / 2, CW_R - 4, CW_R + CAM_BOSS_H + 1, hy, hz))
    for py in (-BP_Y, BP_Y):
        for pz in (BP_Z_TOP, BP_Z_BOT):
            holes.append(cyl_x(SCREW_PILOT / 2, REAR_IN - 10, REAR_IN + 1, py, pz))
    for lx in LID_X:
        for lz in LID_Z:
            holes.append(cyl_y(SCREW_PILOT / 2, -BODY_HALF_Y - 1, -BODY_HALF_Y + LID_BLOCK - 1, lx, lz))
    for (hx, hy) in pi_hole_positions():
        holes.append(cyl_z(PI_HOLE_PILOT / 2, BAY_FLOOR, BAY_FLOOR + PI_STANDOFF_H + 1, hx, hy))
    for sx in (-GRIP_SCREW_DX, GRIP_SCREW_DX):
        for sy in (-GRIP_SCREW_DY, GRIP_SCREW_DY):
            holes.append(cyl_z(SCREW_CLEAR / 2, BAY_BOTTOM - 1, BAY_FLOOR + 1, GRIP_X + sx, sy))
    # lens-clamp screw holes in the top of the cradle
    clamp_y = SLOT_DIA / 2 + CRADLE_SIDE_WALL / 2
    for cy in (-clamp_y, clamp_y):
        holes.append(cyl_z(SCREW_PILOT / 2, CRADLE_HALF_Z - 10, CRADLE_HALF_Z + 1, 0, cy))
    for h in holes:
        body = body - h
    return body


def make_lens_clamp():
    """Bar across the top of the cradle. Its tongue presses the lens ring down
    through a felt pad (glue the felt to the tongue). Two M3 screws."""
    top = CRADLE_HALF_Z
    bar = box(CRADLE_X0, CRADLE_X1, -CRADLE_HALF_Y, CRADLE_HALF_Y, top, top + 3.0)
    tongue_bottom = LENS_RING_DIA / 2 + FELT + 0.5      # leaves room for the felt pad
    tongue = box(-SLOT_W / 2 + FIT, SLOT_W / 2 - FIT, -15, 15, tongue_bottom, top + 0.1)
    clamp = bar + tongue
    clamp_y = SLOT_DIA / 2 + CRADLE_SIDE_WALL / 2
    for cy in (-clamp_y, clamp_y):
        clamp = clamp - cyl_z(SCREW_CLEAR / 2, top - 1, top + 4, 0, cy)
    return clamp


def make_back_plate():
    plate = box(REAR_IN, REAR_IN + BACK_T, -BODY_HALF_Y, BODY_HALF_Y, BAY_BOTTOM, TUBE_TOP)
    # screen: window for the display + a shallow pocket on the inside for the board
    plate = plate - box(REAR_IN - 1, REAR_IN + BACK_T + 1,
                        SCR_ACTIVE_DX - SCR_ACTIVE_W / 2 - 0.3, SCR_ACTIVE_DX + SCR_ACTIVE_W / 2 + 0.3,
                        SCR_CZ - SCR_ACTIVE_H / 2 - 0.3, SCR_CZ + SCR_ACTIVE_H / 2 + 0.3)
    plate = plate - box(REAR_IN - 1, REAR_IN + SCR_POCKET,
                        -SCR_W / 2 - FIT, SCR_W / 2 + FIT, SCR_CZ - SCR_H / 2 - FIT, SCR_CZ + SCR_H / 2 + FIT)
    # focus button (thumb)
    plate = plate - cyl_x(BUTTON_HOLE / 2 + 0.15, REAR_IN - 1, REAR_IN + BACK_T + 1, 0, FOCUS_Z)
    # screws into the four corner posts
    for py in (-BP_Y, BP_Y):
        for pz in (BP_Z_TOP, BP_Z_BOT):
            plate = plate - cyl_x(SCREW_CLEAR / 2, REAR_IN - 1, REAR_IN + BACK_T + 1, py, pz)
    return plate


def make_side_lid():
    y_out = -BODY_HALF_Y - WALL
    lid = box(BAY_X0, REAR_IN, y_out, -BODY_HALF_Y, BAY_BOTTOM, TUBE_BOTTOM + WALL)
    for lx in LID_X:
        for lz in LID_Z:
            lid = lid - cyl_y(SCREW_CLEAR / 2, y_out - 1, -BODY_HALF_Y + 1, lx, lz)
    # vent slots: the Pi 4 gets warm
    for i in range(6):
        vx = PI_X_FRONT + 15 + i * 10
        lid = lid - box(vx - 2, vx + 2, y_out - 1, -BODY_HALF_Y + 1,
                        BAY_FLOOR + 6, TUBE_BOTTOM - 6)
    return lid


def make_grip_local():
    """Grip in its own frame: pivot (top centre) at the origin, grip along -Z."""
    outer = rounded_box_z(GRIP_OUT_X, GRIP_OUT_Y, -GRIP_LEN, 12.0, GRIP_CORNER_R)
    cavity = rounded_box_z(GRIP_CAV_X, GRIP_CAV_Y, -GRIP_LEN - 1, 12.0, GRIP_CORNER_R - WALL)
    grip = outer - cavity
    # two ribs that stop the power bank from sliding up into the trigger space
    for sy in (-1, 1):
        y_wall = sy * GRIP_CAV_Y / 2
        grip = grip + box(-8, 8, min(y_wall, y_wall - sy * 2.0), max(y_wall, y_wall - sy * 2.0),
                          -GRIP_TOP_ZONE, -GRIP_TOP_ZONE + 3)
    # trigger (shoot button) through the front face
    grip = grip - cyl_x(BUTTON_HOLE / 2 + 0.15, -GRIP_OUT_X / 2 - 1, -GRIP_CAV_X / 2 + 1, 0, -TRIGGER_DOWN)
    # screw holes for the bottom cap (through the side walls)
    grip = grip - cyl_y(SCREW_CLEAR / 2, -GRIP_OUT_Y / 2 - 1, GRIP_OUT_Y / 2 + 1, 0, -GRIP_LEN + CAP_PLUG_H / 2)
    return grip


def make_grip():
    grip = grip_location() * make_grip_local()
    # cut the leaning grip off flat under the flange, then add the flange
    flange_bottom = BAY_BOTTOM - GRIP_FLANGE_T
    grip = grip - box(GRIP_X - 100, GRIP_X + 100, -50, 50, flange_bottom, BAY_BOTTOM + 50)
    flange = box(GRIP_X - GRIP_FLANGE_HALF_X, GRIP_X + GRIP_FLANGE_HALF_X,
                 -GRIP_FLANGE_HALF_Y, GRIP_FLANGE_HALF_Y, flange_bottom, BAY_BOTTOM)
    grip = grip + flange
    # cable hole up into the bay, and pilot holes for the four screws from inside the bay
    grip = grip - box(GRIP_X + GRIP_CABLE_X - GRIP_CABLE[0] / 2, GRIP_X + GRIP_CABLE_X + GRIP_CABLE[0] / 2,
                      -GRIP_CABLE[1] / 2, GRIP_CABLE[1] / 2, flange_bottom - 1, BAY_BOTTOM + 1)
    for sx in (-GRIP_SCREW_DX, GRIP_SCREW_DX):
        for sy in (-GRIP_SCREW_DY, GRIP_SCREW_DY):
            grip = grip - cyl_z(SCREW_PILOT / 2, flange_bottom - 1, BAY_BOTTOM + 1, GRIP_X + sx, sy)
    return grip


def make_grip_cap_local():
    plate = rounded_box_z(GRIP_OUT_X, GRIP_OUT_Y, -GRIP_LEN - CAP_T, -GRIP_LEN, GRIP_CORNER_R)
    plug = rounded_box_z(GRIP_CAV_X - 2 * FIT, GRIP_CAV_Y - 2 * FIT, -GRIP_LEN - 0.1,
                         -GRIP_LEN + CAP_PLUG_H, GRIP_CORNER_R - WALL - FIT)
    cap = plate + plug
    cap = cap - cyl_y(SCREW_PILOT / 2, -GRIP_CAV_Y / 2 - 1, GRIP_CAV_Y / 2 + 1, 0, -GRIP_LEN + CAP_PLUG_H / 2)
    return cap


def make_grip_cap():
    return grip_location() * make_grip_cap_local()


def make_filter_card():
    """Drops into the slot in front of the camera. Tape one polarizer square over
    each window, the LED one turned 90 degrees to the camera one (crossed), so
    the shiny reflections from the lens surfaces are blocked."""
    y_half = TUBE_IN / 2 + 1 - FIT
    z_bot = -TUBE_IN / 2 - 1 + FIT
    z_top = TUBE_TOP + FILTER_TAB
    card = box(FILTER_X - FILTER_T / 2, FILTER_X + FILTER_T / 2, -y_half, y_half, z_bot, z_top)
    card = card - box(FILTER_X - 1, FILTER_X + 1, -7, 7, -7, 7)                       # camera window
    card = card - box(FILTER_X - 1, FILTER_X + 1, -5, 5, LED_ABOVE_AXIS - 5, LED_ABOVE_AXIS + 5)  # LED window
    # a wider grip tab on top that rests on the tube roof
    card = card + box(FILTER_X - FILTER_T / 2, FILTER_X + FILTER_T / 2, -y_half - 4, y_half + 4,
                      TUBE_TOP + 1, z_top)
    return card


# =============================================================================
# REFERENCE PARTS (not printed: simple stand-ins for the bought parts, so the
# assembly shows what goes where; they are in the assembly STEP for Onshape)
# =============================================================================

def make_reference_parts():
    ref = {}
    # model eye: a tube with its pupil plane at LENS_TO_EYE in front of the lens
    eye = cyl_x(16, -LENS_TO_EYE - 40, -LENS_TO_EYE) - cyl_x(4, -LENS_TO_EYE - 1, -LENS_TO_EYE + 0.5)
    ref["model_eye"] = eye
    # 30 D lens: ring + glass
    ring = cyl_x(LENS_RING_DIA / 2, -LENS_RING_THICK / 2, LENS_RING_THICK / 2) - \
        cyl_x(LENS_RING_DIA / 2 - 3, -LENS_RING_THICK, LENS_RING_THICK)
    ref["lens_30D_ring"] = ring
    ref["lens_30D_glass"] = cyl_x(LENS_RING_DIA / 2 - 3, -4, 4)
    # camera module 3: board + lens block
    board_front = CW_R + CAM_BOSS_H
    ref["camera_board"] = box(board_front, board_front + 1.0, -CAM_W / 2, CAM_W / 2, CAM_BOTTOM, CAM_TOP)
    ref["camera_lens"] = box(CAM_DIST, board_front, -4.25, 4.25, -4.25, 4.25)
    ref["led"] = cyl_x(LED_DIA / 2, CW_F - 3, CW_R + 4, 0, LED_ABOVE_AXIS)
    # Raspberry Pi 4 board + its tallest blocks (USB / Ethernet at the front end)
    pcb_z = BAY_FLOOR + PI_STANDOFF_H
    pi = box(PI_X_FRONT, PI_X_REAR, PI_Y0, PI_Y0 + PI_W, pcb_z, pcb_z + PI_PCB_T)
    pi += box(PI_X_FRONT - 2.5, PI_X_FRONT + 17.5, PI_Y0 + 2, PI_Y0 + 18, pcb_z, pcb_z + 16)   # USB pair
    pi += box(PI_X_FRONT - 2.5, PI_X_FRONT + 17.5, PI_Y0 + 20, PI_Y0 + 36, pcb_z, pcb_z + 16)  # USB pair
    pi += box(PI_X_FRONT - 2.5, PI_X_FRONT + 19, PI_Y0 + 39, PI_Y0 + 54, pcb_z, pcb_z + 13.5)  # Ethernet
    pi += box(PI_X_FRONT + 27, PI_X_REAR - 7, PI_Y0 + PI_W - 6, PI_Y0 + PI_W - 1, pcb_z, pcb_z + 10)  # GPIO
    ref["raspberry_pi_4"] = pi
    # screen module behind the back plate window
    ref["lcd_2inch"] = box(REAR_IN + SCR_POCKET - SCR_THICK, REAR_IN + SCR_POCKET,
                           -SCR_W / 2, SCR_W / 2, SCR_CZ - SCR_H / 2, SCR_CZ + SCR_H / 2)
    ref["focus_button"] = cyl_x(BUTTON_HOLE / 2, REAR_IN - 18, REAR_IN + BACK_T + 4, 0, FOCUS_Z)
    # power bank and trigger, in the grip's frame
    pb_bottom = -GRIP_LEN + CAP_PLUG_H
    pb = rounded_box_z(PB_W, PB_T, pb_bottom, pb_bottom + PB_L, GRIP_CORNER_R - WALL - FIT)
    ref["power_bank"] = grip_location() * pb
    trig = cyl_x(BUTTON_HOLE / 2, -GRIP_OUT_X / 2 - 4, -GRIP_OUT_X / 2 + 16, 0, -TRIGGER_DOWN)
    ref["trigger_button"] = grip_location() * trig
    return ref


# =============================================================================
# EXPORT
# =============================================================================

PRINT_COLOR = (0.30, 0.36, 0.45)
REF_COLORS = {
    "model_eye": (0.85, 0.45, 0.40), "lens_30D_ring": (0.15, 0.15, 0.15),
    "lens_30D_glass": (0.55, 0.80, 0.95), "camera_board": (0.10, 0.50, 0.25),
    "camera_lens": (0.12, 0.12, 0.12), "led": (1.0, 0.95, 0.6),
    "raspberry_pi_4": (0.10, 0.55, 0.25), "lcd_2inch": (0.10, 0.25, 0.60),
    "focus_button": (0.85, 0.20, 0.20), "power_bank": (0.20, 0.20, 0.22),
    "trigger_button": (0.85, 0.20, 0.20),
}
PART_COLORS = {
    "main_body": PRINT_COLOR, "lens_clamp": (0.95, 0.60, 0.15), "back_plate": (0.40, 0.46, 0.55),
    "side_lid": (0.55, 0.60, 0.68), "grip": (0.25, 0.30, 0.38), "grip_cap": (0.95, 0.60, 0.15),
    "filter_card": (0.95, 0.60, 0.15),
}

# How each printed part should lie on the print bed: (rotation x, y, z) in degrees.
PRINT_POSE = {
    "main_body": (-90, 0, 0),     # closed side (+Y) down, open bay side up
    "lens_clamp": (180, 0, 0),    # flat bar on the bed, tongue up
    "back_plate": (0, -90, 0),    # flat, outside face down
    "side_lid": (90, 0, 0),       # flat
    "grip": None,                 # special: printed in its own frame, upside down (flange on the bed)
    "grip_cap": None,             # special: flat
    "filter_card": (0, 90, 0),    # flat
}


def on_bed(shape):
    """Move a shape so it sits on z = 0, centred over x = y = 0."""
    bb = shape.bounding_box()
    return Pos(-(bb.min.X + bb.max.X) / 2, -(bb.min.Y + bb.max.Y) / 2, -bb.min.Z) * shape


def print_pose(name, shape):
    if name == "grip":
        # Un-lean the grip so the flange is flat, then turn it over.
        return on_bed(Rot(180, 0, 0) * shape)
    if name == "grip_cap":
        return on_bed(make_grip_cap_local())
    rx, ry, rz = PRINT_POSE[name]
    return on_bed(Rot(rx, ry, rz) * shape)


def build_all():
    printed = {
        "main_body": make_main_body(),
        "lens_clamp": make_lens_clamp(),
        "back_plate": make_back_plate(),
        "side_lid": make_side_lid(),
        "grip": make_grip(),
        "grip_cap": make_grip_cap(),
        "filter_card": make_filter_card(),
    }
    return printed, make_reference_parts()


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
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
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
        export_stl(flat, str(out / "stl" / f"{name}.stl"), tolerance=0.02, angular_tolerance=0.2)
        export_step(flat, str(out / "step" / f"{name}.step"))

    # Assembly STEP: every part in place, printed parts + stand-ins for the bought parts.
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
    assembly = Compound(label="handheld_case_v0", children=children)
    export_step(assembly, str(out / "handheld_case_assembly.step"))
    # Assembly as separate STLs too (used by the preview renderer)
    (out / "assembly_stl").mkdir(exist_ok=True)
    for name, shape in list(printed.items()) + [("ref_" + k, v) for k, v in ref.items()]:
        export_stl(shape, str(out / "assembly_stl" / f"{name}.stl"), tolerance=0.05, angular_tolerance=0.3)

    text = summary(printed)
    (out / "summary.txt").write_text(text + "\n")
    print(text)
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
