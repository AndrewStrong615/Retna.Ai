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
    2 mm black panel: printed with an opening for the screen, or laser-cut from
    smoked acrylic (visor_glass_2mm.dxf), which the screen shows through;
  * a "halo" ring round the barrel (translucent plastic), lit from below by a
    short LED strip;
  * hexagon cooling vents in a fading pattern on both sides of the head;
  * premium details: every screw head hidden under a flush plug, a designed
    groove along the seam, a metal-look accent ring behind the eyecup, "AETHERIS"
    inlaid in black on the right side of the head and the lens's name on its hatch.
  * a swappable lens front: only this small black snout depends on the lens, so a
    different lens needs no new case. Its distances come from optics.py.

The body is hollowed, then cut down the middle (the plane y = 0) into a left
and a right half, the way most plastic gadgets are made. Each half prints
lying on its flat cut face, so the curved outside needs no supports.

It reuses the bench rig parts: Raspberry Pi 4, Camera Module 3 (standard), one
white 5 mm LED, the hand lens, a USB-C wall supply, a 2-inch SPI LCD
(Waveshare-style 58 x 35 mm board), one 12 mm push button (focus, thumb on the
back) and a trigger panel to shoot: set into the grip's front, following its
curve but standing 3.5 mm proud so it shows from the side; press it in with the index finger
and it tips on a hidden pin and clicks a small lever microswitch inside.

Side view (model eye on the left, user on the right):

    model eye  eyecup  lens  halo                 head: camera | Pi 4 | screen
       ( )    (====(  (|)  )=|=============(========[cam]  [Pi]   [LCD]\  <- angled visor
                                                      \                /
                                                       \  grip with   /  <- trigger panel on the front
                                                        \   empty    /

Axes: X = along the optical axis, from the model eye (-X) towards the user
(+X). Y = left/right. Z = up. x = 0 is 135 mm in front of the camera (where a
30 D lens sits; a 20 D sits at x = -25). The optical axis is the line y = 0, z = 0.

Printed parts (each exported lying flat for a slicer):
    shell_left   left half of the body + grip (screw heads go in here)
    shell_right  right half (the screws bite into this half)
    front_<lens>_snout, _hatch, _eyecup, _accent_ring
                 one set per lens in FRONTS: the snout holds the lens and slides over the body's nose,
                 the hatch closes the lens slot, the eyecup slides to set the eye distance
    mount_plate        loose plate that carries the camera, the optics holder and the Pi
    optics_holder      black block in front of the camera: camera pocket, LED bore, camera's polarizer
    polarizer_dial     the LED's polarizer: turn it until the glare is darkest
    visor        the black back panel, printed, with a screen opening (or laser-cut from smoked acrylic: visor_glass_2mm.dxf)
    halo         lit ring, slides over the body's nose, held by the lens front (translucent PETG)
    screw_plugs  8 small white plugs that cover the screw heads flush with the surface
    trigger      trigger panel (grip's surface, 3.5 mm proud); tips on a 3 mm pin, clicks a microswitch
    grip_pad_left, grip_pad_right
                 thin black panels set flush into both sides of the grip (black TPU for a soft grip)

Two-tone: the shell halves and screw plugs are printed in white; the lens front, grip pads,
trigger and optics holder in black (the accent ring in metallic). Every colour is its own part,
so a normal single-colour printer does it with two spools, one after the other.

The lens is NEVER glued or taped: it sits in a slot lined with felt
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
    Kind,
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

import optics   # hardware/optics.py: where the lens, camera and LED must sit

# =============================================================================
# PARAMETERS (all sizes in millimetres, angles in degrees)
# =============================================================================

# ---- 3D printing ------------------------------------------------------------
WALL = 3.0            # shell wall thickness
FIT = 0.3             # gap added where two things must slide together (FDM)
SCREW_PILOT = 2.5     # hole an M3 screw bites into
SCREW_CLEAR = 3.4     # hole an M3 screw passes through
SCREW_HEAD = 6.2      # counterbore for the M3 screw head (sits below the surface)

# ---- The lens fronts --------------------------------------------------------
# The body (both halves: camera, Pi, screen, grip) is the SAME for every lens. Only the front end changes: a one-piece
# snout that holds the lens and slides over the body's nose (two M3 screws). So a different lens, or a lens whose
# focal length turns out different, costs one small new print instead of a whole new case.
# optics.py turns the focal length into the eye distance (light from the eye's pupil must meet again at the camera).
#   f      focal length, mm (MEASURE: sharpest picture of a far-away window on paper)
#   clear  width of the clear glass (MEASURE)
#   ring   outside diameter and thickness of the lens ring (MEASURE)
#   cam    lens centre -> camera, mm: at least 135 here (the snout needs the room) and f + 100 (the camera's nearest focus)
FRONTS = {
    # the lens to buy for V2 (none on hand yet, 2026-12-30). Ring diameter 48.3 mm and 43 mm glass are the published sizes
    # of the Volk 30D Large; the cheap 30 D lenses do not publish theirs. The ring's THICKNESS is still a guess.
    # Picked 2026-12-31: a low-cost 30 D double aspheric (~$51), measured when it arrives; print this front only after that.
    # A 45 mm condenser lens (f 32 mm, ~$69) has published sizes but one flat side: traced, the outer part of the picture
    # is about 4 times as blurred (~100 instead of ~25 um on the print).
    "30d": {"f": 33.3, "clear": 41.0, "ring": (48.3, 16.0), "cam": 137.87, "text": "30 D"},
    # andrew's 20 D: ring measured 2026-12-29 (1.5 x 0.5 in); focal length and clear glass NOT measured yet
    "20d": {"f": 50.0, "clear": 34.0, "ring": (38.1, 12.7), "cam": 162.87, "text": "20 D"},
    # the same lens if its focal length is really the ~1 inch andrew once measured (then it is a 40 D)
    "25mm": {"f": 25.4, "clear": 34.0, "ring": (38.1, 12.7), "cam": 137.87, "text": "40 D"},
}
FRONT = "30d"           # the front shown in the assembly
FELT = 1.0              # sticky-back felt lining, glued to the PLASTIC
CAM_DIST = 137.87       # x of the camera lens's front face. A lens front puts its lens FRONTS[...]['cam'] in front of this.
                        # (135 until 2027-01-02, with a camera drawn 2.87 mm too tall: the mount plate stays where it was.)
EYE_ADJUST = 6.0        # the eyecup slides up to this far each way (less if the snout is short)

# ---- Raspberry Pi Camera Module 3, standard lens ----------------------------
# Sizes of Raspberry Pi's drawing RP-008153 (its site is blocked here: read from two other projects that quote it), checked
# against andrew's photo of the real one, straightened with its four holes (2027-01-02): lens 14.4 mm below the top edge,
# in the middle sideways, metal housing 10.8 mm square. "Top" = the edge with two corner holes; the ribbon leaves at the
# bottom. Until then the lens sat 9.46 mm below the TOP edge here (that is its distance from the RIBBON edge), the housing was
# 8.5 mm (Camera Module 2's) and the lens 10.5 mm tall: the printed mount plate did not fit.
CAM_W = 25.0
CAM_H = 23.862
CAM_T = 1.12
CAM_HOLE_DX = 21.0
CAM_HOLE_DZ = 12.5
CAM_HOLE_FROM_TOP = 2.0
CAM_LENS_FROM_TOP = 14.4    # lens centre below the board's top edge
CAM_LENS_LEN = 7.63         # board front face -> front of the lens (11.5 overall - 2.75 ribbon socket - 1.12 board)
CAM_HOUSING = 10.8          # the square metal housing round the lens
CAM_FLEX = (13.0, 1.5)      # the sensor's flat cable between the lens and the top edge: width, height off the board (from
                            # the photo, generous); the plate has a shallow pocket for it
CAM_SOCKET = (19.6, 5.71, 2.75)     # ribbon socket on the back, at the bottom edge: width, height, depth
CAM_BOSS_H = 2.0            # posts that keep the board's parts off the wall
CAM_SCREW_PILOT = 1.8       # M2 self-tapping screws

# ---- White LED --------------------------------------------------------------
LED_DIA = 5.0
LED_LEN = 8.7           # tip to the back of its flange
LED_FLANGE = 5.8        # flange diameter
# Camera and LED sit side by side, on either side of the optical axis, because BOTH must be seen through the
# eye's small pupil. At 14 mm apart with the camera centred (the case before 2026-12-29) the LED's light missed a
# 5.5 mm pupil completely. 9.2 mm is as close as the camera's 10.8 mm housing, a 5 mm LED and a 0.8 mm wall allow. See optics.py.
# The LED sits BELOW the camera (since 2027-01-02): there the camera's board ends just past the LED, so its legs can bend away.
CAM_LED_GAP = 9.2       # camera lens centre -> LED centre

# ---- Optics holder: crossed polarizers + LED + camera in one black block -------
# Glare (the shine off the lens and the model eye's front) keeps the LED's polarization; light scattered back from the
# print does not. So: one polarizing film over the LED, another, turned 90 degrees, over the camera.
# The camera's film is glued into the block (it never moves). The LED's film sits in a small round dial in front of the
# LED: turn it until the glare in the live picture is darkest, then fix it with a dot of glue. The wall between the
# two stops the LED shining straight into the camera.
HOLD_FRONT = 132.0      # x of the block's front face
HOLD_Y = 8.0            # half width of the block
HOLD_FLANGE_Y = 13.0    # half width of its foot (two M2 x 6 screws into the mount plate)
HOLD_SCREW_Y = 10.5
CAM_BODY = 11.6         # square pocket for the camera's 10.8 mm housing
CAM_APERTURE = 5.6      # hole the camera looks through
CAM_AF_ROOM = 1.0       # air in front of the lens (it moves when it focuses)
DIAL_R = 5.0            # polarizer dial over the LED
DIAL_T = 1.6
DIAL_FILM = 7.0         # its film disc
DIAL_HOLE = 4.6

# ---- Light path inside ------------------------------------------------------
TUBE_IN = 44.0          # inside diameter of the light tube (print black or paint matte black)
TUBE_IN_HEAD_R = 25.0   # outside radius of the light tube where it runs inside the hollow head
BAFFLES = [40.0, 50.0, 60.0, 70.0, 80.0, 90.0]  # x of shallow light-trap grooves in the tube (stray light dies in them)
BAFFLE_DEPTH = 0.8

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
    (173.0, -6.0, 35.5, 50.0, 6.0),   # head: Pi 4 standing upright with the circuit board on it, x = 153-181
    (196.0, -6.0, 34.0, 48.0, 5.4),   # the screen's board sits around x = 183-198
    (215.0, -6.0, 28.0, 40.0, 3.6),   # tail (the angled visor cuts through here)
]
HEAD_ZC = -6.0          # centre height of the head (the Pi stands centred on it)

# ---- Visor: the angled back face with the screen ----------------------------
VISOR_X = 200.0         # where the visor plane crosses the head's centre line
VISOR_TILT = 14.0       # the back face leans back by this much (screen tilts up towards your eye)
VISOR_ROUND = 3.0       # rounding of the visor's edge
VISOR_PLATE_T = 2.0     # the black back panel (printed, or laser-cut smoked acrylic), glued into a recess this deep
VISOR_INSET = 3.5       # white rim left around the glass
SCR_ALONG = 18.0        # screen centre, measured up the visor face from its centre
FOCUS_ALONG = -22.0     # focus button, measured the same way (below the screen)

# ---- Halo accent ring -------------------------------------------------------
HALO_X = 30.0           # centre of the ring along the barrel
HALO_W = 6.0            # width of the ring
HALO_IN_R = 28.3        # inside radius over the LED strip
# The halo lights up: a short addressable LED strip (5 mm wide, WS2812B-2020 /
# SK6812-mini type, ~25 LEDs) is wrapped round the body's nose and shines out
# through the translucent ring. The ring slides on from the front once the two halves are
# closed, and the lens front holds it there. Its 3 wires run back to the head in
# a channel ON the cut plane (half in each shell half), under the light tube.
HALO_LED_R = 26.0       # radius of the body's nose, where the strip lies (LEDs face outwards)
HALO_LIP = 1.5          # the ring's front edge rides on the nose, which centres it
# ---- Joint between the body and the lens front ---------------------------------
JOINT_LEN = 10.5        # how far the front slides over the nose
JOINT_SCREWS = (225.0, 315.0)   # two M3 x 6 screws from below, one into each half: the front also clamps the halves
HALO_WIRE_D = 3.0       # wire channel diameter (3 thin wires)
HALO_WIRE_Z = -25.0     # wire channel height (below the tube, clear of the lower barrel screw)
HALO_WIRE_END = 116.0   # the channel opens into the hollow head here (x)

# ---- Accent ring behind the eyecup ------------------------------------------
# A thin "metal" band where the black eyecup meets the white body (like the
# chrome ring around a camera lens). It is the body's own skin, ACCENT_T thick,
# set flush against a shoulder; it slides over the nose from the front. Print it
# in silver/gunmetal "silk" filament, or paint it, or wrap it in aluminium tape.
ACCENT_W = 4.0          # width along the axis
ACCENT_T = 1.2              # thickness

# ---- Hidden screws ----------------------------------------------------------
# Every screw head on the left side is covered by a flush white plug: its
# outside face is the body's own surface, and a thin stem below it rests on the
# screw head (so it always stops flush). Push it in; a drop of removable glue
# (or none) holds it; lever it out with a pin at its edge to open the case.
PLUG_T = 2.5            # thickness of the plug's cap
PLUG_STEM = 5.6         # stem diameter (rests on the M3 head, 5.5 mm across); thick, because the plug is printed standing on it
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
LENS_TEXT_SIZE = 5.5
LOGO_FIT = 0.08         # the printed letters are this much slimmer all round than the engraving
ENGRAVE_DEPTH = 1.0     # logo depth (the lens marking on the hatch is 0.5); the black logo_inlay fills it
FONT = "Arial"          # any installed font; bold

# ---- Hexagon vents (both sides of the head) ---------------------------------
VENT_X0, VENT_X1 = 152.0, 190.0     # the patch the vents fill (x)
VENT_Z0, VENT_Z1 = -36.0, 6.0       # (z)
VENT_PITCH = 7.0                    # centre-to-centre spacing
VENT_R_MAX = 3.0                    # biggest hexagon (front of the patch), corner radius
VENT_R_MIN = 1.4                    # smallest (back of the patch): the "fade"

# ---- Body halves in two pieces, for a small printer (--split) ------------------
# Each body half needs ~196 x 241 mm of bed. With --split each is cut once, along the same line on both sides, into an
# upper piece (barrel, screen) and a lower piece (grip, button). The line starts under the head, in front of the trigger,
# and ends on the back face between the screen and the button. Two dovetail keys lock the pieces together (they slide into
# each other sideways, lying on the table), a ledge inside the lower piece gives the glue a wide face, and the glued-on back
# panel bridges the joint at the back. No screw post, screw or opening is cut.
SPLIT = False
SPLIT_X = 126.0             # the cut goes straight up from under the head here...
SPLIT_FROM = (126.0, -48.0) # ...turns here (x, z)...
SPLIT_TO = (201.0, -12.0)   # ...and runs to the back face through this point
SPLIT_KEYS = [154.0, 186.0] # x of the dovetail keys
SPLIT_KEY = (8.0, 11.0, 5.0)    # a key's width at its neck, at its head, and its height
SPLIT_GAP = 0.05            # room for glue and print error on each side of the joint: andrew's printed tests, 0.2 loose, 0.05 fitted better than 0.1
                            # (2027-01-02), and a tighter joint leaves less of a line to fill
SPLIT_LEDGE = (2.0, 5.0, 8.0)   # the ledge's thickness, and how far it reaches below and above the cut
SPLIT_LEDGE_GAP = 0.35      # room between the ledge and the upper piece's wall (that wall is printed on supports: rough)
SPLIT_LEDGE_X = [(121.5, 137.5), (146.5, 190.0)]   # it leaves room for the mount plate's groove and the back wall

# ---- Raspberry Pi 4 (stands upright behind the camera) ----------------------
PI_L = 85.0             # board length (goes up/down)
PI_W = 56.0             # board width (goes left/right)
PI_HOLE_INSET = 3.5
PI_HOLE_DX = 58.0       # hole spacing along the board
PI_HOLE_DY = 49.0       # hole spacing across the board (M2.5)
PI_HOLE_PILOT = 2.2
PI_STANDOFF = 10.0      # camera wall -> Pi board (the camera sits in between)
PI_PCB_T = 1.5
# our circuit board (hardware/pcb, 65 x 56 mm) plugged onto the Pi's pins
BOARD_L = 65.0
BOARD_SPACER = 11.0     # Pi board -> circuit board
BOARD_T = 1.6
BOARD_PLUGS = 13.0      # tallest plug on it, with its wires bent over (MEASURE)

# ---- Mount plate -------------------------------------------------------------
# Camera, optics holder and Pi are all screwed to ONE loose plate on the desk, where every screw can be reached. The plate
# then drops into a groove in the right half and is trapped when the left half closes (before 2026-12-30 it was part of the
# two halves, and the Pi's screws could not be reached).
PLATE_GAP = 0.2         # play on each side of the plate in its groove
PLATE_RIB = 2.0         # thickness of the ribs that make the groove

# ---- Power -------------------------------------------------------------------
# "cord": a wall power supply (5 V, 3 A, USB-C) plugs straight into the Pi through an opening in the LEFT side.
# "bank": a USB-C power bank in the grip (PB_* below). NOTE: with "bank" its plug does not fit under the trigger switch yet.
POWER = "cord"
USB_FROM_TOP = 11.2     # the Pi 4's USB-C port: its middle, below the board's top end
USB_UP = 1.6            # ...and above the board's surface
USB_OPENING = (14.5, 9.5)   # opening for the plug's plastic body, up/down x front/back (MEASURE; the standard allows 12.35 x 6.5)

# ---- 2-inch SPI LCD (Waveshare-style 240 x 320, ST7789) ---------------------
SCR_W = 58.0
SCR_H = 35.0
SCR_ACTIVE_W = 40.8
SCR_ACTIVE_H = 30.6
SCR_ACTIVE_DY = 0.0     # MEASURE: sideways offset of the picture from the board centre
SCR_THICK = 7.0
SCR_OPEN = (45.5, 33.0)     # the printed panel's opening. andrew's ruler, 2026-12-31: the screen is 1.75 x 1.25 in (44.5 x 31.8 mm),
                            # which is more than the 40.8 x 30.6 mm picture of a 2-inch LCD: probably the black glass border too.
                            # This shows all of it, and lets the picture sit up to 2.3 mm off the board's middle, sideways
SCR_OPEN_BEVEL = 1.2    # its edge slopes outwards over this depth, so the panel hides nothing when seen from an angle

# ---- Lens hatch magnets (no screws on the outside) ---------------------------
MAGNET_DIA = 5.0        # 5 x 2 mm neodymium disc magnets: 4 in the hatch, 4 in the body
MAGNET_T = 2.0
MAGNET_X = 6.0          # two per side, at x = -6 and +6

# ---- Buttons ----------------------------------------------------------------
BUTTON_HOLE = 12.0      # 12 mm panel-mount momentary push button (focus, PBS-33B type): its hole in the shell (MEASURE)
PANEL_BUTTON_HOLE = 16.0    # the hole round it in the back panel. A raised ring of the shell fills it, as high as the panel, so
                            # the button clamps solid shell (3 mm, the most this button takes) and never squeezes the panel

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
PAD_FOOT = 0.2                     # shaved off the pad's outside where it lies on the print bed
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
HEAD_SCREWS = [(124.0, 32.0), (124.0, -39.0), (183.0, 32.0), (184.0, -46.0)]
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
    global SCR_POCKET, CAM_Z, LED_Z, JOIN_X, NOSE_TIP, BOARD_X
    global CAM_WALL_T, CW_R, CW_F, CAM_TOP, CAM_BOTTOM, CAM_HOLE_Z_TOP, CAM_HOLE_Z_BOT
    global USB_X, USB_Z, PI_TOP, PI_BOTTOM, PI_X, GRIP_CAV_X, GRIP_CAV_Y, GRIP_LEN, GRIP_SCREWS_LOCAL

    # the LCD board's pocket opens into the glass's recess: the LCD sits right
    # behind the glass, no window frame
    SCR_POCKET = WALL - VISOR_PLATE_T - 0.1

    cam_off, led_off = optics.split(CAM_LED_GAP, LED_DIA)
    CAM_Z, LED_Z = cam_off, -led_off                # the camera just above the optical axis, the LED just below
    JOIN_X = HALO_X - HALO_W / 2 - HALO_LIP         # back face of the lens front
    NOSE_TIP = JOIN_X - JOINT_LEN                   # front end of the body's nose

    CAM_WALL_T = 3.0
    CW_R = CAM_DIST + CAM_LENS_LEN - CAM_BOSS_H     # back face of the camera wall
    CW_F = CW_R - CAM_WALL_T                        # front face
    CAM_TOP = CAM_Z + CAM_LENS_FROM_TOP
    CAM_BOTTOM = CAM_TOP - CAM_H
    CAM_HOLE_Z_TOP = CAM_TOP - CAM_HOLE_FROM_TOP
    CAM_HOLE_Z_BOT = CAM_HOLE_Z_TOP - CAM_HOLE_DZ

    PI_TOP = HEAD_ZC + PI_L / 2
    PI_BOTTOM = HEAD_ZC - PI_L / 2
    PI_X = CW_R + PI_STANDOFF                       # front face of the Pi board
    BOARD_X = PI_X + PI_PCB_T + BOARD_SPACER        # front face of our circuit board

    USB_X, USB_Z = PI_X + PI_PCB_T + USB_UP, PI_TOP - USB_FROM_TOP

    GRIP_CAV_X = PB_W + 2 * FIT
    GRIP_CAV_Y = PB_T + 2 * FIT
    GRIP_LEN = GRIP_TOP_ZONE + PB_L + FIT           # top of grip -> top of its thick bottom
    GRIP_SCREWS_LOCAL = [(13.0, -6.0), (0.0, -GRIP_LEN - GRIP_BOTTOM_T / 2)]   # (x, z) in the grip's frame


derive()


class Front:
    """Every size of one lens front, worked out from its lens (see FRONTS). All x values are in the body's frame."""

    def __init__(self, name):
        lens = FRONTS[name]
        self.name, self.text = name, lens["text"]
        self.f, self.clear, self.cam = lens["f"], lens["clear"], lens["cam"]
        spot = optics.place(self.f, self.cam)
        if not spot["ok"]:
            raise SystemExit(f"front {name}: the floating image is {spot['focus']:.0f} mm from the camera, which "
                             f"cannot focus nearer than {optics.CAM_NEAR:.0f} mm: make 'cam' at least {self.f + 100:.0f}")
        self.eye = spot["a"]                                  # lens centre -> eye pupil
        self.x = CAM_DIST - self.cam                          # where the lens's centre is
        ring_d, ring_t = lens["ring"]
        self.ring_d, self.ring_t = ring_d, ring_t
        self.slot_r = (ring_d + 2 * FELT + FIT) / 2
        self.slot_w = ring_t + 2 * FELT + FIT
        self.half = self.slot_w / 2 + 4.0                     # the hatch covers this much on each side of the lens
        self.r = self.slot_r + 7.45                           # outside radius at the lens: slot + magnets + walls
        self.magnet_y = (self.slot_r + self.r - 0.4) / 2
        if self.x + self.half > NOSE_TIP - 1:
            raise SystemExit(f"front {name}: the lens slot runs into the body; make 'cam' at least "
                             f"{CAM_DIST - NOSE_TIP + 1 + self.half:.0f}")
        self.nose_r = min(27.0, self.r - 6.0)
        self.hood_r = self.nose_r - 4.0
        self.rim = self.x - self.eye + 5.0                    # eyecup rim: 5 mm short of the pupil
        # the snout starts to swell here; a strong lens sits so close to the eye that the swell must be short
        front_of_slot = self.x - self.half
        self.swell = max(front_of_slot - 10.0, min(front_of_slot - 2.5, self.rim + 11.5))
        room = self.swell - self.rim
        self.adjust = max(0.0, min(EYE_ADJUST, (room - 11.5) / 2))
        self.nose_x = self.rim + self.adjust + 2.5            # front end of the snout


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
        if name in ("LENS_RING_DIA", "LENS_RING_THICK"):      # the case sizer page speaks of one lens: the 30 D
            ring = list(FRONTS["30d"]["ring"])
            ring[name == "LENS_RING_THICK"] = float(value)
            if tuple(ring) != FRONTS["30d"]["ring"]:
                changed.append(name)
            FRONTS["30d"]["ring"] = tuple(ring)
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


def slot_y(w, h, y0, y1, x, z):
    """A rounded slot along Y: w wide (x), h tall (z), round top and bottom."""
    d = (h - w) / 2
    return box(x - w / 2, x + w / 2, y0, y1, z - d, z + d) + cyl_y(w / 2, y0, y1, x, z - d) + cyl_y(w / 2, y0, y1, x, z + d)


def cyl_x(radius, x0, x1, y=0.0, z=0.0):
    """Cylinder lying along X (a Cylinder is built along Z, so turn it 90 degrees about Y)."""
    return Pos((x0 + x1) / 2, y, z) * Rot(0, 90, 0) * Cylinder(radius, x1 - x0)


def cone_x(r0, r1, x0, x1):
    """Cone along X: radius r0 at x0, r1 at x1. Its seam points sideways, off the cut plane y = 0: on it, the left half
    came out with a hole in its surface."""
    return revolve(make_face(Polyline((x0, 0, 0), (x0, r0, 0), (x1, r1, 0), (x1, 0, 0), close=True)), axis=Axis.X)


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


def body_radius(x):
    """Half height of the body's skin at x (above the axis), read off a thin slice of the loft."""
    return surface_z(body_loft(), x)


def make_body():
    """The body alone: loft behind the lens front, cut by the visor plane, edges rounded."""
    body = first_solid(body_loft() & box(JOIN_X, 400, -200, 200, -200, 200))
    body = first_solid(body - beyond_visor())
    return try_fillet(body, visor_face(body).edges(), VISOR_ROUND, "visor edge")


def make_outer():
    """The whole outside as one solid. Returns (body, outer): `body` is the
    clean body (the visor plate and halo ring are shaped from it); `outer` has
    the visor recess cut in and the nose added, plus the grip with its joint
    rounded. (The recess is cut BEFORE the
    grip is added: cut after, the CAD kernel got the recess wrong.)"""
    body = make_body()
    ring_space = box(JOIN_X - 1, HALO_X + HALO_W / 2, -60, 60, -60, 60)
    outer = checked(body - visor_plate_solid(body, grow=FIT / 2) - ring_space, "visor recess")
    # the nose: a plain tube that carries the LED strip, the halo ring and the lens front
    outer = checked(outer + cyl_x(HALO_LED_R, NOSE_TIP, HALO_X + HALO_W / 2 + 1), "nose")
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
            if SPLIT:                                   # and near the joint of a split body
                clear = clear and split_line_distance(x, z) > r + 2.2
            if clear and r > 1.0:
                prism = extrude(RegularPolygon(r, 6), amount=40)     # along +Z, 40 long
                for side in (-1, 1):
                    # turn it to run along Y, starting at |y| = 26 (outside the Pi board)
                    prisms.append(Pos(x, side * 26.0, z) * Rot(-side * 90, 0, 0) * prism)
            x += VENT_PITCH
        z += VENT_PITCH * math.sqrt(3) / 2
        row += 1
    return prisms


def visor_plate_solid(body, grow=0.0):
    """The black plate: the visor face shrunk by VISOR_INSET, VISOR_PLATE_T
    thick into the body. With grow > 0 it is a bit bigger (the recess)."""
    face = visor_face(body)
    t = math.radians(VISOR_TILT)
    normal = Vector(math.cos(t), 0, math.sin(t))
    # Move the outline inwards point by point and draw a smooth curve through it. (The CAD
    # kernel's own offset fails on this curve for some sizes.) The first point lies off y = 0.
    edge = face.outer_wire()
    centre, pts = face.center(), []
    for i in range(96):
        u = (i + 0.5) / 96
        q, along = edge.position_at(u), edge.tangent_at(u)
        inwards = normal.cross(along).normalized()
        if inwards.dot(centre - q) < 0:
            inwards = inwards * -1
        pts.append(q + inwards * (VISOR_INSET - grow))
    inset = make_face(closed_curve([(q.X, q.Y, q.Z) for q in pts]))
    if inset.faces()[0].normal_at().dot(normal) < 0:
        inset = -inset.faces()[0]
    depth = VISOR_PLATE_T + (0.2 if grow else 0.0)
    plate = extrude(inset, amount=depth + (1.0 if grow else 0.0), dir=tuple(normal))   # outwards (a recess pokes out a bit)
    return first_solid(Pos(*(normal * -depth)) * plate)


def make_back_panel(body, screen_opening):
    """The black back panel. Printed plastic hides the screen, so that version needs an opening. Smoked acrylic
    (screen_opening=False) needs none: the lit screen shows through it."""
    vf = visor_frame()
    panel = visor_plate_solid(body) - vf * cyl_x(PANEL_BUTTON_HOLE / 2, -5, 5, 0, FOCUS_ALONG)
    if screen_opening:
        w, h = SCR_OPEN
        at = vf * Pos(0, SCR_ACTIVE_DY, SCR_ALONG)
        panel = panel - at * Box(20, w, h)
        rims = [Wire.make_polygon([(x, sy * (w / 2 + g), sz * (h / 2 + g)) for sy, sz in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
                for x, g in ((-SCR_OPEN_BEVEL, 0.0), (0.1, SCR_OPEN_BEVEL + 0.1))]
        panel = panel - at * Solid.loft(rims)
    return first_solid(panel)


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
        cyl_x(TUBE_IN / 2, NOSE_TIP - 1, CW_F),                                 # light tube
        cone_x(TUBE_IN / 2 + 1.5, TUBE_IN / 2, NOSE_TIP - 0.5, NOSE_TIP + 8),  # opens towards the lens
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
        # the light tube continues inside the head up to the mount plate
        cyl_x(TUBE_IN_HEAD_R, HEAD_CAV_X0 - 1, CW_F - PLATE_GAP) - cyl_x(TUBE_IN / 2, HEAD_CAV_X0 - 2, CW_F + 1),
    ]
    # two ribs round the inside of the head: the groove that holds the mount plate
    middle = body_loft(inset=WALL + PLATE_RIB)
    for x0, x1 in ((CW_F - PLATE_GAP - PLATE_RIB, CW_F - PLATE_GAP), (CW_R + PLATE_GAP, CW_R + PLATE_GAP + PLATE_RIB)):
        adds.append((box(x0, x1, -100, 100, PI_BOTTOM + 2, 200) & within) - middle)
    # clamshell screw posts in the head: they span the full width, are trimmed
    # to the outside shape, and the cut at y = 0 splits each in two
    for (sx, sz) in HEAD_SCREWS:
        adds.append(cyl_y(HEAD_BOSS_R, -60, 60, sx, sz) & within)
    # power-bank stop ribs and a screw post in the top of the grip
    for sy in (-1, 1) if POWER == "bank" else ():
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
    # the raised ring the focus button clamps onto, standing in the back panel's hole
    adds.append(visor_frame() * cyl_x(PANEL_BUTTON_HOLE / 2 - 0.2, -WALL + 0.2, 0, 0, FOCUS_ALONG))
    for i, a in enumerate(adds):
        shell = checked(shell + a, f"inside part {i}")

    # ---- holes ----
    vf = visor_frame()
    holes = [
        # opening for the power cord's plug: straight into the Pi from the left side
        slot_y(USB_OPENING[1], USB_OPENING[0], -60.0, -PI_W / 2 - 1.0, USB_X, USB_Z),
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
    # the halo strip's wires: a channel on the cut plane (half in each half) back to the head
    holes.append(cyl_x(HALO_WIRE_D / 2, HALO_X, HALO_WIRE_END, 0, HALO_WIRE_Z))
    # light-trap grooves in the tube
    holes.append(union([cyl_x(TUBE_IN / 2 + BAFFLE_DEPTH, x, x + 2.0) - cyl_x(TUBE_IN / 2 - 1, x - 1, x + 3)
                        for x in BAFFLES]))
    # the lens front's two screws bite into the nose
    for a in JOINT_SCREWS:
        holes.append(Rot(a - 90, 0, 0) * cyl_z(SCREW_PILOT / 2, TUBE_IN / 2 - 1, HALO_LED_R + 1, NOSE_TIP + 5))
    # the logo, engraved into the right side of the head
    holes.append(engraving(LOGO_TEXT, LOGO_SIZE, logo_plane(), ENGRAVE_DEPTH))
    holes += make_hex_vents()
    for i, h in enumerate(holes):
        shell = checked(shell - h, f"hole {i}")
    return shell


def make_mount_plate():
    """The loose plate across the head that carries the camera (behind), the optics holder (in front) and the Pi (on posts)."""
    plate = box(CW_F, CW_R, -100, 100, PI_BOTTOM - 3, 200) & body_loft(inset=WALL + FIT)
    lip_out = box(CW_R - 0.5, CW_R + CAM_BOSS_H + 1.2, -CAM_W / 2 - FIT - 1.2, CAM_W / 2 + FIT + 1.2,
                  CAM_BOTTOM - FIT - 1.2, CAM_TOP + FIT + 1.2)
    lip_in = box(CW_R - 1, CW_R + CAM_BOSS_H + 2, -CAM_W / 2 - FIT, CAM_W / 2 + FIT, CAM_BOTTOM - 5, CAM_TOP + FIT)
    plate = plate + (lip_out - lip_in)                       # a U-shaped lip puts the camera board in the right place
    cam_holes = [(hy, hz) for hy in (-CAM_HOLE_DX / 2, CAM_HOLE_DX / 2) for hz in (CAM_HOLE_Z_TOP, CAM_HOLE_Z_BOT)]
    for hy, hz in cam_holes:
        plate = plate + cyl_x(2.25, CW_R - 0.5, CW_R + CAM_BOSS_H, hy, hz)
    for py, pz in pi_holes():
        plate = plate + cyl_x(3.0, CW_R - 0.5, PI_X, py, pz)
    # window for the camera's housing and, just below it, the LED (its legs bend down behind the plate)
    plate = plate - box(CW_F - 1, CW_R + 1, -CAM_BODY / 2 - 0.3, CAM_BODY / 2 + 0.3,
                        LED_Z - LED_FLANGE / 2 - 2.5, CAM_Z + CAM_BODY / 2 + 0.3)
    flex_w, flex_h = CAM_FLEX                                # a shallow pocket for the sensor's flat cable
    plate = plate - box(CW_R - 1.2, CW_R + 0.01, -flex_w / 2 - 0.5, flex_w / 2 + 0.5, CAM_Z, CAM_TOP + FIT)
    zs = (CAM_HOLE_Z_TOP + CAM_HOLE_Z_BOT) / 2
    for sy in (-HOLD_SCREW_Y, HOLD_SCREW_Y):                 # the optics holder's two M2 screws
        plate = plate - cyl_x(CAM_SCREW_PILOT / 2, CW_F - 1, CW_R + 0.01, sy, zs)
    # gap for wires, under the light tube
    plate = plate - box(CW_F - 1, CW_R + 1, -20, 20, PI_BOTTOM + 4, -TUBE_IN_HEAD_R - 3)
    for hy, hz in cam_holes:
        plate = plate - cyl_x(CAM_SCREW_PILOT / 2, CW_R - 2.5, CW_R + CAM_BOSS_H + 1, hy, hz)
    for py, pz in pi_holes():
        plate = plate - cyl_x(PI_HOLE_PILOT / 2, PI_X - 8, PI_X + 1, py, pz)
    return first_solid(plate)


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


def split_outline(keys=True):
    """Corner points (x, z) of the region that belongs to the lower piece."""
    (x0, z0), (x1, z1) = SPLIT_FROM, SPLIT_TO
    length = math.hypot(x1 - x0, z1 - z0)
    ux, uz = (x1 - x0) / length, (z1 - z0) / length          # along the cut; (-uz, ux) points up, out of the lower piece
    points = [(SPLIT_X, -300.0), (x0, z0)]
    neck, head, tall = SPLIT_KEY
    for kx in SPLIT_KEYS if keys else ():
        s = (kx - x0) / ux
        for along, up in ((s - neck / 2, 0), (s - head / 2, tall), (s + head / 2, tall), (s + neck / 2, 0)):
            points.append((x0 + along * ux - up * uz, z0 + along * uz + up * ux))
    return points + [(x1 + 60 * ux, z1 + 60 * uz), (x1 + 60 * ux, -300.0)]


def split_line_distance(x, z):
    """Distance of (x, z) from the cut, its keys included."""
    points, best = split_outline()[:-1], 1e9
    for (ax, az), (bx, bz) in zip(points, points[1:]):
        t = max(0.0, min(1.0, ((x - ax) * (bx - ax) + (z - az) * (bz - az)) / ((bx - ax) ** 2 + (bz - az) ** 2)))
        best = min(best, math.hypot(x - ax - t * (bx - ax), z - az - t * (bz - az)))
    return best


def split_region(grow=0.0, keys=True):
    """That region as a block across the whole width, grown by `grow` mm on every side."""
    face = make_face(Polyline(*split_outline(keys), close=True))        # drawn flat: x, z -> x, y
    if grow:
        face = offset(face, grow, kind=Kind.INTERSECTION)
    return Rot(90, 0, 0) * (Pos(0, 0, -100) * extrude(face, amount=200, dir=(0, 0, 1)))


def split_half(half, side):
    """Cut one finished body half into (upper, lower). side: -1 left, +1 right."""
    room = box(-200, 400, min(0, side * 100), max(0, side * 100), -400, 200)
    lower_region = split_region()
    upper = checked(half - split_region(SPLIT_GAP), "upper piece")
    lower = checked(half & lower_region, "lower piece")
    thick, below, above = SPLIT_LEDGE
    band = (split_region(above, keys=False) - split_region(-below, keys=False)) & room
    band = band & union([box(x0, x1, -100, 100, -200, 200) for x0, x1 in SPLIT_LEDGE_X])
    core = body_loft(inset=WALL + SPLIT_LEDGE_GAP + thick)
    # below the cut (and behind the keys) it is fused to the wall; above, it stands SPLIT_LEDGE_GAP off the upper piece's wall
    fused = ((body_loft(inset=WALL - 1.0) - core) & band) & lower_region
    free = ((body_loft(inset=WALL + SPLIT_LEDGE_GAP) - core) & band) - lower_region
    ledge = fused + free
    for sx, sz in HEAD_SCREWS:
        ledge = ledge - cyl_y(HEAD_BOSS_R + 0.4, -100, 100, sx, sz)
    for prism in make_hex_vents():
        ledge = ledge - prism
    for i, piece in enumerate(ledge.solids()):
        if piece.volume > 20:
            lower = checked(lower + piece, f"ledge {i}")
    return upper, lower


def make_parts():
    body, outer = make_outer()
    shell = make_shell(outer)

    # ---- left / right halves ----
    skin = Compound(children=outer.faces())
    left = seam_chamfer(first_solid(shell & box(-200, 400, -100, 0, -400, 200)), skin)
    right = seam_chamfer(first_solid(shell & box(-200, 400, 0, 100, -400, 200)), skin)
    for (sx, sz, loc, head_depth, pilot_depth) in all_screws():
        cut_l, cut_r = clamshell_screw_holes(sx, sz, loc, head_depth=head_depth, pilot_depth=pilot_depth)
        left = left - cut_l
        right = right - cut_r

    # ---- halo ring: the body's own skin, hollowed for the LED strip; its front lip rides on the nose ----
    halo = first_solid(body_loft() & box(JOIN_X + 0.15, HALO_X + HALO_W / 2 - 0.15, -60, 60, -60, 60))
    halo = halo - cyl_x(HALO_LED_R + FIT / 2, -500, 500) - cyl_x(HALO_IN_R, JOIN_X + HALO_LIP, 500)

    halves = {"shell_left": first_solid(left), "shell_right": first_solid(right)}
    if SPLIT:
        pieces = {}
        for side, (name, half) in zip((-1, 1), halves.items()):
            pieces[name + "_upper"], pieces[name + "_lower"] = split_half(half, side)
        halves = pieces

    return {
        **halves,
        "mount_plate": make_mount_plate(),
        "optics_holder": make_optics_holder(),
        "polarizer_dial": make_polarizer_dial(),
        "trigger": make_trigger(outer),
        "grip_pad_left": make_grip_pad(-1),
        "grip_pad_right": make_grip_pad(+1),
        "visor": make_back_panel(body, screen_opening=True),
        "halo": first_solid(halo),
        "screw_plugs": make_screw_plugs(outer),
        "logo_inlay": make_logo_inlay(outer),
    }


def make_front(name):
    """One lens front: a one-piece snout (lens slot with a magnetic hatch on top, nose for the eyecup, socket that slides over
    the body's nose), plus its hatch, eyecup and accent ring."""
    F = Front(name)
    r_join, r_past = body_radius(JOIN_X), body_radius(JOIN_X + 6)
    k = F.r / 34.6                                            # same shape as the first case, scaled to this lens
    rows = [(F.swell, F.nose_r - 0.6), (F.x - F.half * 0.9, 33.6 * k), (F.x, F.r), (F.x + F.half * 0.95, 33.9 * k)]
    gap = JOIN_X - rows[-1][0]
    if gap > 25:                                              # a long snout needs one more slice to stay smooth
        rows.append((JOIN_X - gap * 0.45, (33.9 * k + r_join) / 2))
    rows += [(JOIN_X, r_join), (JOIN_X + 6, r_past)]
    loft = Solid.loft([closed_curve([(x, u, v) for u, v in superellipse(r, r, 2.0)]) for x, r in rows])

    # accent ring: starts where the skin stands 1.2 mm above the nose, sits against a shoulder
    x0 = F.swell
    while surface_z(loft, x0 + 0.5) < F.nose_r + ACCENT_T and x0 < F.x - F.half:
        x0 += 0.25
    x1 = min(x0 + ACCENT_W, F.x - F.half - 1.5)
    skin = loft & box(x0, x1 - 0.1, -60, 60, -60, 60)
    accent = first_solid(skin - cyl_x(F.nose_r + 0.15, -300, 300))

    solid = first_solid(loft & box(x1, JOIN_X, -60, 60, -60, 60)) + cyl_x(F.nose_r, F.nose_x, x1 + 1)
    solid = checked(solid, f"{name} front, outside")
    ap = F.clear / 2
    body = solid
    for i, c in enumerate([
            cyl_x(F.hood_r, F.nose_x - 1, F.x - F.half),                        # inside of the nose
            cyl_x(ap, F.x - F.half - 1, F.x + F.half + 0.5),                    # clear view through the lens
            cyl_x(F.slot_r, F.x - F.slot_w / 2, F.x + F.slot_w / 2),            # the lens slot...
            box(F.x - F.slot_w / 2, F.x + F.slot_w / 2, -F.slot_r, F.slot_r, 0, 60),   # ...open at the top
            cone_x(ap, TUBE_IN / 2 + 1.5, F.x + F.half, NOSE_TIP + 0.01),       # widens to the body's tube
            cyl_x(HALO_LED_R + FIT / 2, NOSE_TIP, JOIN_X + 1)]):                # the socket
        body = checked(body - c, f"{name} front, step {i}")
    for a in JOINT_SCREWS:                                    # two M3 x 6 from below, heads sunk
        x = NOSE_TIP + 5
        body = body - Rot(a - 90, 0, 0) * (cyl_z(SCREW_CLEAR / 2, HALO_LED_R - 1, 60, x)
                                          + cyl_z(SCREW_HEAD / 2, HALO_LED_R + 2.8, 60, x))
    # rings on the nose every 2 mm: note where the eyecup sits, and you can find that spot again
    for i in range(1, int((x0 - F.nose_x) / 2)):
        x = F.nose_x + 2 * i
        body = body - (cyl_x(F.nose_r + 1, x - 0.2, x + 0.2) - cyl_x(F.nose_r - 0.4, x - 1, x + 1))

    zone = box(F.x - F.half, F.x + F.half, -60, 60, 0, 60)
    hatch = first_solid(solid & zone) - cyl_x(F.slot_r, F.x - F.slot_w / 2, F.x + F.slot_w / 2) \
        - cyl_x(ap, F.x - F.half - 1, F.x + F.half + 1)
    body = body - zone
    # magnet pockets facing each other across the joint (check the poles attract before the glue sets)
    for sy in (-F.magnet_y, F.magnet_y):
        for sx in (F.x - F.slot_w / 4, F.x + F.slot_w / 4):
            hatch = hatch - cyl_z(MAGNET_DIA / 2 + 0.1, -1, MAGNET_T + 0.2, sx, sy)
            body = body - cyl_z(MAGNET_DIA / 2 + 0.1, -MAGNET_T - 0.2, 1, sx, sy)
    # the lens's name on the hatch, 0.5 mm deep, reading the right way for the person holding it
    letters = Plane(origin=(F.x, 0, 60), x_dir=(0, 1, 0), z_dir=(0, 0, 1)) \
        * Text(F.text, font_size=LENS_TEXT_SIZE, font=FONT, font_style=FontStyle.BOLD)
    hatch = hatch - extrude(letters, amount=60 - F.r + 0.7, dir=(0, 0, -1))
    return {"snout": checked(body, f"{name} front"), "hatch": first_solid(hatch), "eyecup": make_eyecup(F),
            "accent_ring": accent}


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
        # The stem starts inside the cap. On a slanted skin the cap is tilted, so
        # start it at the skin itself and trim it there: starting it at the cap's deepest point
        # left a gap, and the cap was lost (7 of 8 plugs were only stems, 3-6 mm too deep).
        stem = cyl_y(PLUG_STEM / 2, -60, -(head_depth + SCREW_HEAD_H + 0.1), sx, sz) & here
        stem = stem - (cyl_y(PLUG_STEM, -60, 0, sx, sz) - Pos(0, PLUG_T / 2, 0) * (cyl_y(PLUG_STEM + 1, -60, 0, sx, sz) & here))
        plug = first_solid(cap + stem)
        plugs.append(plug if loc is None else loc * plug)
    return Compound(children=plugs)


def make_eyecup(F):
    """Revolved cup: a sleeve that slides on the snout's nose, flaring to a soft rounded rim. Its rim rests against the
    model eye's face and sets the lens distance (5 mm short of the pupil). It slides F.adjust mm each way, because
    a real lens's focal length is rarely exactly what it says, and one M3 screw from below locks it."""
    r_in, t = F.nose_r + FIT, 2.4
    back, front = F.swell - F.adjust - 1.0, F.rim
    stop = F.nose_x - F.adjust                              # inner lip: pushed fully on, it touches the nose here
    outline = [(back, r_in), (back, r_in + t), (F.nose_x, r_in + t + 0.6), (front + 1.5, F.nose_r + 7.0),
               (front, F.nose_r + 6.0), (front, F.hood_r + 1.0), (stop, F.hood_r + 1.0), (stop, r_in)]
    cup = revolve(make_face(Polyline(*[(x, 0, r) for x, r in outline], close=True)), axis=Axis.X).solids()[0]
    x = back - 4.5
    boss = cyl_z(4.0, -r_in - 6.0, -r_in - 0.5, x) - cyl_x(r_in, -300, 300)
    cup = first_solid(cup + boss) - cyl_z(SCREW_PILOT / 2, -r_in - 10, -r_in + 1, x)
    rim = [e for e in cup.edges() if e.geom_type == GeomType.CIRCLE and abs(e.center().X - front) < 0.01]
    try:
        cup = cup.fillet(0.9, rim)
    except Exception:
        pass
    return first_solid(cup)


def make_optics_holder():
    """The black block in front of the camera wall: a pocket over the camera's lens housing with a small hole and a
    seat for the camera's film, a bore that holds the LED right next to it, and a round seat for the LED's polarizer dial."""
    z0, z1 = LED_Z - DIAL_R - 1.4, CAM_Z + CAM_BODY / 2 + 2.0
    zs = (CAM_HOLE_Z_TOP + CAM_HOLE_Z_BOT) / 2
    block = box(HOLD_FRONT, CW_F, -HOLD_Y, HOLD_Y, z0, z1)
    block += box(CW_F - 3.0, CW_F, -HOLD_FLANGE_Y, HOLD_FLANGE_Y, zs - 3.5, zs + 3.5)
    c = CAM_BODY / 2
    block = block - box(CAM_DIST - CAM_AF_ROOM, CW_F + 1, -c, c, CAM_Z - c, CAM_Z + c)          # camera housing
    block = block - cyl_x(CAM_APERTURE / 2, HOLD_FRONT - 1, CAM_DIST, 0, CAM_Z)                 # its view
    # The pocket narrows to the view hole at 45 degrees. With a flat end, that end was a ceiling printed in mid-air with a
    # hole in it, and andrew's first print came out stringy there (2027-01-02).
    roof, tip = CAM_DIST - CAM_AF_ROOM, CAM_DIST - CAM_AF_ROOM - (CAM_BODY - CAM_APERTURE) / 2
    block = block - Solid.make_loft([Plane(origin=(x, 0, CAM_Z), z_dir=(1, 0, 0)) * Wire.make_rect(w, w)
                                     for x, w in ((tip, CAM_APERTURE), (roof + 0.01, CAM_BODY))])
    block = block - box(HOLD_FRONT - 1, HOLD_FRONT + 0.6, -4.0, 4.0,
                        LED_Z + DIAL_R + 0.35, CAM_Z + CAM_BODY / 2 - 0.4)                       # its film (8 mm wide)
    seat = HOLD_FRONT + DIAL_T + 0.3
    block = block - cyl_x(DIAL_R + 0.15, HOLD_FRONT - 1, seat, 0, LED_Z)                        # dial seat
    block = block - cyl_x(LED_DIA / 2 + 0.1, seat - 0.5, CW_F + 1, 0, LED_Z)                    # LED
    for sy in (-HOLD_SCREW_Y, HOLD_SCREW_Y):
        block = block - cyl_x(1.15, CW_F - 5, CW_F + 1, sy, zs)
    return first_solid(block)


def make_polarizer_dial():
    """The LED's film dial: film disc glued into its front, two notches to turn it with tweezers (through the open front
    of the body), a mark along the film's polarizing direction."""
    x0 = HOLD_FRONT
    dial = cyl_x(DIAL_R, x0, x0 + DIAL_T, 0, LED_Z) - cyl_x(DIAL_HOLE / 2, x0 - 1, x0 + 5, 0, LED_Z)
    dial = dial - cyl_x(DIAL_FILM / 2 + 0.1, x0 - 1, x0 + 0.5, 0, LED_Z)
    for sy in (-1, 1):
        dial = dial - cyl_x(0.7, x0 - 1, x0 + 5, sy * DIAL_R, LED_Z)
    return first_solid(dial)


# =============================================================================
# REFERENCE PARTS (not printed: stand-ins for the bought parts, for the
# assembly view and Onshape)
# =============================================================================

def make_reference_parts():
    ref = {}
    F = Front(FRONT)
    eye = F.x - F.eye
    ref["model_eye"] = cyl_x(16, eye - 40, eye) - cyl_x(optics.EYE_PUPIL / 2, eye - 1, eye + 0.5)
    ref["lens_ring"] = cyl_x(F.ring_d / 2, F.x - F.ring_t / 2, F.x + F.ring_t / 2) - cyl_x(F.clear / 2, F.x - 50, F.x + 50)
    ref["lens_glass"] = cyl_x(F.clear / 2, F.x - 3, F.x + 3)
    board_front = CW_R + CAM_BOSS_H
    back = board_front + CAM_T
    ref["camera_board"] = (box(board_front, back, -CAM_W / 2, CAM_W / 2, CAM_BOTTOM, CAM_TOP)
                           + box(back, back + CAM_SOCKET[2], -CAM_SOCKET[0] / 2, CAM_SOCKET[0] / 2, CAM_BOTTOM, CAM_BOTTOM + CAM_SOCKET[1])
                           + box(board_front - CAM_FLEX[1], board_front, -CAM_FLEX[0] / 2, CAM_FLEX[0] / 2, CAM_Z, CAM_TOP - 0.5))
    for hy in (-CAM_HOLE_DX / 2, CAM_HOLE_DX / 2):
        for hz in (CAM_HOLE_Z_TOP, CAM_HOLE_Z_BOT):
            ref["camera_board"] -= cyl_x(1.1, board_front - 1, back + 1, hy, hz)
    h = CAM_HOUSING / 2                                     # drawn square all the way to the front: more than the real one
    ref["camera_lens"] = box(CAM_DIST, board_front, -h, h, CAM_Z - h, CAM_Z + h)
    tip = HOLD_FRONT + DIAL_T + 0.4
    ref["led"] = cyl_x(LED_DIA / 2, tip, tip + LED_LEN, 0, LED_Z) + cyl_x(LED_FLANGE / 2, tip + LED_LEN - 1, tip + LED_LEN, 0, LED_Z)
    # Pi 4 standing upright: board + USB/Ethernet blocks at the bottom end, GPIO along one side
    pi = box(PI_X, PI_X + PI_PCB_T, -PI_W / 2, PI_W / 2, PI_BOTTOM, PI_TOP)
    back = PI_X + PI_PCB_T
    pi += box(back, back + 16, -PI_W / 2 + 2, -PI_W / 2 + 18, PI_BOTTOM, PI_BOTTOM + 17.5)
    pi += box(back, back + 16, -PI_W / 2 + 20, -PI_W / 2 + 36, PI_BOTTOM, PI_BOTTOM + 17.5)
    pi += box(back, back + 13.5, -PI_W / 2 + 39, -PI_W / 2 + 54, PI_BOTTOM, PI_BOTTOM + 19)
    pi += box(back, back + 10, PI_W / 2 - 6, PI_W / 2 - 1, PI_BOTTOM + 27, PI_TOP - 7)
    ref["raspberry_pi_4"] = pi
    # our circuit board on top of it: tall plugs only near its lower end (positions read off hardware/pcb/board_guide.png)
    b0, b1 = BOARD_X, BOARD_X + BOARD_T
    pcb = box(b0, b1, -PI_W / 2, PI_W / 2, PI_TOP - BOARD_L, PI_TOP)
    pcb += box(b1, b1 + BOARD_PLUGS, -21, 21, PI_TOP - 63.0, PI_TOP - 46.5)          # the plugs
    pcb += box(b1, b1 + 10.5, -13, -6, PI_TOP - 41.0, PI_TOP - 34.0)                 # the big capacitor
    pcb += box(b1, b1 + 2.5, -PI_W / 2 + 2, PI_W / 2 - 2, PI_TOP - BOARD_L + 2, PI_TOP - 2)
    ref["circuit_board"] = pcb
    vf = visor_frame()
    ref["lcd_2inch"] = vf * box(-WALL + SCR_POCKET - SCR_THICK, -WALL + SCR_POCKET - 0.4,
                                -SCR_W / 2, SCR_W / 2, SCR_ALONG - SCR_H / 2, SCR_ALONG + SCR_H / 2)
    ref["lcd_picture"] = vf * box(-WALL + SCR_POCKET - 0.4, -WALL + SCR_POCKET,
                                  SCR_ACTIVE_DY - SCR_ACTIVE_W / 2, SCR_ACTIVE_DY + SCR_ACTIVE_W / 2,
                                  SCR_ALONG - SCR_ACTIVE_H / 2, SCR_ALONG + SCR_ACTIVE_H / 2)
    # focus button: body, the head on the outside, the nut on the inside (sizes of a PBS-33B from shops: MEASURE)
    ref["focus_button"] = vf * (cyl_x(BUTTON_HOLE / 2, -20, 5.0, 0, FOCUS_ALONG) + cyl_x(9.0, 0.05, 2.0, 0, FOCUS_ALONG)
                                + cyl_x(8.5, -WALL - 2.5, -WALL - 0.05, 0, FOCUS_ALONG))
    ref["halo_led_strip"] = cyl_x(HALO_LED_R + 1.6, HALO_X - 2.5, HALO_X + 2.5) - cyl_x(HALO_LED_R, HALO_X - 3, HALO_X + 3)
    if POWER == "bank":
        pb = rounded_box_z(PB_W, PB_T, -GRIP_LEN, -GRIP_LEN + PB_L, PB_ROUND - 0.3)
        ref["power_bank"] = grip_location() * pb
    # the power cord's plug: metal end in the port, plastic body (largest the standard allows) through the opening
    y = -PI_W / 2 - 1.2
    ref["power_plug"] = slot_y(6.5, 12.35, y - 26.0, y, USB_X, USB_Z) + box(USB_X - 1.2, USB_X + 1.2, y - 0.1, y + 0.4,
                                                                           USB_Z - 4.1, USB_Z + 4.1)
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
    "shell_left": WHITE, "shell_right": WHITE, "snout": BLACK, "hatch": BLACK,
    "grip_pad_left": BLACK, "grip_pad_right": BLACK,
    "eyecup": BLACK, "optics_holder": BLACK, "mount_plate": BLACK, "polarizer_dial": BLACK, "visor": BLACK, "halo": CYAN, "trigger": BLACK,
    "accent_ring": GUNMETAL, "screw_plugs": WHITE, "logo_inlay": BLACK,
}
REF_COLORS = {
    "model_eye": (0.85, 0.45, 0.40), "lens_ring": (0.15, 0.15, 0.15), "circuit_board": (0.05, 0.30, 0.55),
    "lens_glass": (0.55, 0.80, 0.95), "camera_board": (0.10, 0.50, 0.25),
    "camera_lens": (0.12, 0.12, 0.12), "led": (1.0, 0.95, 0.6),
    "raspberry_pi_4": (0.10, 0.55, 0.25), "lcd_2inch": (0.15, 0.15, 0.18), "lcd_picture": (0.20, 0.55, 0.95),
    "focus_button": CYAN, "halo_led_strip": (0.95, 0.95, 0.9), "power_bank": (0.20, 0.20, 0.22), "power_plug": (0.75, 0.75, 0.78), "trigger_switch": (0.15, 0.25, 0.70),
}

# How each printed part lies on the bed: rotation (x, y, z) in degrees.
PRINT_POSE = {
    "shell_left": (-90, 0, 0),          # cut face (facing +Y) down
    "shell_right": (90, 0, 0),          # cut face (facing -Y) down
    "snout": (0, 90, 0),                # standing on its back face, nose up
    "hatch": (0, 0, 0),                 # its flat cut face (z = 0) is already the bottom
    "eyecup": (0, -90, 0),              # rim down
    "mount_plate": (0, -90, 0),         # front face down, posts up
    "optics_holder": (0, 90, 0),        # back face down
    "polarizer_dial": (0, 90, 0),       # film side up
    "visor": (0, 90 + VISOR_TILT, 0),   # outside face down
    "halo": (0, 90, 0),                 # flat ring
    "trigger": (90, 0, 0),              # on its flat side
    "grip_pad_left": (90, 0, 0),        # outside face down, pegs up (light supports under the curved edges)
    "grip_pad_right": (-90, 0, 0),
    "accent_ring": (0, 90, 0),          # wide end down
    "screw_plugs": (-90, 0, 0),         # standing on their stems, caps up (laid out in a row, see print_pose)
    "logo_inlay": (0, 0, 0),            # printed as flat letters, see print_pose
}


def part_kind(name):
    """'front_20d_hatch' -> 'hatch', 'shell_left_upper' -> 'shell_left'; other parts keep their name."""
    if name.startswith("shell_"):
        return "_".join(name.split("_")[:2])
    return name.split("_", 2)[2] if name.startswith("front_") else name


def on_bed(shape):
    """Move a shape so it sits on z = 0, centred over x = y = 0."""
    bb = shape.bounding_box()
    return Pos(-(bb.min.X + bb.max.X) / 2, -(bb.min.Y + bb.max.Y) / 2, -bb.min.Z) * shape


def smallest_square(shape):
    """The turn (degrees) that fits a flat-lying part on the smallest square bed."""
    def side(angle):
        size = (Rot(0, 0, angle) * shape).bounding_box().size
        return max(size.X, size.Y)
    return min(range(0, 180, 3), key=side)


def print_pose(name, shape):
    split_piece = name.endswith(("_upper", "_lower"))
    name = part_kind(name)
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
    if name == "logo_inlay":
        # The real letters follow the body's curve, so they would touch the bed along a line only. Flat ones, a little
        # slimmer than the engraving, bend that fraction of a millimetre when they are pressed in.
        flat = [offset(face, -LOGO_FIT) for face in Text(LOGO_TEXT, font_size=LOGO_SIZE, font=FONT, font_style=FontStyle.BOLD).faces()]
        return on_bed(Compound(children=[extrude(face, amount=ENGRAVE_DEPTH, dir=(0, 0, 1)) for face in flat]))
    shape = Rot(rx, ry, rz) * shape
    if split_piece:                          # turned on the bed, so it loads the way it fits
        shape = Rot(0, 0, smallest_square(shape)) * shape
    shape = on_bed(shape)
    if name.startswith("grip_pad"):          # its soft curve would touch the bed in one spot: give it a flat one
        shape = on_bed(first_solid(shape & Pos(0, 0, 50 + PAD_FOOT) * Box(400, 400, 100)))
    return shape


def build_all():
    printed = make_parts()
    for name in FRONTS:
        for part, shape in make_front(name).items():
            printed[f"front_{name}_{part}"] = shape
    return printed, make_reference_parts()


def in_assembly(name):
    """The assembly shows one lens front (FRONT); all of them are exported."""
    return not name.startswith("front_") or name.startswith(f"front_{FRONT}_")


def light_paths():
    """The light that must get through, as solids: lens -> camera, LED -> lens, lens -> pupil of the model eye."""
    F, x1 = Front(FRONT), HOLD_FRONT - 0.1
    lens = Plane(origin=(F.x, 0, 0), z_dir=(1, 0, 0))

    def beam(x, z, r):
        a = Wire.make_circle(F.clear / 2 - 0.3, lens)
        b = Wire.make_circle(r, Plane(origin=(x, 0, z), z_dir=(1, 0, 0)))
        return Solid.make_loft([a, b])
    return {"light: lens to camera": beam(x1, CAM_Z, 2.3), "light: LED to lens": beam(x1, LED_Z, DIAL_HOLE / 2),
            "light: lens to eye": beam(F.x - F.eye + 0.6, 0, optics.EYE_PUPIL / 2)}


def check_fit(printed, ref, limit=3.0):
    """Does anything run into anything else? Compares every bought part (and the light itself) with every printed part
    and with each other; overlaps under `limit` mm3 are rounding. Works on fine triangle meshes (manifold3d: seconds;
    the CAD kernel needs many minutes for this). Returns the list of clashes, or None if manifold3d is missing."""
    try:
        import manifold3d
    except ImportError:
        return None
    import numpy as np
    try:                                            # build123d's CAD kernel; its package changed name
        from nanocct.BRepTools import BRepTools
    except ImportError:
        from OCP.BRepTools import BRepTools

    clashes = []

    def mesh(name, shape):
        out = manifold3d.Manifold()
        for solid in shape.solids():
            # The mesher now and then skips a small rounded face at one fineness and not at another, so try a few.
            for fine, turn in ((0.01, 0.08), (0.01, 0.1), (0.015, 0.12), (0.02, 0.2)):
                BRepTools.Clean_s(solid.wrapped)                     # or the old mesh is handed back again
                points, tris = solid.tessellate(fine, turn)
                # The CAD kernel lists a corner once per face; make it one point again, or every part looks open.
                points = np.array([[p.X, p.Y, p.Z] for p in points])
                _, first, back = np.unique(np.round(points, 4), axis=0, return_index=True, return_inverse=True)
                tris = back.reshape(-1)[np.array(tris)]
                a, b, c = tris.T
                tris = tris[(a != b) & (b != c) & (c != a)]          # triangles squeezed to a line
                try:
                    out += manifold3d.Manifold(manifold3d.Mesh(points[first].astype(np.float32), tris.astype(np.uint32)))
                    break
                except manifold3d.ManifoldError:
                    pass
            else:                                   # also a problem for the 3D printer's software
                clashes.append(f"{name}: its surface has a hole, so it was NOT checked and may not print")
        return out

    for n, s in printed.items():                    # the other lens fronts: only their surfaces
        if not in_assembly(n):
            mesh(n, s)
    parts = {n: mesh(n, s) for n, s in printed.items() if in_assembly(n)}
    bought = {n: mesh(n, s) for n, s in ref.items()}
    lights = {n: mesh(n, s) for n, s in light_paths().items()}

    def compare(n1, m1, n2, m2):
        both = m1 ^ m2
        if both.volume() > limit:
            b = both.bounding_box()
            clashes.append(f"{n1} x {n2}: {both.volume():.0f} mm3, x {b[0]:.0f}..{b[3]:.0f}, y {b[1]:.0f}..{b[4]:.0f}, "
                           f"z {b[2]:.0f}..{b[5]:.0f}")
    together = ({"lens_ring", "lens_glass"}, {"camera_board", "camera_lens"}, {"lcd_2inch", "lcd_picture"})
    everything = list({**parts, **bought}.items())
    for i, (n, m) in enumerate(everything):
        for n2, m2 in everything[i + 1:]:
            if {n, n2} not in together:
                compare(n, m, n2, m2)
        if n not in ("lens_glass", "camera_lens", "led"):      # light goes through these
            for n2, m2 in lights.items():
                compare(n2, m2, n, m)
    return clashes


def summary(printed):
    bb = Compound(children=[s for n, s in printed.items() if in_assembly(n)]).bounding_box()
    lines = [
        f"Whole case: {bb.size.X:.0f} long x {bb.size.Y:.0f} wide x {bb.size.Z:.0f} tall (mm)",
        f"(with the {FRONTS[FRONT]['text']} front). Camera to LED {CAM_LED_GAP:.1f} mm: camera {CAM_Z:.1f} above the axis, LED {-LED_Z:.1f} below",
    ]
    for n in FRONTS:
        F = Front(n)
        lines.append(f"  front {n}: lens to eye pupil {F.eye:.1f} mm (eyecup slides +-{F.adjust:.1f}), lens to camera {F.cam:.0f} mm")
    for name, shape in printed.items():
        b = print_pose(name, shape).bounding_box()
        lines.append(f"  {name:24s} print size {b.size.X:6.1f} x {b.size.Y:6.1f} x {b.size.Z:6.1f} mm, "
                     f"volume {shape.volume / 1000:6.1f} cm3")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="Handheld retina camera case v2 (build123d)")
    ap.add_argument("--out", default=str(Path(__file__).parent / "out"))
    ap.add_argument("--params", metavar="JSON",
                    help="sizes to use instead of the ones in this file, e.g. a file copied from the "
                         "case sizer page (keys = parameter names, like WALL or BODY_SLICES)")
    ap.add_argument("--split", action="store_true",
                    help="cut each body half into an upper and a lower piece, for a print bed of about 180 mm")
    args = ap.parse_args()
    global SPLIT
    SPLIT = SPLIT or args.split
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
        if not in_assembly(name):
            continue
        s = shape.moved(Location())
        s.label = name
        s.color = Color(*PART_COLORS[part_kind(name)])
        children.append(s)
    for name, shape in ref.items():
        s = shape.moved(Location())
        s.label = "ref_" + name
        s.color = Color(*REF_COLORS[name])
        children.append(s)
    export_step(Compound(label="handheld_case_v2", children=children), str(out / "handheld_case_assembly.step"))
    (out / "assembly_stl").mkdir(exist_ok=True)
    for name, shape in [(n, s) for n, s in printed.items() if in_assembly(n)] + [("ref_" + k, v) for k, v in ref.items()]:
        export_stl(shape, str(out / "assembly_stl" / f"{name}.stl"), tolerance=0.01, angular_tolerance=0.08)

    # the smoked acrylic version of the back panel, as a flat outline for a laser cutter (DXF, mm)
    vf = visor_frame()
    glass = vf.inverse() * make_back_panel(make_body(), screen_opening=False)     # now flat, facing +X
    face = max(glass.faces(), key=lambda f: f.area if f.normal_at().X > 0.99 else 0)
    flat = Rot(0, -90, 0) * face                                  # lay it in the XY plane
    dxf = ExportDXF()
    dxf.add_layer("cut")
    dxf.add_shape(flat, layer="cut")
    dxf.write(str(out / "visor_glass_2mm.dxf"))

    clashes = check_fit(printed, ref)
    text = summary(printed) + "\nFit check: " + (
        "skipped (pip install manifold3d)" if clashes is None else "nothing touches that should not" if not clashes
        else f"{len(clashes)} clash(es)\n  " + "\n  ".join(clashes))
    (out / "summary.txt").write_text(text + "\n")
    print(text)
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
