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
# Near-black background (the visor is smoked black acrylic: a black UI makes the glass look like one piece),
# off-white text, one brand accent, and one colour per answer.
BG = (8, 10, 13)
SURFACE = (20, 23, 28)        # cards, tiles
LINE = (38, 43, 50)           # thin dividers, empty gauge track
TEXT = (238, 241, 244)
MUTED = (130, 139, 150)
FAINT = (78, 86, 96)
ACCENT = (118, 214, 228)      # "aether" cyan: the brand, the ready state

ANSWER_COLOURS = {
    "clear": (60, 208, 150),        # emerald
    "refer": (255, 98, 98),         # coral red
    "unsure_refer": (255, 178, 64),  # amber
    "retake": (132, 166, 255),      # soft blue: not a result, a "try again"
}
ANSWER_WORDS = {"clear": "CLEAR", "refer": "REFER", "unsure_refer": "UNSURE", "retake": "RETAKE"}
ANSWER_LINES = {
    "clear": "No referable DR seen",
    "refer": "Referable DR likely",
    "unsure_refer": "Treat as refer",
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
