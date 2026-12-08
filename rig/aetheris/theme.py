"""
The look of the Aetheris screen: colours, fonts and the screen size. Change the look here, not in screens.py.

The screen is a 2-inch 240 x 320 SPI LCD mounted sideways in the handheld's back ("visor"), so the UI is drawn
LANDSCAPE, 320 wide x 240 tall; displays.py turns it for the panel. Everything is drawn SUPERSAMPLE times larger and
shrunk at the end, which smooths the edges of circles and arcs (Pillow draws shapes without anti-aliasing).
"""

import os
import sys

W, H = 320, 240          # landscape, in screen pixels
SUPERSAMPLE = 2          # draw at 2x, shrink with a Lanczos filter: smooth rings and arcs

# ---- Colours (R, G, B) ------------------------------------------------------------------------------------
# A clinical-instrument palette (2026-12-08 restyle): neutral greys with no blue tint, no glows, and colour used
# ONLY for meaning (the answer, a warning, "ready"). Medical monitors and the health apps studied on Mobbin (Garmin
# Connect, Oura, Apple Health results) work this way: the screen is calm, so the one coloured thing is the answer.
# Near-black background: the visor is smoked black acrylic, so a black UI makes the glass look like one piece.
BG = (10, 11, 13)
SURFACE = (22, 24, 27)        # panels: the status bar, cards, list groups
SURFACE_2 = (33, 36, 40)      # a selected row, empty bar tracks
LINE = (46, 50, 56)           # hairline dividers
TEXT = (236, 238, 240)
MUTED = (154, 160, 168)
FAINT = (102, 108, 116)
ACCENT = (86, 182, 200)       # the brand teal (calmer than the old neon cyan): brand mark, progress, focus

# Answer colours: a little less saturated than before, still far apart for colour-blind users (every answer also has
# its own icon and word, so colour is never the only cue).
ANSWER_COLOURS = {
    "clear": (52, 190, 122),        # green
    "refer": (236, 84, 84),         # red
    "unsure_refer": (238, 166, 52),  # amber
    "retake": (128, 156, 204),      # slate blue: not a result, a "try again"
}
ANSWER_WORDS = {"clear": "CLEAR", "refer": "REFER", "unsure_refer": "UNSURE", "retake": "RETAKE"}
ANSWER_LINES = {
    "clear": "No referable DR seen",
    "refer": "Referable DR likely",
    "unsure_refer": "Borderline: treat as refer",
    "retake": "Photo could not be read",
}
# The quality gate's reasons (rig/pi_screen.py) in plain words, for the RETAKE screen.
RETAKE_REASONS = {
    "unusual_eye_area": "Eye off-centre or cut off",
    "low_detail": "Too blurry: check focus",
    "low_quality": "Glare or blur in the photo",
    "unfamiliar": "Doesn't look like a retina",
    "": "Photo could not be read",
}
DISCLAIMER = "Bench demo on a print \u00b7 not a diagnosis"
BRAND = "AETHERIS"

# ---- Fonts ------------------------------------------------------------------------------------------------
# Inter looks best (Debian/Pi OS: `sudo apt install fonts-inter`; or drop Inter-*.otf/.ttf into rig/aetheris/fonts/).
# Without it: DejaVu Sans (on every Pi), Segoe UI (Windows), Arial, then Pillow's own font.
HERE = os.path.dirname(os.path.abspath(__file__))
_FONT_DIRS = [os.path.join(HERE, "fonts"), "/usr/share/fonts/opentype/inter", "/usr/share/fonts/truetype/inter",
              os.path.expanduser("~/.local/share/fonts"), "/usr/share/fonts/truetype/dejavu",
              os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
              os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts"),
              "/Library/Fonts", "/System/Library/Fonts/Supplemental"]
_FONT_FILES = {   # weight -> file names to try, best first
    "light": ["Inter-Light.otf", "Inter-Light.ttf", "DejaVuSans-ExtraLight.ttf", "segoeuil.ttf", "Arial.ttf",
              "arial.ttf", "DejaVuSans.ttf"],
    "regular": ["Inter-Regular.otf", "Inter-Regular.ttf", "DejaVuSans.ttf", "segoeui.ttf", "arial.ttf", "Arial.ttf"],
    "medium": ["Inter-Medium.otf", "Inter-Medium.ttf", "DejaVuSans.ttf", "seguisb.ttf", "arial.ttf", "Arial.ttf"],
    "semibold": ["Inter-SemiBold.otf", "Inter-SemiBold.ttf", "DejaVuSans-Bold.ttf", "seguisb.ttf", "arialbd.ttf",
                 "Arial Bold.ttf"],
    "bold": ["Inter-Bold.otf", "Inter-Bold.ttf", "DejaVuSans-Bold.ttf", "segoeuib.ttf", "arialbd.ttf",
             "Arial Bold.ttf"],
}
_cache = {}


def font_path(weight):
    """The best font file found for a weight ('light', 'regular', 'medium', 'semibold', 'bold'), or None."""
    for name in _FONT_FILES[weight]:
        for d in _FONT_DIRS:
            p = os.path.join(d, name)
            if d and os.path.isfile(p):
                return p
    return None


def font(size, weight="regular"):
    """A Pillow font at `size` SCREEN pixels (already multiplied by SUPERSAMPLE), cached."""
    from PIL import ImageFont
    key = (size, weight)
    if key not in _cache:
        path = font_path(weight)
        px = int(round(size * SUPERSAMPLE))
        if path:
            _cache[key] = ImageFont.truetype(path, px)
        else:                                   # Pillow >= 10.1 has a scalable built-in font
            try:
                _cache[key] = ImageFont.load_default(px)
            except TypeError:
                _cache[key] = ImageFont.load_default()
    return _cache[key]


def font_report():
    """Which font file each weight uses (printed by `aetheris_ui.py fonts`)."""
    return {w: font_path(w) or "Pillow built-in" for w in _FONT_FILES}


if __name__ == "__main__":
    for w, p in font_report().items():
        print(f"{w:9s} {p}")
    sys.exit(0)
