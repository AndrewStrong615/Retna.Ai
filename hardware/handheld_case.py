r"""
Handheld retina camera case, version 2: sculpted body (model eye only, not for people).

Parametric CAD code written with build123d (pip install build123d). Every size is
a named variable in the PARAMETERS section: change a number, run the script
again, and every part follows.

    python hardware/handheld_case.py                 # parts + assembly -> hardware/out/
    python hardware/handheld_case.py --out somewhere
    python hardware/handheld_case.py --params my_case.json   # sizes from the case sizer page

Version 0 was built from boxes, version 1 from a revolved barrel + a rounded box
(both in git history). Version 2 is ONE flowing body: a loft through a row of
cross-sections ("slices") that start as small circles at the eyecup, swell
around the lens, slim down, then grow smoothly into the tall head. Each slice
is a superellipse: shape 2 = a circle, higher = a rounder-cornered square
(the "squircle" of phone icons), so the barrel can be round and the head
roomy for the Pi without a single flat panel or hard edge. On top of that:

  * an angled back face ("visor", tilted up towards your eye) covered by one
    sheet of smoked black acrylic (laser-cut from visor_glass_2mm.dxf): the
    screen shows through it, and when it is off the back is one black glass face;
  * a "halo" ring set into the barrel (translucent plastic), lit from below by
    a short LED strip hidden in a channel under it;
  * hexagon cooling vents in a fading pattern on both sides of the head;
  * premium details: every screw head hidden under a flush plug, a designed
    groove along the seam, a metal-look accent ring behind the eyecup, "AETHERIS"
    inlaid in black on the right side of the head and "30 D" on the lens hatch.

The body is hollowed, then cut down the middle (the plane y = 0) into a left
and a right half, the way most plastic gadgets are made. Each half prints
lying on its flat cut face, so the curved outside needs no supports.

It reuses the bench rig parts: Raspberry Pi 4, Camera Module 3 (standard), one
white 5 mm LED, the borrowed 30 D lens, a USB-C power bank, a 2-inch SPI LCD
(Waveshare-style 58 x 35 mm board), one 12 mm push button (focus, thumb on the
back) and a trigger panel to shoot: set into the grip's front, following its
curve but standing 3.5 mm proud so it shows from the side; press it in with the index finger
and it tips on a hidden pin and clicks a small lever microswitch inside.

Side view (model eye on the left, user on the right):

    model eye  eyecup  lens  halo                 head: camera | Pi 4 | screen
       ( )    (====(  (|)  )=|=============(========[cam]  [Pi]   [LCD]\  <- angled visor
                                                      \                /
                                                       \  grip with   /  <- trigger panel on the front
                                                        \ power bank /

Axes: X = along the optical axis, from the model eye (-X) towards the user
(+X). Y = left/right. Z = up. The centre of the 30 D lens is the origin, so the
optical axis is the line y = 0, z = 0.

Printed parts (each exported lying flat for a slicer):
    shell_left   left half of the body + grip (screw heads go in here)
    shell_right  right half (the screws bite into this half)
    lens_hatch   curved lid over the lens slot; part of the body's outside
    eyecup       soft cup on the nose (black TPU if you can, PLA works); sets the eye distance
    polarizer_ring     camera polarizer: turns on the camera wall, clamped by one M2 screw
    led_polarizer_cap  LED polarizer: pushes onto the LED, keyed by a pin
    visor        the black glass back: 2 mm smoked acrylic, laser-cut (a black print is the stand-in)
    halo         lit ring, trapped in a groove when the halves close (translucent PETG)
    accent_ring  metal-look band behind the eyecup (silver/gunmetal silk PLA), trapped like the halo
    screw_plugs  8 small white plugs that cover the screw heads flush with the surface
    trigger      trigger panel (grip's surface, 3.5 mm proud); tips on a 3 mm pin, clicks a microswitch
    grip_pad_left, grip_pad_right
                 thin black panels set flush into both sides of the grip (black TPU for a soft grip)

Two-tone: the shell halves and screw plugs are printed in white; the lens hatch, grip pads,
trigger, eyecup and both polarizer holders in black (the accent ring in metallic). Every colour is its own part,
so a normal single-colour printer does it with two spools, one after the other.

The borrowed lens is NEVER glued or taped: it sits in a slot lined with felt
(glue the felt to the plastic, not to the lens) and the hatch presses on its
ring only.

Sizes that come from guesses or generic parts are marked "MEASURE".
"""

import argparse
import math
from pathlib import Path

from build123d import (
    Axis,
    Box,
    Color,
    Compound,
    ExportDXF,
    FontStyle,
    Cylinder,
    Edge,
    GeomType,
    Location,
    Plane,
    Polyline,
    Pos,
    RegularPolygon,
    RectangleRounded,
    Rot,
    Solid,
    Text,
    Vector,
    Wire,
    export_step,
    export_stl,
    extrude,
    make_face,
    offset,
    revolve,
)

# =============================================================================
# PARAMETERS (all sizes in millimetres, angles in degrees)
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

# ---- Crossed polarizers (hidden inside, set once) -----------------------------
# The LED's light goes through one polarizer and the camera looks through a
# second one turned 90 degrees to it. Glare (the shine off the lens and the
# model eye's front) keeps the LED's polarization, so the camera's polarizer
# blocks it; light scattered back from the retina print is scrambled, so half
# of it gets through. Both sit on the front face of the camera wall, inside the
# case, like the fixed optics of a real retinal camera (no card, no slot).
#  * LED cap: pushes onto the LED, film disc glued into its front. A small pin
#    on its back drops into a hole in the wall, so it always goes on the same way.
#  * Camera ring: a short tube around the camera lens with a film disc in its
#    front. Its ear has a curved slot: loosen the M2 screw, turn the ring until
#    the glare in the live picture is darkest, tighten. That fine angle is what
#    makes "crossed" work; a few degrees off lets glare through.
POL_RING_OD = 17.6        # camera ring: outside diameter of the tube
POL_RING_BORE = 13.0      # clears the 8.5 mm square lens (12 mm across its corners)
POL_RING_FRONT = 133.5    # x of the ring's front face (the camera lens front is at CAM_DIST)
POL_FILM = 15.0           # camera film disc diameter (cut from the polarizer sheet)
POL_FILM_DEPTH = 0.6      # depth of the seat the film is glued into
POL_RECESS = 1.0          # how deep the ring's back sits into the wall (keeps it centred)
POL_EAR_R = 16.0          # outer radius of the clamp ear (it points down, away from the LED)
POL_EAR_HALF = 40.0       # the ear spans +-40 degrees around straight down
POL_EAR_T = 3.0           # ear thickness along the axis
POL_SLOT_R = 12.5         # radius of the clamp slot (and of the screw hole in the wall)
POL_SLOT_HALF = 25.0      # the ring turns +-25 degrees
POL_SLOT_W = 2.4          # slot width (M2 screw)
LED_CAP_OD = 9.0          # LED cap: outside diameter
LED_CAP_BORE = 5.3        # slides over the 5 mm LED
LED_CAP_LEN = 4.5         # wall face -> front of the cap
LED_CAP_FILM = 7.0        # LED film disc diameter
LED_CAP_AP = 4.4          # light hole in the cap's front, behind the film
LED_CAP_PIN = (1.5, 3.6)  # key pin: diameter, distance above the LED's centre

# ---- Light path inside ------------------------------------------------------
TUBE_IN = 44.0          # inside diameter of the light tube (print black or paint matte black)
HOOD_IN = 46.0          # inside diameter of the nose in front of the lens
TUBE_IN_HEAD_R = 25.0   # outside radius of the light tube where it runs inside the hollow head
NOSE_R = 27.0           # outside radius of the nose the eyecup slides over
NOSE_FRONT = -35.0      # front end of the nose (x)
NOSE_LEN = 9.0          # length of the round nose that the eyecup covers

# ---- The body: slices of the loft -------------------------------------------
# One row per slice: (x, centre height z, half width, half height, shape).
# shape 2 = circle/ellipse; 3-5 = rounder-cornered squares ("squircles").
# The loft runs a smooth surface through all of them, so moving one row
# reshapes the body without making a crease.
BODY_SLICES = [
    (-28.0, 0.0, 26.4, 26.4, 2.0),    # just behind the nose (hidden by the eyecup)
    (-12.0, 0.0, 33.6, 33.6, 2.0),    # swelling around the lens...
    (0.0, 0.0, 34.6, 34.6, 2.0),      # ...widest at the lens centre (the slot needs r >= 31)
    (14.0, 0.0, 33.8, 33.8, 2.0),
    (45.0, 0.0, 30.4, 30.4, 2.2),     # slim waist of the barrel
    (80.0, -3.0, 31.0, 33.0, 2.6),    # starts to grow downwards into the head
    (110.0, -6.5, 33.5, 43.0, 3.6),
    # The head is as small as the upright Pi 4 allows (85 x 56 mm board, its
    # corners at y = +-28, z = -48.5 / +36.5): a squarer cross-section (higher
    # exponent) wraps the board's corners with ~1 mm to spare inside the 3 mm wall.
    (135.0, -6.0, 35.5, 49.0, 5.8),   # head: camera wall around x = 140
    (165.0, -6.0, 35.5, 50.0, 6.0),   # head: Pi 4 standing upright, around x = 153-171
    (188.0, -6.0, 34.0, 48.0, 5.4),   # the screen's board sits around x = 175-190
    (207.0, -6.0, 28.0, 40.0, 3.6),   # tail (the angled visor cuts through here)
]
HEAD_ZC = -6.0          # centre height of the head (the Pi stands centred on it)

# ---- Visor: the angled back face with the screen ----------------------------
VISOR_X = 192.0         # where the visor plane crosses the head's centre line
VISOR_TILT = 14.0       # the back face leans back by this much (screen tilts up towards your eye)
VISOR_ROUND = 3.0       # rounding of the visor's edge
VISOR_PLATE_T = 2.0     # smoked black acrylic ("black glass"), laser-cut, glued into a recess this deep
VISOR_INSET = 3.5       # white rim left around the glass
SCR_ALONG = 18.0        # screen centre, measured up the visor face from its centre
FOCUS_ALONG = -22.0     # focus button, measured the same way (below the screen)

# ---- Halo accent ring -------------------------------------------------------
HALO_X = 30.0           # centre of the ring along the barrel
HALO_W = 6.0            # width of the ring
HALO_DEPTH = 2.0        # depth of its groove
# The halo lights up: a short addressable LED strip (5 mm wide, WS2812B-2020 /
# SK6812-mini type, ~25 LEDs) lies in a channel under the groove's floor and
# shines out through the translucent ring. Its 3 wires run back to the head in
# a channel ON the cut plane (half in each shell half), under the light tube.
HALO_LED_R = 26.0       # radius the strip lies on (LEDs face outwards; 1.6 mm strip stays under the groove floor at ~28)
HALO_LED_W = 5.4        # channel width along the barrel (5 mm strip + room)
HALO_WIRE_D = 3.0       # wire channel diameter (3 thin wires)
HALO_WIRE_Z = -25.0     # wire channel height (below the tube, clear of the lower barrel screw)
HALO_WIRE_END = 116.0   # the channel opens into the hollow head here (x)

# ---- Accent ring behind the eyecup ------------------------------------------
# A thin "metal" band where the black eyecup meets the white body (like the
# chrome ring around a camera lens). It is the body's own skin, ACCENT_T thick,
# set flush into a matching recess and trapped when the halves close. Print it
# in silver/gunmetal "silk" filament, or paint it, or wrap it in aluminium tape.
ACCENT_X = (-25.0, -21.0)   # front and back edge (x)
ACCENT_T = 1.2              # thickness

# ---- Hidden screws ----------------------------------------------------------
# Every screw head on the left side is covered by a flush white plug: its
# outside face is the body's own surface, and a thin stem below it rests on the
# screw head (so it always stops flush). Push it in; a drop of removable glue
# (or none) holds it; lever it out with a pin at its edge to open the case.
PLUG_T = 2.5            # thickness of the plug's cap
PLUG_STEM = 3.2         # stem diameter (rests on the M3 head, 5.5 mm across)
SCREW_HEAD_H = 3.0      # height of an M3 socket head (DIN 912)

# ---- Seam groove ------------------------------------------------------------
# Instead of a plain crack where the halves meet, a deliberate small V-groove
# all round (each half's outside edge at the cut gets a 45-degree chamfer), so
# any tiny mismatch in the print hides in a line that looks designed.
SEAM_CHAMFER = 0.5      # chamfer on each half: the groove is 1 mm wide, 0.5 mm deep

# ---- Engravings -------------------------------------------------------------
LOGO_TEXT = "AETHERIS"
LOGO_SIZE = 9.0         # font size (mm); capitals come out ~6.5 mm tall, the word ~47 mm long
LOGO_AT = (157.0, 21.0)  # (x, z) of the logo's centre on the RIGHT side of the head (above the vents)
LENS_TEXT = "30 D"
LENS_TEXT_SIZE = 5.5
ENGRAVE_DEPTH = 1.0     # logo depth (the lens marking on the hatch is 0.5); the black logo_inlay fills it
FONT = "Arial"          # any installed font; bold

# ---- Hexagon vents (both sides of the head) ---------------------------------
VENT_X0, VENT_X1 = 152.0, 182.0     # the patch the vents fill (x)
VENT_Z0, VENT_Z1 = -36.0, 6.0       # (z)
VENT_PITCH = 7.0                    # centre-to-centre spacing
VENT_R_MAX = 3.0                    # biggest hexagon (front of the patch), corner radius
VENT_R_MIN = 1.4                    # smallest (back of the patch): the "fade"

# ---- Raspberry Pi 4 (stands upright behind the camera) ----------------------
PI_L = 85.0             # board length (goes up/down)
PI_W = 56.0             # board width (goes left/right)
PI_HOLE_INSET = 3.5
PI_HOLE_DX = 58.0       # hole spacing along the board
PI_HOLE_DY = 49.0       # hole spacing across the board (M2.5)
PI_HOLE_PILOT = 2.2
PI_STANDOFF = 10.0      # camera wall -> Pi board (the camera sits in between)
PI_PCB_T = 1.5

# ---- 2-inch SPI LCD (Waveshare-style 240 x 320, ST7789) ---------------------
SCR_W = 58.0
SCR_H = 35.0
SCR_ACTIVE_W = 40.8
SCR_ACTIVE_H = 30.6
SCR_ACTIVE_DY = 0.0     # MEASURE: sideways offset of the picture from the board centre
SCR_THICK = 7.0

# ---- Lens hatch magnets (no screws on the outside) ---------------------------
MAGNET_DIA = 5.0        # 5 x 2 mm neodymium disc magnets: 4 in the hatch, 4 in the body
MAGNET_T = 2.0
MAGNET_X = 6.0          # two per side, at x = -6 and +6

# ---- Buttons ----------------------------------------------------------------
BUTTON_HOLE = 12.0      # 12 mm panel-mount momentary push button (focus)

# ---- USB-C power bank (MEASURE yours) ---------------------------------------
# A slim "stick" bank keeps the grip round and thin, e.g. a 5,000 mAh bank of
# about 107 x 33 x 33 mm (Anker PowerCore 5000 size): ~4 h for a Pi 4 here.
# A 10,000 mAh brick (~92 x 60 x 22) also fits if you widen GRIP_SLICES.
PB_L = 107.0
PB_W = 33.0             # front-to-back in the grip
PB_T = 33.0             # side-to-side in the grip
PB_ROUND = 6.0          # corner radius of the bank's pocket

# ---- Grip -------------------------------------------------------------------
GRIP_X = 160.0          # where the grip's centre line meets the head (x)
GRIP_TOP_Z = -50.0      # top of the grip's own frame (buried in the head)
GRIP_ANGLE = 8.0        # backwards lean, like a pistol grip
GRIP_TOP_ZONE = 30.0    # room above the power bank for the trigger switch and the cable plug
GRIP_BOTTOM_T = 8.0     # thick bottom (holds the lowest screw)
# Grip slices, in the grip's own frame (z runs down the grip, x = front/back):
# (z, half depth front-back, half width, shape, shift backwards). The last
# slice is the foot, which flares out so the camera stands steadily.
GRIP_SLICES = [
    (14.0, 32.0, 28.0, 3.2, 0.0),     # buried in the head: a wide flare
    (-8.0, 25.5, 23.0, 3.3, 0.0),
    (-40.0, 23.0, 21.8, 3.4, -0.5),   # a slight waist for the fingers
    (-91.0, 22.8, 21.6, 3.4, -0.5),
    (-128.0, 23.8, 22.2, 3.3, 0.5),
    (-145.0, 26.5, 23.5, 3.0, 1.5),   # the foot
]
GRIP_FOOT_ROUND = 6.0

# ---- Trigger ----------------------------------------------------------------
# The trigger: a real, sculpted trigger set into the grip's front, with a thin
# even gap all round. Seen from the side it is shaped like a pistol trigger: a
# shallow curved FINGER REST at the top (where the index finger lies, with three
# fine grip grooves across it) that sweeps forward into a LIP at the bottom (a
# finger stop you feel without looking). TRIGGER_PROFILE says how far its front
# stands out of the grip at each height; across, its face is flat, like the
# blade of a real trigger. You press it IN with the index finger. It tips on a pin
# hidden near its lower end (a 3 mm steel pin trapped between the two halves,
# no hole on the outside); a tab on its back then pushes the lever of a small
# microswitch, which clicks (and tells the Pi "shoot"). The switch's own lever
# spring pushes the trigger back out, and a ledge above the tab stops it at rest.
# All (x, z) here are in the grip's own frame (see grip_location): x < 0 is the
# FRONT of the grip (where the finger is), z runs down the grip from its top.
TRIGGER_W = 20.0                   # width of the panel (sideways)
TRIGGER_TOP = -11.5                # top end of the panel, just under the head (room to tip in)
TRIGGER_BOTTOM = -46.0             # bottom end (about two fingers long)
TRIGGER_ROUND = 8.0                # corner radius of the panel's outline (seen from the front)
TRIGGER_GAP = 0.5                  # gap all round between the panel and the grip
# Side profile: (z, how far the trigger's front stands out of the grip there, mm),
# top to bottom. A smooth curve runs through these points: 5 mm at the top, a
# 4 mm finger rest, then forward to a 13.5 mm lip at the bottom.
TRIGGER_PROFILE = [(-11.5, 5.0), (-16.0, 4.0), (-24.0, 4.0), (-31.0, 6.0), (-37.0, 10.0), (-42.0, 13.5),
                   (-46.0, 12.5)]
TRIGGER_GROOVES = [-17.5, -21.0, -24.5]   # z of the grip grooves across the finger rest
TRIGGER_GROOVE_R = 0.6             # groove radius (also its depth)
TRIGGER_EDGE_ROUND = 1.5           # rounding of the trigger's outside edges
TRIGGER_BACK = -19.5               # flat back face of the panel (panel is ~4-6 mm thick)
TRIGGER_PIVOT = (-20.0, -41.0)     # the pin, near the bottom: the TOP moves in most, under the index finger
TRIGGER_PIN = 3.0                  # pin diameter (a 3 mm dowel, or a cut-down M3 screw/rod)
TRIGGER_PIN_DEPTH = 3.5            # how far the pin goes into each wall beside the panel (blind holes)
TRIGGER_TAB = (-8.5, -19.0, -13.0)  # the tab on the panel's back: reaches x, from z to z
# Microswitch: a KW11-size lever switch (about 20 x 10 x 6.4 mm, two M2 holes
# 9.5 mm apart). MEASURE yours. It stands upright just behind the tail, lever
# facing forward, and is screwed sideways to a pad on the right half's wall.
SWITCH_X = (-5.0, 5.0)             # front and back face of the switch body
SWITCH_Z = (-27.0, -7.0)           # top and bottom (it sits above the power bank)
SWITCH_T = 6.4
SWITCH_HOLES = [(2.5, -12.25), (2.5, -21.75)]   # (x, z) of its two M2 holes (MEASURE)

# ---- Grip pads (black, two-tone) --------------------------------------------
# A thin black panel set into each side of the grip, flush with the white
# surface around it, like the rubber grip on a power tool. Each pad is the
# grip's own outside skin (GRIP_PAD_T thick) inside a rounded outline seen from
# the side, so it follows every curve of the grip. The white half has a matching
# shallow recess; two small pegs on the pad's back drop into blind holes to
# place it, and a few drops of glue hold it (it carries no load).
# (x, z) in the grip's own frame, as for the trigger.
GRIP_PAD_X = (-14.0, 16.0)         # front and back edge of the pad (front stays clear of the trigger)
GRIP_PAD_Z = (-22.0, -126.0)       # top (just under the head) and bottom (above the foot screw)
GRIP_PAD_ROUND = 11.0              # corner radius of the outline
GRIP_PAD_T = 1.6                   # thickness (the white wall behind it keeps ~3 mm)
GRIP_PAD_GAP = 0.2                 # gap all round in the recess (a thin dark line, like a moulded part)
GRIP_PAD_PEGS = [(1.0, -45.0), (1.0, -105.0)]   # (x, z) of the 3 mm locating pegs
GRIP_PAD_PEG = 3.0                 # peg diameter; pegs are 1.2 mm long, their holes 1.5 mm deep

JOIN_ROUND = 5.0        # radius that rounds the grip into the body

# ---- Clamshell screws, all running along Y across the cut at y = 0: (x, z) ----
# Head ones sit in gaps between the tube, the camera wall, the Pi and the screen;
# barrel ones in the barrel's thick wall above and below the light tube.
# All screw heads are on the LEFT side; the right side stays clean. (The halo
# ring and the eyecup also clamp the front of the halves together.)
BARREL_SCREWS = [(100.0, 25.0), (96.0, -29.0)]
HEAD_SCREWS = [(124.0, 32.0), (124.0, -39.0), (175.0, 32.0), (176.0, -46.0)]
HEAD_BOSS_R = 4.5
HEAD_CAV_X0 = 112.0     # the hollow head starts here (the barrel is solid in front)

# Every name above is a size you may change, by hand or with --params (see load_params).
PARAMETER_NAMES = sorted(k for k in list(globals()) if k.isupper())

# =============================================================================
# DERIVED SIZES (no need to edit: computed from the parameters by derive())
# =============================================================================


def derive():
    """Compute every size that follows from the parameters. It runs once when the
    file loads, and again after --params changes parameters, so nothing derived
    keeps an old value."""
    global SCR_POCKET, SLOT_DIA, SLOT_W, LENS_AP, SLOT_END_WALL, HATCH_HALF_X, HATCH_MAGNET_Y
    global CAM_WALL_T, CW_R, CW_F, CAM_TOP, CAM_BOTTOM, CAM_HOLE_Z_TOP, CAM_HOLE_Z_BOT
    global PI_TOP, PI_BOTTOM, PI_X, GRIP_CAV_X, GRIP_CAV_Y, GRIP_LEN, GRIP_SCREWS_LOCAL

    # the LCD board's pocket opens into the glass's recess: the LCD sits right
    # behind the glass, no window frame
    SCR_POCKET = WALL - VISOR_PLATE_T - 0.1

    SLOT_DIA = LENS_RING_DIA + 2 * FELT + FIT
    SLOT_W = LENS_RING_THICK + 2 * FELT + FIT
    LENS_AP = LENS_RING_DIA - 2 * LENS_RIM_LIP
    SLOT_END_WALL = 4.0
    HATCH_HALF_X = SLOT_W / 2 + SLOT_END_WALL       # the hatch covers this much of the barrel's length
    # magnets sit in the wall beside the slot, halfway between the slot and a point
    # 0.4 mm inside the barrel's outside at the lens (34.2 mm for the slim v2 barrel)
    lens_r = min(BODY_SLICES, key=lambda row: abs(row[0]))[2]
    HATCH_MAGNET_Y = (SLOT_DIA / 2 + lens_r - 0.4) / 2

    CAM_WALL_T = 3.0
    CW_R = CAM_DIST + CAM_LENS_LEN - CAM_BOSS_H     # back face of the camera wall
    CW_F = CW_R - CAM_WALL_T                        # front face
    CAM_TOP = CAM_LENS_FROM_TOP
    CAM_BOTTOM = CAM_LENS_FROM_TOP - CAM_H
    CAM_HOLE_Z_TOP = CAM_LENS_FROM_TOP - CAM_HOLE_FROM_TOP
    CAM_HOLE_Z_BOT = CAM_HOLE_Z_TOP - CAM_HOLE_DZ

    PI_TOP = HEAD_ZC + PI_L / 2
    PI_BOTTOM = HEAD_ZC - PI_L / 2
    PI_X = CW_R + PI_STANDOFF                       # front face of the Pi board

    GRIP_CAV_X = PB_W + 2 * FIT
    GRIP_CAV_Y = PB_T + 2 * FIT
    GRIP_LEN = GRIP_TOP_ZONE + PB_L + FIT           # top of grip -> top of its thick bottom
    GRIP_SCREWS_LOCAL = [(13.0, -6.0), (0.0, -GRIP_LEN - GRIP_BOTTOM_T / 2)]   # (x, z) in the grip's frame


derive()


def load_params(path):
    """Read sizes from a JSON file (for example one copied from the case sizer
    page) and use them instead of the values written above. Keys are the
    parameter names (WALL, BODY_SLICES, ...); keys starting with "_" are notes
    and are skipped. Lists become tuples where the file above uses tuples.
    Returns the names that changed."""
    import json
    data = json.loads(Path(path).read_text())
    changed = []
    for name, value in data.items():
        if name.startswith("_"):
            continue
        if name not in PARAMETER_NAMES:
            raise SystemExit(f"--params: {name} is not a size in handheld_case.py "
                             f"(derived sizes such as SLOT_DIA follow from the others)")
        old = globals()[name]
        if isinstance(old, (int, float)) and not isinstance(old, bool):
            value = float(value)
        elif isinstance(old, tuple):
            value = tuple(value)
        elif isinstance(old, list) and old and isinstance(old[0], tuple):
            value = [tuple(row) for row in value]
        elif type(old) is not type(value):
            raise SystemExit(f"--params: {name} should be like {old!r}, got {value!r}")
        if value != old:
            changed.append(name)
        globals()[name] = value
    derive()
    return changed


def all_screws():
    """Every clamshell screw as (x, z, frame, head depth, pilot depth). frame is
    None for the body, or the grip's frame for the two grip screws."""
    screws = [(sx, sz, None, 6.0, 12.0) for (sx, sz) in BARREL_SCREWS]
    screws += [(sx, sz, None, 8.0, 14.0) for (sx, sz) in HEAD_SCREWS]
    (g1x, g1z), (g2x, g2z) = GRIP_SCREWS_LOCAL
    screws += [(g1x, g1z, grip_location(), 5.0, 9.0), (g2x, g2z, grip_location(), 6.0, 10.0)]
    return screws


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


def union(shapes):
    result = shapes[0]
    for s in shapes[1:]:
        result = result + s
    return result


def first_solid(shape):
    """The biggest solid of a shape (booleans return a list-like Part)."""
    solids = shape.solids() if hasattr(shape, "solids") else [shape]
    return max(solids, key=lambda s: s.volume)


def splits_cleanly(solid):
    """True if the solid can still be cut into valid left and right halves."""
    for y0, y1 in ((-200, 0), (0, 200)):
        half = solid & box(-400, 400, y0, y1, -400, 400)
        if not half.solids() or not all(h.is_valid for h in half.solids()):
            return False
    return True


def try_fillet(shape, edges, radius, what, must_split=False):
    """Round the edges where two shapes meet. If the CAD kernel cannot (odd
    geometry), keep the sharp joint and say so: the part is still fine.
    must_split: also reject a rounding that breaks the cut into halves."""
    if not edges:
        return shape
    for r in (radius, radius * 0.6, radius * 0.35):     # try smaller if the big one fails
        try:
            result = first_solid(shape).fillet(r, edges)
            if result.is_valid and (not must_split or splits_cleanly(result)):
                if r != radius:
                    print(f"  note: rounded the {what} joint with {r:.1f} mm instead of {radius:.1f} mm")
                return result
        except Exception:
            pass
    print(f"  note: could not round the {what} joint; left it sharp")
    return shape


def checked(shape, what):
    """Say so if a boolean step left an invalid solid (helps when editing sizes)."""
    solid = first_solid(shape)
    if not solid.is_valid:
        print(f"  warning: {what}: the CAD kernel says the result is not valid")
    return solid


def superellipse(a, b, shape, n=72, start=0.0):
    """Points (u, v) on a superellipse |u/a|^shape + |v/b|^shape = 1.
    shape 2 is an ellipse; bigger numbers square it off with round corners.
    `start` (radians) is where the closed curve begins: its seam must not lie
    on the cut plane y = 0, or cutting the halves apart fails."""
    pts = []
    for i in range(n):
        t = start + 2 * math.pi * i / n
        c, s = math.cos(t), math.sin(t)
        pts.append((a * math.copysign(abs(c) ** (2 / shape), c), b * math.copysign(abs(s) ** (2 / shape), s)))
    return pts


def closed_curve(points3d):
    """A smooth closed curve (periodic spline) through 3D points."""
    return Wire([Edge.make_spline([Vector(*p) for p in points3d], periodic=True)])


def body_loft(inset=0.0):
    """The body: a loft through BODY_SLICES. inset > 0 shrinks every slice
    (used for the hollow inside, so the wall is about `inset` thick)."""
    wires = []
    for x, zc, a, b, shape in BODY_SLICES:
        pts = superellipse(a - inset, b - inset, shape)
        wires.append(closed_curve([(x, u, zc + v) for u, v in pts]))
    return Solid.loft(wires)


def visor_frame():
    """A frame on the visor face: its local +X points OUT of the face (back and
    up), local Z runs UP the face, Y stays sideways. A turn of -VISOR_TILT
    about Y does that."""
    return Location((VISOR_X, 0, HEAD_ZC)) * Rot(0, -VISOR_TILT, 0)


def beyond_visor(shift=0.0):
    """Everything behind the visor plane (moved `shift` mm towards the inside)."""
    return visor_frame() * Pos(150 - shift, 0, 0) * Box(300, 400, 400)


def visor_face(shape):
    """The flat face left by the visor cut (its normal points back and up)."""
    t = math.radians(VISOR_TILT)
    normal = Vector(math.cos(t), 0, math.sin(t))
    best = None
    for f in shape.faces():
        if f.geom_type != GeomType.PLANE:
            continue
        if f.normal_at().dot(normal) > 0.999 and (best is None or f.area > best.area):
            best = f
    return best


def grip_location():
    """The grip's own frame: its top centre sits inside the head, and it leans
    back by GRIP_ANGLE (a negative turn about Y moves its bottom to +X)."""
    return Location((GRIP_X, 0, GRIP_TOP_Z)) * Rot(0, -GRIP_ANGLE, 0)


def pi_holes():
    """Pi 4 holes in body coordinates (y, z). The board stands upright: its
    mounting-hole end at the top, the USB/Ethernet end at the bottom."""
    pts = []
    for along in (PI_HOLE_INSET, PI_HOLE_INSET + PI_HOLE_DX):
        for across in (PI_HOLE_INSET, PI_HOLE_INSET + PI_HOLE_DY):
            pts.append((-PI_W / 2 + across, PI_TOP - along))
    return pts


def surface_z(shape, x, top=True):
    """Height of the top (or bottom) of a shape on the centre line at x."""
    bb = (shape & box(x - 0.25, x + 0.25, -0.25, 0.25, -400, 400)).bounding_box()
    return bb.max.Z if top else bb.min.Z


# =============================================================================
# THE OUTSIDE SHAPE
# =============================================================================

def grip_loft(inset=0.0):
    """The grip's loft through GRIP_SLICES, in the grip's OWN frame, shrunk by
    `inset` all round (inset > 0 gives a surface that far inside the skin:
    used for the black grip pads)."""
    wires = []
    for z, a, b, shape, shift in GRIP_SLICES:
        pts = superellipse(a - inset, b - inset, shape, start=math.pi / 2)
        wires.append(closed_curve([(shift + u, v, z) for u, v in pts]))
    return Solid.loft(wires)


def make_grip_outer():
    """A loft through GRIP_SLICES (in the grip's own frame), foot rounded."""
    grip = grip_loft()
    foot = grip.faces().sort_by(Axis.Z)[0]
    grip = try_fillet(grip, foot.edges(), GRIP_FOOT_ROUND, "grip foot")
    return grip_location() * grip


def trigger_prism(x0, x1, grow=0.0):
    """The trigger's outline seen from the front of the grip (a rounded
    rectangle in the grip's y-z plane), pushed along x from x0 to x1, in the
    grip's own frame. grow > 0 makes it bigger all round (for the opening)."""
    w = TRIGGER_W + 2 * grow
    h = TRIGGER_TOP - TRIGGER_BOTTOM + 2 * grow
    zc = (TRIGGER_TOP + TRIGGER_BOTTOM) / 2
    outline = Plane.YZ.offset(x0) * Pos(0, zc) * RectangleRounded(w, h, TRIGGER_ROUND + grow)
    return first_solid(extrude(outline, amount=x1 - x0))


def grip_pad_prism(side, grow=0.0):
    """The grip pad's outline seen from the side (a rounded rectangle in the
    grip's x-z plane), pushed sideways out of the grip on one side only
    (side = -1 left, +1 right), in the grip's own frame. grow > 0 makes it
    bigger all round (for the recess)."""
    x0, x1 = GRIP_PAD_X
    z0, z1 = GRIP_PAD_Z
    w, h = x1 - x0 + 2 * grow, z0 - z1 + 2 * grow
    outline = Plane.XZ * Pos((x0 + x1) / 2, (z0 + z1) / 2) * RectangleRounded(w, h, GRIP_PAD_ROUND + grow)
    slab = first_solid(extrude(outline, amount=60.0, both=True))
    return slab & box(-60, 60, min(0, side * 60), max(0, side * 60), -300, 100)


def grip_pad_pegs(side, radius, length):
    """Short pegs (or their holes) on the pad's back, `length` deep below the
    recess floor: each is a cylinder clipped between two inset copies of the
    grip skin, so it follows the curve."""
    floor = grip_loft(inset=GRIP_PAD_T)
    pegs = [cyl_y(radius, min(0, side * 40), max(0, side * 40), px, pz) for (px, pz) in GRIP_PAD_PEGS]
    return (union(pegs) & floor) - grip_loft(inset=GRIP_PAD_T + length)


def annular_sector(r0, r1, a0, a1, x0, x1, n=48):
    """A ring segment between radii r0 and r1, from angle a0 to a1 (degrees,
    measured in the y-z plane: 0 = +y, 90 = up, 270 = straight down), running
    along the optical axis from x0 to x1."""
    angs = [math.radians(a0 + (a1 - a0) * i / n) for i in range(n + 1)]
    pts = [(x0, r1 * math.cos(a), r1 * math.sin(a)) for a in angs]
    pts += [(x0, r0 * math.cos(a), r0 * math.sin(a)) for a in reversed(angs)]
    face = make_face(Polyline(*pts, close=True))
    return first_solid(extrude(face, amount=x1 - x0, dir=(1, 0, 0)))


def make_body():
    """The body alone: loft + nose, cut by the visor plane, edges rounded."""
    body = body_loft() + cyl_x(NOSE_R, NOSE_FRONT, NOSE_FRONT + NOSE_LEN)
    front = [e for e in body.edges() if e.geom_type == GeomType.CIRCLE and abs(e.center().X - NOSE_FRONT) < 0.01]
    body = try_fillet(body, front, 1.5, "nose rim")
    body = first_solid(body - beyond_visor())
    return try_fillet(body, visor_face(body).edges(), VISOR_ROUND, "visor edge")


def make_outer():
    """The whole outside as one solid. Returns (body, outer): `body` is the
    clean body (the visor plate and halo ring are shaped from it); `outer` has
    the visor recess and the halo groove cut in, plus the grip with its joint
    rounded. (The recess and groove are cut BEFORE the
    grip is added: cut after, the CAD kernel got the recess wrong.)"""
    body = make_body()
    halo_groove = box(HALO_X - HALO_W / 2, HALO_X + HALO_W / 2, -60, 60, -60, 60) \
        - cyl_x(halo_inner_r(body), -500, 500)
    outer = checked(body - visor_plate_solid(body, grow=FIT / 2) - halo_groove, "visor recess + halo groove")
    for part, what in ((make_grip_outer(), "grip"),):
        before = set(outer.edges()) | set(part.edges())
        outer = first_solid(outer + part)
        seam = [e for e in outer.edges() if e not in before]
        # round the joint (in two groups: the CAD kernel copes better)
        for name, edges in ((what + " (front)", [e for e in seam if e.center().X < 120]),
                            (what + " (back)", [e for e in seam if e.center().X >= 120])):
            outer = try_fillet(outer, edges, JOIN_ROUND, name, must_split=True)
    return body, checked(outer, "outside shape")


# =============================================================================
# THE WHOLE SHELL (before it is cut into halves)
# =============================================================================

def make_hex_vents():
    """A patch of hexagons on both sides of the head, big at the front of the
    patch and fading to small at the back. Skips spots near screw posts."""
    prisms = []
    row = 0
    z = VENT_Z0
    while z <= VENT_Z1 + 0.01:
        x = VENT_X0 + (VENT_PITCH / 2 if row % 2 else 0.0)
        while x <= VENT_X1 + 0.01:
            fade = (x - VENT_X0) / (VENT_X1 - VENT_X0)
            r = VENT_R_MAX + (VENT_R_MIN - VENT_R_MAX) * fade
            # round off the patch: hexagons shrink near its top and bottom too
            edge = abs((z - (VENT_Z0 + VENT_Z1) / 2) / ((VENT_Z1 - VENT_Z0) / 2))
            r *= 1.0 - 0.35 * edge ** 2
            clear = all(math.hypot(x - sx, z - sz) > HEAD_BOSS_R + r + 2.0 for sx, sz in HEAD_SCREWS)
            if clear and r > 1.0:
                prism = extrude(RegularPolygon(r, 6), amount=40)     # along +Z, 40 long
                for side in (-1, 1):
                    # turn it to run along Y, starting at |y| = 26 (outside the Pi board)
                    prisms.append(Pos(x, side * 26.0, z) * Rot(-side * 90, 0, 0) * prism)
            x += VENT_PITCH
        z += VENT_PITCH * math.sqrt(3) / 2
        row += 1
    return prisms


def halo_inner_r(outer):
    """Bottom of the halo groove: the body's radius at HALO_X minus the depth."""
    return surface_z(outer, HALO_X) - HALO_DEPTH


def visor_plate_solid(body, grow=0.0):
    """The black plate: the visor face shrunk by VISOR_INSET, VISOR_PLATE_T
    thick into the body. With grow > 0 it is a bit bigger (the recess)."""
    face = visor_face(body)
    inset = offset(face, amount=-VISOR_INSET + grow)
    t = math.radians(VISOR_TILT)
    normal = Vector(math.cos(t), 0, math.sin(t))
    depth = VISOR_PLATE_T + (0.2 if grow else 0.0)
    plate = extrude(inset, amount=depth + (1.0 if grow else 0.0))   # outwards (a recess pokes out a bit)
    return first_solid(Pos(*(normal * -depth)) * plate)


def logo_plane():
    """Where the logo is drawn: outside the right side of the head, reading
    left to right for someone looking at that side (so its x runs towards -X)."""
    return Plane(origin=(LOGO_AT[0], 80, LOGO_AT[1]), x_dir=(-1, 0, 0), z_dir=(0, 1, 0))


def make_logo_inlay(outer):
    """The logo's letters as solid pieces that fill the engraving flush with the
    surface: print them in black and press/glue them in, so the logo reads
    clearly on the white body (or skip this part and rub black paint into the
    engraving instead)."""
    letters = logo_plane() * Text(LOGO_TEXT, font_size=LOGO_SIZE, font=FONT, font_style=FontStyle.BOLD)
    prism = extrude(letters, amount=80, dir=(0, -1, 0))
    inlay = (prism & outer) - body_loft(inset=ENGRAVE_DEPTH)
    return Compound(children=inlay.solids())


def engraving(text, size, plane, depth):
    """Letters to cut `depth` deep into the outside of `target` (a part of the
    body loft): the text drawn on `plane` (placed OUTSIDE the body; its x_dir =
    reading direction, its normal pointing at the reader), pushed 80 mm in
    towards the body, keeping only what lies outside the loft shrunk by `depth`
    (the air above the surface included: a cutting tool that shares no surface
    with the part cuts fast and cleanly)."""
    letters = plane * Text(text, font_size=size, font=FONT, font_style=FontStyle.BOLD)
    prism = extrude(letters, amount=80, dir=-plane.z_dir)
    return prism - body_loft(inset=depth)


def seam_chamfer(half, skin):
    """The designed seam groove: chamfer the edges where a half's cut face
    (y = 0) meets the outside skin, by SEAM_CHAMFER, so the two halves meet in
    a small V-groove. `skin` is the outside surface (the faces of the outside
    shape): an edge counts if its middle lies on it. Edges the CAD kernel
    cannot chamfer (a few sharp corners) are left square and reported.
    (Cutting the groove with a tool shaped like the outline upset the kernel;
    a chamfer of the half's own edges is clean.)"""
    edges = []
    for f in half.faces():
        if f.geom_type != GeomType.PLANE or abs(abs(f.normal_at().Y) - 1) > 1e-6 or abs(f.center().Y) > 1e-3:
            continue                                   # not part of the cut face
        for e in f.edges():
            if skin.distance_to(e.position_at(0.5)) < 0.01 and e not in edges:
                edges.append(e)
    def chamfered(group):
        try:
            result = half.chamfer(SEAM_CHAMFER, None, group)
            return result if result.is_valid else None
        except Exception:
            return None
    result = chamfered(edges)
    if result is None:
        # find the edges that fail on their own and leave those out
        ok = [e for e in edges if chamfered([e]) is not None]
        print(f"  note: seam groove: {len(edges) - len(ok)} of {len(edges)} edges left square")
        result = chamfered(ok)
    if result is None:
        print("  warning: seam groove failed, left out")
        return half
    return result


def make_shell(outer):
    shell = outer

    # ---- hollow it out ----
    head_cav = body_loft(inset=WALL) & box(HEAD_CAV_X0, 400, -100, 100, -200, 200)
    head_cav = head_cav - beyond_visor(shift=WALL)
    grip_cav = grip_location() * rounded_box_z(GRIP_CAV_X, GRIP_CAV_Y, -GRIP_LEN, 40.0, PB_ROUND)
    grip_cav = grip_cav & box(-400, 400, -100, 100, -400, PI_BOTTOM - 2)    # stops below the Pi
    cuts = [
        cyl_x(HOOD_IN / 2, NOSE_FRONT - 1, -HATCH_HALF_X),                     # nose inside
        cyl_x(LENS_AP / 2, -HATCH_HALF_X - 1, HATCH_HALF_X + 1),                # clear view through the lens
        cyl_x(SLOT_DIA / 2, -SLOT_W / 2, SLOT_W / 2),                           # the lens slot...
        box(-SLOT_W / 2, SLOT_W / 2, -SLOT_DIA / 2, SLOT_DIA / 2, 0, 60),       # ...open at the top
        cyl_x(TUBE_IN / 2, HATCH_HALF_X - 1, CW_F),                             # light tube
        head_cav,
        grip_cav,
        # opening through the front of the grip for the trigger panel; 1.5 mm
        # taller at the top, because the panel's top end rises a little as it tips in
        grip_location() * (trigger_prism(-60.0, -14.0, grow=TRIGGER_GAP)
                           + Pos(0, 0, 1.5) * trigger_prism(-60.0, -14.0, grow=TRIGGER_GAP)),
    ]
    for i, c in enumerate(cuts):
        shell = checked(shell - c, f"hollowing step {i}")

    # ---- put back what lives inside the hollow head ----
    # Inside parts reach 1 mm into the wall but stop short of the outside
    # surface (two shapes sharing one curved surface upset the CAD kernel).
    within = body_loft(inset=1.0) - beyond_visor(shift=1.0)
    adds = [
        # the light tube continues inside the head up to the camera wall
        cyl_x(TUBE_IN_HEAD_R, HEAD_CAV_X0 - 1, CW_F) - cyl_x(TUBE_IN / 2, HEAD_CAV_X0 - 2, CW_F + 1),
        # the camera wall: a bulkhead across the head
        box(CW_F, CW_R, -100, 100, PI_BOTTOM - 10, 200) & within,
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
    # clamshell screw posts in the head: they span the full width, are trimmed
    # to the outside shape, and the cut at y = 0 splits each in two
    for (sx, sz) in HEAD_SCREWS:
        adds.append(cyl_y(HEAD_BOSS_R, -60, 60, sx, sz) & within)
    # power-bank stop ribs and a screw post in the top of the grip
    for sy in (-1, 1):
        y_wall = sy * GRIP_CAV_Y / 2
        adds.append(grip_location() * box(-8, 8, min(y_wall, y_wall - sy * 2.0),
                                          max(y_wall, y_wall - sy * 2.0), -GRIP_TOP_ZONE, -GRIP_TOP_ZONE + 3))
    gx, gz = GRIP_SCREWS_LOCAL[0]
    adds.append(grip_location() * cyl_y(HEAD_BOSS_R, -GRIP_CAV_Y / 2 - 1, GRIP_CAV_Y / 2 + 1, gx, gz))
    # trigger: a pad on the RIGHT wall that the microswitch screws onto, and a
    # ledge just above the panel's tab (the rest stop: the switch's lever
    # spring pushes the panel out until the tab touches it: the rest position)
    y_wall = GRIP_CAV_Y / 2 + 1.0
    adds.append(grip_location() * box(SWITCH_X[0], SWITCH_X[1] + 1.0, SWITCH_T / 2 + 0.2, y_wall,
                                      SWITCH_Z[0], SWITCH_Z[1] - 1.0))
    tab_x, tab_z0, tab_z1 = TRIGGER_TAB
    adds.append(grip_location() * box(-12.0, tab_x + 0.4, 0.2, y_wall, tab_z1 + 0.15, tab_z1 + 2.5))
    for i, a in enumerate(adds):
        shell = checked(shell + a, f"inside part {i}")

    # ---- holes ----
    vf = visor_frame()
    holes = [
        # polarizer ring: a round seat for its tube and a sector-shaped seat
        # for its ear (wide enough for the ear to turn), POL_RECESS deep
        cyl_x(POL_RING_OD / 2 + 0.2, CW_F - 1, CW_F + POL_RECESS),
        annular_sector(POL_RING_OD / 2 - 0.5, POL_EAR_R + 0.4, 270 - POL_EAR_HALF - POL_SLOT_HALF - 2,
                       270 + POL_EAR_HALF + POL_SLOT_HALF + 2, CW_F - 1, CW_F + POL_RECESS),
        # its clamp screw (M2 x 4, self-tapping) bites into the wall here
        cyl_x(0.9, CW_F, CW_R + 0.01, 0, -POL_SLOT_R),
        # the LED cap's key pin
        cyl_x(LED_CAP_PIN[0] / 2 + 0.15, CW_F - 1, CW_F + 1.6, 0, LED_ABOVE_AXIS + LED_CAP_PIN[1]),
        # camera window and LED hole
        box(CW_F - 1, CW_R + 1, -CAM_WINDOW / 2, CAM_WINDOW / 2, -CAM_WINDOW / 2, CAM_WINDOW / 2),
        cyl_x(LED_DIA / 2 + 0.15, CW_F - 1, CW_R + 1, 0, LED_ABOVE_AXIS),
        # cable gap in the camera wall (camera ribbon, LED wires) under the tube
        box(CW_F - 1, CW_R + 1, -20, 20, PI_BOTTOM - 2, -TUBE_IN_HEAD_R - 3),
        # screen: window through the visor wall + a shallow pocket on its inside
        vf * box(-WALL - 1, 5, SCR_ACTIVE_DY - SCR_ACTIVE_W / 2 - 0.3, SCR_ACTIVE_DY + SCR_ACTIVE_W / 2 + 0.3,
                 SCR_ALONG - SCR_ACTIVE_H / 2 - 0.3, SCR_ALONG + SCR_ACTIVE_H / 2 + 0.3),
        vf * box(-WALL - 6, -WALL + SCR_POCKET, -SCR_W / 2 - FIT, SCR_W / 2 + FIT,
                 SCR_ALONG - SCR_H / 2 - FIT, SCR_ALONG + SCR_H / 2 + FIT),
        # focus button through the visor
        vf * cyl_x(BUTTON_HOLE / 2 + 0.15, -WALL - 1, 5, 0, FOCUS_ALONG),
    ]
    # blind holes for the trigger's pin in the walls beside the panel (no hole
    # on the outside: the pin is trapped when the halves close)
    px, pz = TRIGGER_PIVOT
    y_in = TRIGGER_W / 2 + TRIGGER_GAP - 0.5
    for sy in (-1, 1):
        y0, y1 = sorted((sy * y_in, sy * (y_in + 0.5 + TRIGGER_PIN_DEPTH)))
        holes.append(grip_location() * cyl_y(TRIGGER_PIN / 2 + 0.05, y0, y1, px, pz))
    # M2 pilot holes for the trigger microswitch, into its pad
    for (hx, hz) in SWITCH_HOLES:
        holes.append(grip_location() * cyl_y(0.9, SWITCH_T / 2 - 0.5, SWITCH_T / 2 + 9.0, hx, hz))
    # recesses for the black grip pads (same skin, a little bigger and deeper)
    # and the blind holes for their pegs
    for sy in (-1, 1):
        holes.append(grip_location() * (grip_pad_prism(sy, grow=GRIP_PAD_GAP)
                                        - grip_loft(inset=GRIP_PAD_T + GRIP_PAD_GAP)))
        holes.append(grip_location() * grip_pad_pegs(sy, GRIP_PAD_PEG / 2 + 0.15, 1.5 + GRIP_PAD_GAP))
    # the lit halo: a channel for the LED strip under the groove's floor, and a
    # wire channel on the cut plane (half in each half) back to the head,
    # joined to the strip's channel by a short slot
    r_floor = halo_inner_r(outer)
    holes.append(cyl_x(r_floor + 0.5, HALO_X - HALO_LED_W / 2, HALO_X + HALO_LED_W / 2)
                 - cyl_x(HALO_LED_R, HALO_X - 5, HALO_X + 5))
    holes.append(cyl_x(HALO_WIRE_D / 2, HALO_X, HALO_WIRE_END, 0, HALO_WIRE_Z))
    holes.append(box(HALO_X - HALO_WIRE_D / 2, HALO_X + HALO_WIRE_D / 2, -HALO_WIRE_D / 2, HALO_WIRE_D / 2,
                     -HALO_LED_R - 0.5, HALO_WIRE_Z))
    # the accent ring's recess: the body's skin, a little wider and deeper than the ring
    holes.append(box(ACCENT_X[0] - 0.15, ACCENT_X[1] + 0.15, -60, 60, -60, 60) - body_loft(inset=ACCENT_T + 0.1))
    # the logo, engraved into the right side of the head
    holes.append(engraving(LOGO_TEXT, LOGO_SIZE, logo_plane(), ENGRAVE_DEPTH))
    holes += make_hex_vents()
    for hy in (-CAM_HOLE_DX / 2, CAM_HOLE_DX / 2):
        for hz in (CAM_HOLE_Z_TOP, CAM_HOLE_Z_BOT):
            holes.append(cyl_x(CAM_SCREW_PILOT / 2, CW_R - 2.5, CW_R + CAM_BOSS_H + 1, hy, hz))
    for (py, pz) in pi_holes():
        holes.append(cyl_x(PI_HOLE_PILOT / 2, PI_X - 8, PI_X + 1, py, pz))
    for i, h in enumerate(holes):
        shell = checked(shell - h, f"hole {i}")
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
    body, outer = make_outer()
    shell = make_shell(outer)

    # ---- lens hatch: the top of the body over the lens ----
    # Cut from the solid OUTSIDE shape, then hollowed by the lens slot's circle,
    # so it is solid all round and holds the ring (through felt) from above.
    hatch_zone = box(-HATCH_HALF_X, HATCH_HALF_X, -60, 60, 0, 60)
    hatch = outer & hatch_zone
    hatch = hatch - cyl_x(SLOT_DIA / 2, -SLOT_W / 2, SLOT_W / 2) - cyl_x(LENS_AP / 2, -HATCH_HALF_X - 1, HATCH_HALF_X + 1)
    shell = shell - hatch_zone
    # magnet pockets facing each other across the joint (glue the magnets in,
    # check the poles attract before the glue sets)
    for sy in (-HATCH_MAGNET_Y, HATCH_MAGNET_Y):
        for sx in (-MAGNET_X, MAGNET_X):
            hatch = hatch - cyl_z(MAGNET_DIA / 2 + 0.1, -1, MAGNET_T + 0.2, sx, sy)
            shell = shell - cyl_z(MAGNET_DIA / 2 + 0.1, -MAGNET_T - 0.2, 1, sx, sy)

    # ---- left / right halves ----
    skin = Compound(children=outer.faces())
    left = seam_chamfer(first_solid(shell & box(-200, 400, -100, 0, -400, 200)), skin)
    right = seam_chamfer(first_solid(shell & box(-200, 400, 0, 100, -400, 200)), skin)
    for (sx, sz, loc, head_depth, pilot_depth) in all_screws():
        cut_l, cut_r = clamshell_screw_holes(sx, sz, loc, head_depth=head_depth, pilot_depth=pilot_depth)
        left = left - cut_l
        right = right - cut_r

    # ---- the black glass back: one flat plate, only the focus button's hole ----
    # (no screen window: the lit screen shows THROUGH the smoked acrylic, and
    # when it is off the whole back is one black glass face: a "dead front")
    vf = visor_frame()
    visor = visor_plate_solid(body)
    visor = visor - vf * cyl_x(BUTTON_HOLE / 2 + 0.15, -5, 5, 0, FOCUS_ALONG)

    # ---- "30 D" engraved into the top of the lens hatch ----
    # Reads the right way round for the person holding the camera (text "up"
    # points at the model eye). Fill it with white paint, wipe the top: done.
    hatch = hatch - engraving(LENS_TEXT, LENS_TEXT_SIZE, Plane(origin=(0, 0, 60), x_dir=(0, 1, 0), z_dir=(0, 0, 1)),
                              0.5)

    # ---- halo ring: the body's own surface between the groove's walls ----
    halo = (body & box(HALO_X - HALO_W / 2 + 0.15, HALO_X + HALO_W / 2 - 0.15, -60, 60, -60, 60)) \
        - cyl_x(halo_inner_r(body) + FIT / 2, -500, 500)

    return {
        "shell_left": first_solid(left),
        "shell_right": first_solid(right),
        "lens_hatch": first_solid(hatch),
        "eyecup": make_eyecup(),
        "polarizer_ring": make_polarizer_ring(),
        "led_polarizer_cap": make_led_cap(),
        "trigger": make_trigger(outer),
        "grip_pad_left": make_grip_pad(-1),
        "grip_pad_right": make_grip_pad(+1),
        "visor": first_solid(visor),
        "halo": first_solid(halo),
        "accent_ring": make_accent_ring(body),
        "screw_plugs": make_screw_plugs(outer),
        "logo_inlay": make_logo_inlay(outer),
    }


def smooth_curve(points, z):
    """A smooth curve through (z, value) points, read at z: piecewise cubic
    with slopes that never overshoot (Fritsch-Carlson), so the trigger's
    outline has no bumps the points do not ask for."""
    pts = sorted(points)
    zs = [p[0] for p in pts]
    vs = [p[1] for p in pts]
    n = len(pts)
    d = [(vs[i + 1] - vs[i]) / (zs[i + 1] - zs[i]) for i in range(n - 1)]     # slope of each piece
    m = [d[0]] + [0.0 if d[i - 1] * d[i] <= 0 else (d[i - 1] + d[i]) / 2 for i in range(1, n - 1)] + [d[-1]]
    for i in range(n - 1):                 # limit the slopes so the curve stays between its points
        if d[i] == 0:
            m[i] = m[i + 1] = 0.0
            continue
        a, b = m[i] / d[i], m[i + 1] / d[i]
        if a * a + b * b > 9:
            t = 3 / math.sqrt(a * a + b * b)
            m[i], m[i + 1] = t * a * d[i], t * b * d[i]
    z = min(max(z, zs[0]), zs[-1])
    i = max(k for k in range(n - 1) if zs[k] <= z) if z < zs[-1] else n - 2
    h = zs[i + 1] - zs[i]
    t = (z - zs[i]) / h
    h00, h10 = 2 * t ** 3 - 3 * t ** 2 + 1, t ** 3 - 2 * t ** 2 + t
    h01, h11 = -2 * t ** 3 + 3 * t ** 2, t ** 3 - t ** 2
    return h00 * vs[i] + h10 * h * m[i] + h01 * vs[i + 1] + h11 * h * m[i + 1]


def grip_front_x(grip_here, z):
    """Where the grip's front surface is (x, on the centre line) at height z,
    in the grip's own frame."""
    return (grip_here & box(-80, 0, -0.25, 0.25, z - 0.25, z + 0.25)).bounding_box().min.X


def trigger_front_x(grip_here, z, skin=None):
    """x of the trigger's front face at height z: the grip surface there, moved
    forwards by the profile's amount."""
    return (grip_front_x(grip_here, z) if skin is None else skin) - smooth_curve(TRIGGER_PROFILE, z)


def make_trigger(outer):
    """The trigger, shaped like a pistol trigger seen from the side: its front
    is a smooth curve TRIGGER_PROFILE out of the grip (a shallow finger rest
    at the top, a lip at the bottom), its back is flat at TRIGGER_BACK, and its
    outline seen from the front is the rounded rectangle of trigger_prism.
    Rounded edges, three grip grooves across the finger rest. Behind it: a hub
    around the pin and the tab that presses the microswitch."""
    g = grip_location()
    grip_here = g.inverse() * outer                      # work in the grip's frame
    # the grip's front surface, measured every 2.5 mm down the trigger's length
    # (read in between by straight lines: the grip is nearly straight here)
    n_skin = int((TRIGGER_TOP - TRIGGER_BOTTOM) / 2.5) + 1
    skin_z = [TRIGGER_TOP - (TRIGGER_TOP - TRIGGER_BOTTOM) * i / (n_skin - 1) for i in range(n_skin)]
    skin_x = [grip_front_x(grip_here, z) for z in skin_z]

    def skin_at(z):
        for i in range(n_skin - 1):
            if skin_z[i + 1] <= z <= skin_z[i]:
                t = (skin_z[i] - z) / (skin_z[i] - skin_z[i + 1])
                return skin_x[i] + t * (skin_x[i + 1] - skin_x[i])
        return skin_x[0] if z > skin_z[0] else skin_x[-1]

    # side profile (in the x-z plane): the curved front from top to bottom,
    # then straight back to the flat back face
    steps = 60
    front = []
    for i in range(steps + 1):
        z = TRIGGER_TOP - (TRIGGER_TOP - TRIGGER_BOTTOM) * i / steps
        front.append((trigger_front_x(grip_here, z, skin_at(z)), 0.0, z))
    pts = front + [(TRIGGER_BACK, 0.0, TRIGGER_BOTTOM), (TRIGGER_BACK, 0.0, TRIGGER_TOP)]
    side = make_face(Polyline(*pts, close=True))
    blade = first_solid(extrude(side, amount=TRIGGER_W, both=True))     # across the grip (y)
    blade = first_solid(blade & trigger_prism(-60.0, TRIGGER_BACK))      # rounded corners seen from the front
    blade = try_fillet(blade, blade.edges(), TRIGGER_EDGE_ROUND, "trigger edge")
    # grip grooves across the finger rest
    for z in TRIGGER_GROOVES:
        x = trigger_front_x(grip_here, z, skin_at(z))
        blade = first_solid(blade - cyl_y(TRIGGER_GROOVE_R, -TRIGGER_W, TRIGGER_W, x, z))
    px, pz = TRIGGER_PIVOT
    hub = cyl_y(3.0, -TRIGGER_W / 2, TRIGGER_W / 2, px, pz) & trigger_prism(-60.0, 0.0) & grip_here
    tab_x, tab_z0, tab_z1 = TRIGGER_TAB
    tab = box(TRIGGER_BACK - 1.0, tab_x, -3.0, 3.0, tab_z0, tab_z1)
    blade = first_solid(blade + hub + tab)
    blade = blade - cyl_y(TRIGGER_PIN / 2 + 0.15, -TRIGGER_W, TRIGGER_W, px, pz)    # turns freely on the pin
    return g * first_solid(blade)


def make_grip_pad(side):
    """One black grip pad: the grip's own skin (GRIP_PAD_T thick) inside the
    pad outline, its outside edge softly rounded, two locating pegs on its back."""
    skin = grip_loft() - grip_loft(inset=GRIP_PAD_T)
    pad = first_solid(skin & grip_pad_prism(side))
    outside = max(pad.faces(), key=lambda f: f.area * abs(f.center().Y))   # the big outer face
    pad = try_fillet(pad, outside.edges(), 0.6, "grip pad edge")
    pad = first_solid(pad + grip_pad_pegs(side, GRIP_PAD_PEG / 2, 1.2))
    return grip_location() * pad


def make_accent_ring(body):
    """The metal-look band behind the eyecup: the body's own skin, ACCENT_T thick."""
    band = (body & box(ACCENT_X[0], ACCENT_X[1], -60, 60, -60, 60)) - body_loft(inset=ACCENT_T)
    return first_solid(band)


def make_screw_plugs(outer):
    """One flush plug per screw head (all on the left side). Each is the
    body's own surface (a PLUG_T thick cap) with a stem that rests on the
    screw head. Returned as one part holding all of them."""
    plugs = []
    for (sx, sz, loc, head_depth, _) in all_screws():
        here = outer if loc is None else loc.inverse() * outer     # work in the screw's frame
        r = SCREW_HEAD / 2 - 0.1
        cap = cyl_y(r, -60, 0, sx, sz) & here
        # keep the outer PLUG_T of it: remove a copy moved PLUG_T inwards (made a
        # bit wider, so the two never share a side wall)
        cap = first_solid(cap - Pos(0, PLUG_T, 0) * (cyl_y(r + 1, -60, 0, sx, sz) & here))
        y_cap = cap.bounding_box().max.Y
        stem = cyl_y(PLUG_STEM / 2, y_cap - 0.5, -(head_depth + SCREW_HEAD_H + 0.1), sx, sz)
        plug = first_solid(cap + stem)
        plugs.append(plug if loc is None else loc * plug)
    return Compound(children=plugs)


def make_eyecup():
    """Revolved cup: a sleeve that pushes onto the nose, flaring to a soft
    rounded rim. Resting its rim against the model eye's face sets the lens
    distance (the rim sits 5 mm short of the model-eye pupil)."""
    x_front = -LENS_TO_EYE + 5.0
    x_back = NOSE_FRONT + NOSE_LEN - 2.5          # stops before the body starts to swell
    r_in = NOSE_R + FIT
    t = 2.4
    outline = [
        (x_back, r_in), (x_back, r_in + t),            # back end of the sleeve
        (NOSE_FRONT - 1, r_in + t + 1.0),
        (x_front + 1.5, 34.0),                         # flare out to the rim
        (x_front, 33.0),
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


def make_polarizer_ring():
    """The camera's polarizer ring: a tube around the camera lens (its back
    end sits in a round seat in the wall, so it stays centred while it turns),
    a seat for the film disc at its front, and an ear pointing down with a
    curved slot for the clamp screw."""
    back = CW_F + POL_RECESS
    ring = cyl_x(POL_RING_OD / 2, POL_RING_FRONT, back)
    ear = annular_sector(POL_RING_OD / 2 - 0.5, POL_EAR_R, 270 - POL_EAR_HALF, 270 + POL_EAR_HALF,
                         back - POL_EAR_T, back)
    ring = first_solid(ring + ear)
    ring = ring - cyl_x(POL_RING_BORE / 2, POL_RING_FRONT - 1, back + 1)                         # the lens looks through
    ring = ring - cyl_x(POL_FILM / 2 + 0.15, POL_RING_FRONT - 1, POL_RING_FRONT + POL_FILM_DEPTH)  # film seat
    # the clamp slot: an arc with round ends
    w = POL_SLOT_W / 2
    slot = annular_sector(POL_SLOT_R - w, POL_SLOT_R + w, 270 - POL_SLOT_HALF, 270 + POL_SLOT_HALF,
                          back - POL_EAR_T - 1, back + 1)
    for a in (270 - POL_SLOT_HALF, 270 + POL_SLOT_HALF):
        slot = slot + cyl_x(w, back - POL_EAR_T - 1, back + 1,
                            POL_SLOT_R * math.cos(math.radians(a)), POL_SLOT_R * math.sin(math.radians(a)))
    ring = ring - slot
    # angle marks on the ear's front every 5 degrees, so a setting can be noted and found again
    for k in range(-4, 5):
        a = math.radians(270 + k * 5)
        tick = 1.6 if k % 2 == 0 else 1.0
        ring = ring - (Pos(back - POL_EAR_T, (POL_EAR_R - tick / 2) * math.cos(a), (POL_EAR_R - tick / 2) * math.sin(a))
                       * Rot(270 + k * 5 - 90, 0, 0) * Box(0.8, 0.5, tick))
    return first_solid(ring)


def make_led_cap():
    """The LED's polarizer cap: a short sleeve over the LED, a film disc glued
    into a seat in its front (light hole behind it), and a key pin on its back."""
    x_back = CW_F
    x_front = CW_F - LED_CAP_LEN
    z = LED_ABOVE_AXIS
    cap = cyl_x(LED_CAP_OD / 2, x_front, x_back, 0, z)
    cap = cap - cyl_x(LED_CAP_BORE / 2, x_front + 1.0, x_back + 1, 0, z)                  # the LED slides in
    cap = cap - cyl_x(LED_CAP_AP / 2, x_front - 1, x_front + 1.5, 0, z)                   # light hole
    cap = cap - cyl_x(LED_CAP_FILM / 2 + 0.15, x_front - 1, x_front + 0.4, 0, z)          # film seat
    d, up = LED_CAP_PIN
    cap = cap + cyl_x(d / 2, x_back - 0.5, x_back + 1.3, 0, z + up)                       # key pin
    # a notch on the front rim, in line with the pin: glue the film with its
    # polarizing direction along this line (mark it on the sheet before cutting)
    cap = cap - box(x_front - 1, x_front + 0.5, -0.4, 0.4, z + LED_CAP_OD / 2 - 0.6, z + LED_CAP_OD / 2 + 1)
    return first_solid(cap)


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
    vf = visor_frame()
    ref["lcd_2inch"] = vf * box(-WALL + SCR_POCKET - SCR_THICK, -WALL + SCR_POCKET - 0.4,
                                -SCR_W / 2, SCR_W / 2, SCR_ALONG - SCR_H / 2, SCR_ALONG + SCR_H / 2)
    ref["lcd_picture"] = vf * box(-WALL + SCR_POCKET - 0.4, -WALL + SCR_POCKET,
                                  SCR_ACTIVE_DY - SCR_ACTIVE_W / 2, SCR_ACTIVE_DY + SCR_ACTIVE_W / 2,
                                  SCR_ALONG - SCR_ACTIVE_H / 2, SCR_ALONG + SCR_ACTIVE_H / 2)
    ref["focus_button"] = vf * cyl_x(BUTTON_HOLE / 2, -20, 1.5, 0, FOCUS_ALONG)
    ref["halo_led_strip"] = cyl_x(HALO_LED_R + 1.6, HALO_X - 2.5, HALO_X + 2.5) - cyl_x(HALO_LED_R, HALO_X - 3, HALO_X + 3)
    pb = rounded_box_z(PB_W, PB_T, -GRIP_LEN, -GRIP_LEN + PB_L, PB_ROUND - 0.3)
    ref["power_bank"] = grip_location() * pb
    # trigger microswitch (body + the room its lever swings in, in front of it)
    sw = box(SWITCH_X[0], SWITCH_X[1], -SWITCH_T / 2, SWITCH_T / 2, SWITCH_Z[0], SWITCH_Z[1])
    sw += box(SWITCH_X[0] - 2.5, SWITCH_X[0], -2.5, 2.5, -22.0, -11.0)
    ref["trigger_switch"] = grip_location() * sw
    return ref


# =============================================================================
# EXPORT
# =============================================================================

WHITE, BLACK, CYAN = (0.94, 0.95, 0.96), (0.08, 0.09, 0.11), (0.25, 0.85, 1.0)
GUNMETAL = (0.42, 0.44, 0.47)
PART_COLORS = {
    "shell_left": WHITE, "shell_right": WHITE, "lens_hatch": BLACK,
    "grip_pad_left": BLACK, "grip_pad_right": BLACK,
    "eyecup": BLACK, "polarizer_ring": BLACK, "led_polarizer_cap": BLACK, "visor": BLACK, "halo": CYAN, "trigger": BLACK,
    "accent_ring": GUNMETAL, "screw_plugs": WHITE, "logo_inlay": BLACK,
}
REF_COLORS = {
    "model_eye": (0.85, 0.45, 0.40), "lens_30D_ring": (0.15, 0.15, 0.15),
    "lens_30D_glass": (0.55, 0.80, 0.95), "camera_board": (0.10, 0.50, 0.25),
    "camera_lens": (0.12, 0.12, 0.12), "led": (1.0, 0.95, 0.6),
    "raspberry_pi_4": (0.10, 0.55, 0.25), "lcd_2inch": (0.15, 0.15, 0.18), "lcd_picture": (0.20, 0.55, 0.95),
    "focus_button": CYAN, "halo_led_strip": (0.95, 0.95, 0.9), "power_bank": (0.20, 0.20, 0.22), "trigger_switch": (0.15, 0.25, 0.70),
}

# How each printed part lies on the bed: rotation (x, y, z) in degrees.
PRINT_POSE = {
    "shell_left": (-90, 0, 0),          # cut face (facing +Y) down
    "shell_right": (90, 0, 0),          # cut face (facing -Y) down
    "lens_hatch": (0, 0, 0),            # its flat cut face (z = 0) is already the bottom
    "eyecup": (0, -90, 0),              # rim down
    "polarizer_ring": (0, 90, 0),       # back face down (tube and ear end flat there)
    "led_polarizer_cap": (0, -90, 0),   # front face down, key pin up
    "visor": (0, 90 + VISOR_TILT, 0),   # outside face down
    "halo": (0, 90, 0),                 # flat ring
    "trigger": (90, 0, 0),              # on its flat side
    "grip_pad_left": (-90, 0, 0),       # outside face up, pegs down (light supports under the curved edges)
    "grip_pad_right": (90, 0, 0),
    "accent_ring": (0, 90, 0),          # wide end down
    "screw_plugs": (90, 0, 0),          # caps down, stems up (laid out in a row, see print_pose)
    "logo_inlay": (-90, 0, 0),          # face down, the letters stay in place as one plate
}


def on_bed(shape):
    """Move a shape so it sits on z = 0, centred over x = y = 0."""
    bb = shape.bounding_box()
    return Pos(-(bb.min.X + bb.max.X) / 2, -(bb.min.Y + bb.max.Y) / 2, -bb.min.Z) * shape


def print_pose(name, shape):
    rx, ry, rz = PRINT_POSE[name]
    if name == "screw_plugs":
        # several small pieces (the screw plugs): turn each, then set them in a row
        row, x = [], 0.0
        for piece in shape.solids():
            p = on_bed(Rot(rx, ry, rz) * piece)
            bb = p.bounding_box()
            row.append(Pos(x - bb.min.X, 0, 0) * p)
            x += bb.size.X + 4.0
        return on_bed(Compound(children=row))
    return on_bed(Rot(rx, ry, rz) * shape)


def build_all():
    return make_parts(), make_reference_parts()


def summary(printed):
    bb = Compound(children=list(printed.values())).bounding_box()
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
    ap = argparse.ArgumentParser(description="Handheld retina camera case v2 (build123d)")
    ap.add_argument("--out", default=str(Path(__file__).parent / "out"))
    ap.add_argument("--params", metavar="JSON",
                    help="sizes to use instead of the ones in this file, e.g. a file copied from the "
                         "case sizer page (keys = parameter names, like WALL or BODY_SLICES)")
    args = ap.parse_args()
    if args.params:
        changed = load_params(args.params)
        print(f"Sizes from {args.params}: {', '.join(changed) if changed else 'all the same as this file'}")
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
    export_step(Compound(label="handheld_case_v2", children=children), str(out / "handheld_case_assembly.step"))
    (out / "assembly_stl").mkdir(exist_ok=True)
    for name, shape in list(printed.items()) + [("ref_" + k, v) for k, v in ref.items()]:
        export_stl(shape, str(out / "assembly_stl" / f"{name}.stl"), tolerance=0.01, angular_tolerance=0.08)

    # the black glass back as a flat outline for a laser cutter (DXF, mm)
    vf = visor_frame()
    glass = vf.inverse() * printed["visor"]                       # now flat, facing +X
    face = max(glass.faces(), key=lambda f: f.area if f.normal_at().X > 0.99 else 0)
    flat = Rot(0, -90, 0) * face                                  # lay it in the XY plane
    dxf = ExportDXF()
    dxf.add_layer("cut")
    dxf.add_shape(flat, layer="cut")
    dxf.write(str(out / "visor_glass_2mm.dxf"))

    text = summary(printed)
    (out / "summary.txt").write_text(text + "\n")
    print(text)
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
