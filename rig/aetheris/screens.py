"""
The screens, one drawing function each. A screen gets a dict of what to show and the time `t` (seconds, for
animations) and draws on a Canvas; `render(name, data, t)` returns a 320 x 240 RGB picture.

Adding a screen (e.g. for Alejandro): write `def draw_myscreen(c, d, t):` using the Canvas helpers below, add it to
SCREENS at the bottom, and add an example to SAMPLES so `python rig/aetheris_ui.py render` draws it. Then make app.py
switch to it. Coordinates are SCREEN pixels (0..320 across, 0..240 down); the Canvas scales them for supersampling.
"""

import math

from PIL import Image, ImageDraw, ImageFilter

from . import theme as th

S = th.SUPERSAMPLE


# ---------------------------------------------------------------------------------------------------------
# Canvas: drawing in screen pixels on a supersampled picture
# ---------------------------------------------------------------------------------------------------------

class Canvas:
    def __init__(self, bg=th.BG):
        self.img = Image.new("RGB", (th.W * S, th.H * S), bg)
        self.d = ImageDraw.Draw(self.img)

    # -- text --
    def text(self, x, y, s, size=12, weight="regular", fill=th.TEXT, anchor="la", tracking=0.0):
        """Text at (x, y); anchor as Pillow's ('la' left-top, 'mm' centre, 'rs' right-baseline, ...).
        tracking = extra space between letters in screen pixels (for the spaced-out wordmark)."""
        f = th.font(size, weight)
        if not tracking:
            self.d.text((x * S, y * S), s, font=f, fill=fill, anchor=anchor)
            return
        # Letter by letter: measure the whole spaced word first so the anchor still works.
        widths = [self.d.textlength(ch, font=f) for ch in s]
        total = sum(widths) + tracking * S * (len(s) - 1)
        x0 = x * S - {"l": 0, "m": total / 2, "r": total}[anchor[0]]
        for ch, w in zip(s, widths):
            self.d.text((x0, y * S), ch, font=f, fill=fill, anchor="l" + anchor[1])
            x0 += w + tracking * S

    def text_width(self, s, size=12, weight="regular"):
        return self.d.textlength(s, font=th.font(size, weight)) / S

    def wrap(self, s, width, size=12, weight="regular"):
        """Split s into lines no wider than `width` screen pixels."""
        lines, line = [], ""
        for word in s.split():
            trial = (line + " " + word).strip()
            if line and self.text_width(trial, size, weight) > width:
                lines.append(line)
                line = word
            else:
                line = trial
        return lines + ([line] if line else [])

    # -- shapes --
    def rect(self, x0, y0, x1, y1, fill=None, outline=None, width=1, radius=0):
        if x1 < x0 or y1 < y0:                       # nothing to draw (e.g. an empty progress bar)
            return
        radius = min(radius, (x1 - x0) / 2, (y1 - y0) / 2)
        self.d.rounded_rectangle((x0 * S, y0 * S, x1 * S, y1 * S), radius=radius * S, fill=fill, outline=outline,
                                 width=max(1, int(round(width * S))) if outline else 0)

    def circle(self, cx, cy, r, fill=None, outline=None, width=1):
        self.d.ellipse(((cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S), fill=fill, outline=outline,
                       width=max(1, int(round(width * S))) if outline else 0)

    def arc(self, cx, cy, r, start, end, fill, width=2):
        """Arc in degrees, 0 = 3 o'clock, clockwise (Pillow's convention); round caps."""
        box = ((cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S)
        self.d.arc(box, start, end, fill=fill, width=int(round(width * S)))
        for a in (start, end):                       # round caps: a dot at each end
            px = cx + (r - width / 2) * math.cos(math.radians(a))
            py = cy + (r - width / 2) * math.sin(math.radians(a))
            self.circle(px, py, width / 2, fill=fill)

    def line(self, x0, y0, x1, y1, fill, width=1):
        self.d.line((x0 * S, y0 * S, x1 * S, y1 * S), fill=fill, width=max(1, int(round(width * S))))

    def glow(self, cx, cy, r, colour, strength=0.35):
        """A soft coloured halo behind a disc (blurred on a small patch, so it stays cheap)."""
        pad = int(r * 0.6)
        size = int((r + pad) * 2 * S)
        patch = Image.new("L", (size, size), 0)
        ImageDraw.Draw(patch).ellipse((pad * S, pad * S, size - pad * S, size - pad * S), fill=int(255 * strength))
        patch = patch.filter(ImageFilter.GaussianBlur(pad * S / 2.2))
        x, y = int((cx - r - pad) * S), int((cy - r - pad) * S)
        self.img.paste(Image.new("RGB", patch.size, colour), (x, y), patch)

    def heat_key(self, x0, x1, y, h=3):
        """heat_overlay's colour ramp as a thin rounded bar from x0 to x1 (the heat map's key)."""
        import heat_overlay
        bar = heat_overlay.legend(int((x1 - x0) * S), int(h * S))
        mask = Image.new("L", bar.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, bar.size[0] - 1, bar.size[1] - 1), radius=h * S // 2, fill=255)
        self.img.paste(bar, (int(x0 * S), int((y - h / 2) * S)), mask)

    def finish(self):
        return self.img.resize((th.W, th.H), Image.Resampling.LANCZOS)


def mix(a, b, k):
    """Colour between a (k = 0) and b (k = 1)."""
    return tuple(int(round(x + (y - x) * k)) for x, y in zip(a, b))


# ---------------------------------------------------------------------------------------------------------
# Pieces shared by several screens
#
# Layout (2026-12-08 restyle, "clinical instrument"): every screen has the same three bands, as medical monitors do:
#   status bar   y 0-22    brand + DEMO tag on the left, the print / session on the right
#   content      y 22-218
#   soft keys    y 218-240 what the two physical buttons do on THIS screen: FOCUS on the left, TRIGGER on the right
# The soft-key bar replaces the old key-cap hints scattered over each screen: the button labels are always in the
# same place, so the user never has to search for them.
# ---------------------------------------------------------------------------------------------------------

STATUS_H = 22                # status bar height
KEYS_Y = 218                 # top of the soft-key bar
PAD = 10                     # outer margin


def logo_mark(c, cx, cy, r, colour=th.ACCENT):
    """The Aetheris mark: a ring (the halo) and a pupil dot. Flat: no glow, no orbiting spark."""
    c.circle(cx, cy, r, outline=colour, width=max(1.1, r * 0.16))
    c.circle(cx, cy, r * 0.34, fill=colour)


def top_bar(c, d, right=None):
    """Status bar: mark + AETHERIS + a DEMO tag on the left; on the right the print id / photo count (or `right`)."""
    c.rect(0, 0, th.W, STATUS_H, fill=th.SURFACE)
    logo_mark(c, 15, 11, 5)
    c.text(25, 11.3, th.BRAND, 8.5, "semibold", th.TEXT, anchor="lm", tracking=1.3)
    x = 25 + c.text_width(th.BRAND, 8.5, "semibold") + 1.3 * (len(th.BRAND) - 1) + 7
    w = c.text_width("DEMO", 6.5, "semibold") + 7
    c.rect(x, 5.5, x + w, 16.5, outline=th.FAINT, width=0.8, radius=2.5)
    c.text(x + w / 2, 11.3, "DEMO", 6.5, "semibold", th.MUTED, anchor="mm")
    if right is None:
        n = d.get("count", 0)
        right = f"{n} photo{'s' if n != 1 else ''}" if n else d.get("mode", "")
    if right:
        c.text(th.W - PAD, 11.3, right, 8.5, "medium", th.MUTED, anchor="rm")


def _key(c, x, y, key, primary, anchor="l"):
    """A small key name ('FOCUS', 'TRIGGER') as a chip; the TRIGGER (main action) is filled. Returns its width."""
    w = c.text_width(key, 6.5, "bold") + 9
    x0 = x if anchor == "l" else x - w
    if primary:
        c.rect(x0, y - 6, x0 + w, y + 6, fill=th.TEXT, radius=3)
        c.text(x0 + w / 2, y + 0.3, key, 6.5, "bold", th.BG, anchor="mm")
    else:
        c.rect(x0, y - 6, x0 + w, y + 6, outline=th.MUTED, width=0.9, radius=3)
        c.text(x0 + w / 2, y + 0.3, key, 6.5, "bold", th.MUTED, anchor="mm")
    return w


def softkeys(c, left=None, right=None, note=None):
    """The soft-key bar. left / right = (key, label) or None: left is FOCUS (thumb), right is TRIGGER (finger).
    `note` = a short centred line when no button does anything (e.g. 'Hold still')."""
    y0 = KEYS_Y
    c.rect(0, y0, th.W, th.H, fill=th.SURFACE)
    cy = y0 + (th.H - y0) / 2
    if left:
        key, label = left
        w = _key(c, PAD, cy, key, primary=key == "TRIGGER")
        c.text(PAD + w + 6, cy, label, 9.5, "medium", th.TEXT, anchor="lm")
    if right:
        key, label = right
        w = _key(c, th.W - PAD, cy, key, primary=key == "TRIGGER", anchor="r")
        c.text(th.W - PAD - w - 6, cy, label, 9.5, "medium", th.TEXT, anchor="rm")
    if note and not (left and right):
        c.text(th.W / 2 if not (left or right) else (th.W / 2 + (-40 if right else 40)), cy, note, 8.5, "regular",
               th.FAINT, anchor="mm")


def hint(c, x, y, key, label, anchor="l"):
    """A key chip and what it does, inside the content (used for in-screen hints, e.g. 'hold FOCUS: menu')."""
    w = _key(c, x, y, key, primary=False)
    c.text(x + w + 5, y, label, 8.5, "regular", th.MUTED, anchor="lm")


def section_label(c, x, y, s, fill=th.FAINT, anchor="ls"):
    """A small spaced capital label (Oura / Garmin style), e.g. SCORE, NEXT PRINT."""
    c.text(x, y, s.upper(), 6.5, "semibold", fill, anchor=anchor, tracking=0.9)


def icon(c, kind, cx, cy, r, colour, fg=th.BG):
    """A status icon: a filled disc with a glyph drawn in lines (so it is crisp at any size).
    kind: clear (check), refer (!), unsure_refer (?), retake (circular arrow), info (i), warn (triangle !)."""
    if kind == "warn":                                  # a rounded warning triangle
        pts = [(cx, cy - r * 1.02), (cx + r * 1.08, cy + r * 0.86), (cx - r * 1.08, cy + r * 0.86)]
        c.d.polygon([(x * S, y * S) for x, y in pts], fill=colour)
        c.line(cx, cy - r * 0.38, cx, cy + r * 0.22, fg, r * 0.2)
        c.circle(cx, cy + r * 0.52, r * 0.11, fill=fg)
        return
    c.circle(cx, cy, r, fill=colour)
    w = max(1.2, r * 0.19)
    if kind == "clear":
        c.line(cx - r * 0.45, cy + r * 0.02, cx - r * 0.12, cy + r * 0.36, fg, w)
        c.line(cx - r * 0.12, cy + r * 0.36, cx + r * 0.48, cy - r * 0.32, fg, w)
        for px, py in ((cx - r * 0.45, cy + r * 0.02), (cx - r * 0.12, cy + r * 0.36), (cx + r * 0.48, cy - r * 0.32)):
            c.circle(px, py, w / 2, fill=fg)               # round joins
    elif kind in ("refer", "error"):
        c.line(cx, cy - r * 0.5, cx, cy + r * 0.12, fg, w)
        c.circle(cx, cy - r * 0.5, w / 2, fill=fg)
        c.circle(cx, cy + r * 0.12, w / 2, fill=fg)
        c.circle(cx, cy + r * 0.46, w * 0.62, fill=fg)
    elif kind == "unsure_refer":
        c.text(cx, cy + r * 0.04, "?", r * 1.35, "bold", fg, anchor="mm")
    elif kind == "retake":
        rr = r * 0.48
        c.d.arc(((cx - rr) * S, (cy - rr) * S, (cx + rr) * S, (cy + rr) * S), -60, 220, fill=fg,
                width=int(round(w * S)))
        a = math.radians(-60)                            # arrow head at the arc's open end
        ex, ey = cx + rr * math.cos(a), cy + rr * math.sin(a)
        h = r * 0.34
        c.d.polygon([((ex - h) * S, (ey - h * 0.15) * S), ((ex + h * 0.55) * S, (ey - h * 0.9) * S),
                     ((ex + h * 0.35) * S, (ey + h * 0.75) * S)], fill=fg)
    elif kind == "info":
        c.line(cx, cy - r * 0.05, cx, cy + r * 0.5, fg, w)
        c.circle(cx, cy + r * 0.5, w / 2, fill=fg)
        c.circle(cx, cy - r * 0.42, w * 0.62, fill=fg)


def photo_tile(c, photo, x0, y0, size, radius=6):
    """The processed photo (square, black outside the eye) as a square tile with rounded corners and a hairline."""
    c.rect(x0, y0, x0 + size, y0 + size, fill=(0, 0, 0), radius=radius)
    if photo is not None:
        n = int(size * S)
        pic = photo.convert("RGB").resize((n, n), Image.Resampling.LANCZOS)
        mask = Image.new("L", (n, n), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, n - 1, n - 1), radius=radius * S, fill=255)
        c.img.paste(pic, (int(x0 * S), int(y0 * S)), mask)
    c.rect(x0, y0, x0 + size, y0 + size, outline=th.LINE, width=1, radius=radius)


def scale(c, x0, x1, y, score, t_sick, t_healthy, colour, active):
    """Where the score sits (Apple Health / Noom-style segmented scale): CLEAR | UNSURE | REFER, split at the
    conformal tier cutoffs; the answer's segment is filled with its colour, the others stay grey; a white pointer
    marks the score; the segment names sit under the bar."""
    lo, hi = t_sick - 2.0, t_healthy + 2.0
    def px(v):
        return x0 + (min(max(v, lo), hi) - lo) / (hi - lo) * (x1 - x0)
    a, b = px(t_sick), px(t_healthy)
    segs = [("clear", x0, a - 1.2), ("unsure_refer", a + 1.2, b - 1.2), ("refer", b + 1.2, x1)]
    for k, s0, s1 in segs:
        on = k == active
        c.rect(s0, y - 2.5, s1, y + 2.5, fill=th.ANSWER_COLOURS[k] if on else th.SURFACE_2, radius=1.5)
        name = {"clear": "Clear", "unsure_refer": "Unsure", "refer": "Refer"}[k]
        c.text((s0 + s1) / 2, y + 11, name, 7, "semibold" if on else "medium",
               th.ANSWER_COLOURS[k] if on else th.FAINT, anchor="mm")
    m = px(score)                                       # pointer: a small downward triangle above the bar
    c.d.polygon([((m - 3.6) * S, (y - 9) * S), ((m + 3.6) * S, (y - 9) * S), (m * S, (y - 3.8) * S)], fill=th.TEXT)


# ---------------------------------------------------------------------------------------------------------
# The screens
# ---------------------------------------------------------------------------------------------------------

def draw_boot(c, d, t):
    """Start-up: the mark, the wordmark, and what is loading. No status bar yet (nothing to report)."""
    logo_mark(c, 160, 84, 19)
    c.text(160, 126, th.BRAND, 19, "semibold", th.TEXT, anchor="mm", tracking=3.5)
    c.text(160, 146, "Retinal screening · bench demo", 9, "regular", th.MUTED, anchor="mm")
    # a thin progress line: indeterminate (a short segment sliding along) or determinate
    x0, x1, y = 120, 200, 178
    c.rect(x0, y - 1, x1, y + 1, fill=th.SURFACE_2, radius=1)
    p = d.get("progress")
    if p is None:
        k = (t * 0.8) % 1.0
        a, b = x0 + max(0, k * 110 - 30), x0 + min(x1 - x0, k * 110)
    else:
        a, b = x0, x0 + (x1 - x0) * max(0.0, min(1.0, p))
    if b > a:
        c.rect(a, y - 1, b, y + 1, fill=th.ACCENT, radius=1)
    c.text(160, 192, d.get("status", "Starting"), 8.5, "regular", th.FAINT, anchor="mm")
    c.text(160, 228, th.DISCLAIMER, 7.5, "regular", th.FAINT, anchor="mm")


def draw_ready(c, d, t):
    """Waiting for the trigger (no aiming preview): which print to put in, two numbered steps, the last answer."""
    top_bar(c, d)
    retake = d.get("retake")
    # left: the print card
    x0, y0, x1, y1 = PAD, 32, 146, 168
    c.rect(x0, y0, x1, y1, fill=th.SURFACE, radius=8)
    section_label(c, x0 + 12, y0 + 18, "Retake print" if retake else "Next print",
                  fill=th.ANSWER_COLOURS["retake"] if retake else th.FAINT)
    pid = d.get("print_id", "")
    size = 30
    while size > 13 and c.text_width(pid, size, "semibold") > x1 - x0 - 24:
        size -= 1
    c.text(x0 + 12, y0 + 56, pid, size, "semibold", th.TEXT, anchor="ls")
    c.line(x0 + 12, y0 + 76, x1 - 12, y0 + 76, th.LINE)
    last = d.get("last")
    section_label(c, x0 + 12, y0 + 96, "Last answer")
    if last:
        col = th.ANSWER_COLOURS[last["answer"]]
        icon(c, last["answer"], x0 + 18, y0 + 113, 6, col)
        c.text(x0 + 29, y0 + 113.5, th.ANSWER_WORDS[last["answer"]], 9.5, "semibold", col, anchor="lm")
        c.text(x1 - 12, y0 + 113.5, last["print_id"], 9.5, "medium", th.MUTED, anchor="rm")
    else:
        c.text(x0 + 12, y0 + 113.5, "None yet", 9.5, "regular", th.FAINT, anchor="lm")
    # right: what to do, as numbered steps
    x = 160
    c.text(x, 52, "Ready", 18, "semibold", th.TEXT, anchor="ls")
    steps = (("Place print in model eye", 76),
             ("Press TRIGGER to capture" if not retake else "Check focus, capture again", 108))
    for i, (s, y) in enumerate(steps):
        c.circle(x + 7, y + 1, 7, outline=th.LINE, width=1)
        c.text(x + 7, y + 1.3, str(i + 1), 8, "semibold", th.MUTED, anchor="mm")
        for j, ln in enumerate(c.wrap(s, 310 - x - 20, 9.5, "regular")[:2]):
            c.text(x + 20, y + 1 + 13 * j, ln, 9.5, "regular", th.TEXT, anchor="lm")
    hint(c, x, 156, "HOLD FOCUS", "menu")
    c.text(x, 204, th.DISCLAIMER, 7.5, "regular", th.FAINT, anchor="ls")
    softkeys(c, left=("FOCUS", "Summary"), right=("TRIGGER", "Capture"))


STAGES = [("capture", "Photo taken"), ("prepare", "Photo prepared"), ("analyse", "Reading the retina")]


def draw_analysing(c, d, t):
    """While the worker thread shoots and scores: the photo (once prepared), the three steps, a time bar."""
    top_bar(c, d, right=d.get("print_id", ""))
    x0, y0, size = PAD, 32, 136
    photo = d.get("photo")
    photo_tile(c, photo, x0, y0, size)
    if photo is None:                                    # nothing yet: a dim mark in the empty tile
        logo_mark(c, x0 + size / 2, y0 + size / 2, 13, colour=th.LINE)
    expected, elapsed = d.get("expected"), max(0.0, d.get("elapsed", 0.0) or 0.0)
    c.rect(x0, y0 + size + 10, x0 + size, y0 + size + 12, fill=th.SURFACE_2, radius=1)
    if expected:
        k = min(1.0, elapsed / expected)
        c.rect(x0, y0 + size + 10, x0 + size * k, y0 + size + 12, fill=th.ACCENT, radius=1)
        c.text(x0, y0 + size + 24, f"{elapsed:.1f} s", 8, "medium", th.MUTED, anchor="lm")
        c.text(x0 + size, y0 + size + 24, f"usually {expected:.1f} s", 8, "regular", th.FAINT, anchor="rm")
    x = 160
    c.text(x, 52, "Analysing", 18, "semibold", th.TEXT, anchor="ls")
    stage = d.get("stage", "capture")
    keys = [k for k, _ in STAGES]
    idx = keys.index(stage) if stage in keys else 0
    for i, (key, label) in enumerate(STAGES):
        if key == "capture" and d.get("auto_shot"):
            label = "Auto-captured"                      # the device took it itself (autocapture.py)
        y = 80 + i * 26
        if i < idx:                                      # done: a filled check
            icon(c, "clear", x + 7, y, 7, th.MUTED)
            col = th.MUTED
        elif i == idx:                                   # now: a small spinner (a quarter arc going round)
            c.circle(x + 7, y, 6.5, outline=th.SURFACE_2, width=1.6)
            a = (t * 360) % 360
            c.d.arc(((x + 0.5) * S, (y - 6.5) * S, (x + 13.5) * S, (y + 6.5) * S), a, a + 90, fill=th.ACCENT,
                    width=int(1.6 * S))
            col = th.TEXT
        else:
            c.circle(x + 7, y, 6.5, outline=th.LINE, width=1)
            col = th.FAINT
        c.text(x + 20, y, label, 10, "medium", col, anchor="lm")
        if i < len(STAGES) - 1:                          # the thin line joining the steps
            c.line(x + 7, y + 9, x + 7, y + 17, th.LINE, 1)
    softkeys(c, note="Hold still · keep the print in place")


# The names under a marked photo (the bundle's marks.json has the long lower-case words for printed lists).
MARK_NAMES = {"MA": "Microaneurysms", "HE": "Haemorrhages", "EX": "Hard exudates", "SE": "Soft exudates"}


def draw_result(c, d, t):
    """One answer: the photo (with its heat map) on the left; the answer as icon + word, a plain sentence, and where
    the score sits on the CLEAR | UNSURE | REFER scale on the right."""
    r_ = d["result"]
    ans = r_["answer"]
    col = th.ANSWER_COLOURS[ans]
    cap = r_.get("capture") or {}
    top_bar(c, d, right=f"{r_['print_id']}{' · auto' if cap.get('mode') == 'auto' else ''} · "
                        f"{r_.get('seconds', 0):.1f} s")
    x0, y0, size = PAD, 30, 140
    # Lesion marks ("what it found": rings per kind) when the result carries them and they are switched on; else
    # the heat map ("where the model looked") when there is one; never on RETAKE (unreadable photo).
    marks = r_.get("marks") if d.get("show_marks", True) and ans != "retake" else None
    heat = r_.get("heat") if d.get("show_heat", True) and ans != "retake" and marks is None else None
    photo_tile(c, marks if marks is not None else heat if heat is not None else r_.get("photo"), x0, y0, size)
    if marks is not None:                                # the key under the photo: a coloured dot per kind found
        import heat_overlay
        kinds = list(r_.get("marks_kinds") or ())
        if not kinds:
            c.text(x0, y0 + size + 15, "No lesion marks", 7.5, "medium", th.MUTED, anchor="lm")
        names = MARK_NAMES if len(kinds) <= 2 else {k: k for k in kinds}     # short codes when many kinds
        xk = x0
        for k in kinds:
            c.circle(xk + 3, y0 + size + 15, 2.5, fill=heat_overlay.MARK_COLOURS[k])
            c.text(xk + 9, y0 + size + 15, names[k], 7.5, "medium", th.MUTED, anchor="lm")
            xk += 9 + c.text_width(names[k], 7.5, "medium") + 8
    elif heat is not None:                               # the key under the photo: low -> high evidence
        c.text(x0, y0 + size + 15, "Heat map", 7.5, "medium", th.MUTED, anchor="lm")
        c.heat_key(x0 + 48, x0 + size - 22, y0 + size + 15, h=4)
        c.text(x0 + size, y0 + size + 15, "high", 7, "regular", th.FAINT, anchor="rm")
    elif r_.get("photo") is not None:
        c.text(x0, y0 + size + 15, "Processed photo", 7.5, "medium", th.MUTED, anchor="lm")
    # right column: a coloured rule, the icon + word, the sentence
    x, xr = 162, th.W - PAD
    icon(c, ans, x + 9, 44, 9, col)
    word = th.ANSWER_WORDS[ans]
    size_w = 21
    while size_w > 14 and c.text_width(word, size_w, "bold") > xr - (x + 24):
        size_w -= 1
    c.text(x + 24, 44.5, word, size_w, "bold", col, anchor="lm")
    line = th.RETAKE_REASONS.get(r_.get("reason", ""), th.ANSWER_LINES["retake"]) if ans == "retake" \
        else th.ANSWER_LINES[ans]
    for i, ln in enumerate(c.wrap(line, xr - x, 10, "medium")[:2]):
        c.text(x, 73 + 13 * i, ln, 10, "medium", th.TEXT, anchor="ls")
    if ans == "retake":
        c.line(x, 102, xr, 102, th.LINE)
        section_label(c, x, 120, "What to do")
        for i, ln in enumerate(c.wrap("Check the print sits in the model eye and the focus bar is full, then "
                                      "photograph it again.", xr - x, 9, "regular")[:4]):
            c.text(x, 135 + 12.5 * i, ln, 9, "regular", th.MUTED, anchor="ls")
    elif r_.get("tiers") and r_.get("score") is not None:
        c.line(x, 102, xr, 102, th.LINE)
        section_label(c, x, 120, "Score")
        c.text(xr, 120, f"{r_['score']:+.2f}", 9, "medium", th.TEXT, anchor="rs")
        scale(c, x, xr, 140, r_["score"], r_["tiers"][0], r_["tiers"][1], col, ans)
        same = r_.get("views_same_side") or ""          # "8/8", "5/8"; "1/1" (one view) says nothing
        n_views = same.partition("/")[2]
        if r_.get("views_agree") is False:              # the 8 views fell on both sides of the cutoff
            icon(c, "warn", x + 5, 177, 5, th.ANSWER_COLOURS["unsure_refer"])
            c.text(x + 15, 177.5, "Views disagreed" + (f" ({same})" if same else ""), 8.5, "medium",
                   th.ANSWER_COLOURS["unsure_refer"], anchor="lm")
        elif r_.get("views_agree") is True and n_views.isdigit() and int(n_views) > 1:
            c.text(x, 177.5, f"Views agree ({same})", 8.5, "regular", th.MUTED, anchor="lm")
    pair = r_.get("pair")
    if pair and ans != "retake":                          # the person's other eye was read too: both together
        c.text(x, 191, "Both eyes", 8.5, "regular", th.MUTED, anchor="ls")
        c.text(x + c.text_width("Both eyes", 8.5, "regular") + 6, 191, th.ANSWER_WORDS[pair["answer"]], 8.5, "bold",
               th.ANSWER_COLOURS[pair["answer"]], anchor="ls")
    elif (cap.get("n") or 1) > 1 and ans != "retake":     # a burst: which frame was kept
        c.text(x, 191, f"Sharpest of {cap['n']} frames", 7.5, "regular", th.FAINT, anchor="ls")
    c.text(x, 204, th.DISCLAIMER, 7.5, "regular", th.FAINT, anchor="ls")
    if ans == "retake":
        softkeys(c, right=("TRIGGER", "Retake"), note="")
    else:
        softkeys(c, left=("FOCUS", "Retake"), right=("TRIGGER", "Next print"))


def draw_menu(c, d, t):
    """A grouped list (FOCUS moves, TRIGGER picks): rows with hairlines, the selected row lit with a check-free
    highlight and a chevron, as in iOS / Garmin settings lists."""
    top_bar(c, d, right="")
    c.text(PAD + 2, 44, d.get("title", "Menu"), 15, "semibold", th.TEXT, anchor="ls")
    items, sel = d.get("items", []), d.get("selected", 0)
    row = 27 if len(items) <= 5 else max(18, int(160 / max(1, len(items))))
    x0, x1, y0 = PAD, th.W - PAD, 54
    c.rect(x0, y0, x1, y0 + row * len(items), fill=th.SURFACE, radius=8)
    for i, item in enumerate(items):
        y = y0 + i * row
        if i == sel:
            top = 8 if i == 0 else 0
            bot = 8 if i == len(items) - 1 else 0
            c.d.rounded_rectangle((x0 * S, y * S, x1 * S, (y + row) * S), radius=max(top, bot) * S,
                                  fill=th.SURFACE_2,
                                  corners=(bool(top), bool(top), bool(bot), bool(bot)) if (top or bot) else None)
            c.rect(x0, y + 5, x0 + 3, y + row - 5, fill=th.ACCENT, radius=1.5)
            # chevron
            cx, cy = x1 - 14, y + row / 2
            c.line(cx - 2.5, cy - 4, cx + 1.5, cy, th.MUTED, 1.3)
            c.line(cx + 1.5, cy, cx - 2.5, cy + 4, th.MUTED, 1.3)
        elif i > 0 and i != sel + 1:
            c.line(x0 + 14, y, x1, y, th.LINE)
        c.text(x0 + 14, y + row / 2, item, 10.5, "medium", th.TEXT if i == sel else th.MUTED, anchor="lm")
    softkeys(c, left=("FOCUS", "Next"), right=("TRIGGER", "Select"))


def draw_summary(c, d, t):
    """This session: how many of each answer (one column each, Oura-style big numbers under small labels), a bar of
    the shares, and the average time per photo."""
    top_bar(c, d, right=d.get("session", ""))
    n = d.get("count", 0)
    c.text(PAD + 2, 44, "Session", 15, "semibold", th.TEXT, anchor="ls")
    avg = d.get("avg_seconds")
    c.text(th.W - PAD, 44, f"{n} photo{'s' if n != 1 else ''}" + (f" · {avg:.1f} s each" if avg else ""), 9,
           "regular", th.MUTED, anchor="rs")
    counts = d.get("counts", {})
    keys = ("clear", "refer", "unsure_refer", "retake")
    x0, x1, y0, y1 = PAD, th.W - PAD, 54, 140
    c.rect(x0, y0, x1, y1, fill=th.SURFACE, radius=8)
    w = (x1 - x0) / 4
    for i, k in enumerate(keys):
        cx0 = x0 + i * w
        col = th.ANSWER_COLOURS[k]
        if i:
            c.line(cx0, y0 + 12, cx0, y1 - 12, th.LINE)
        icon(c, k, cx0 + 17, y0 + 18, 5.5, col)
        section_label(c, cx0 + 27, y0 + 21, th.ANSWER_WORDS[k], fill=col)
        c.text(cx0 + 12, y1 - 18, str(counts.get(k, 0)), 28, "medium", th.TEXT, anchor="ls")
    # one bar with each answer's share of the session
    total = sum(counts.get(k, 0) for k in keys)
    by, bx = 160, x0
    section_label(c, x0, by - 6, "Share of photos")
    c.rect(x0, by, x1, by + 6, fill=th.SURFACE_2, radius=3)
    if total:
        for k in keys:
            ww = (x1 - x0) * counts.get(k, 0) / total
            if ww >= 1:
                c.rect(bx + 0.6, by, bx + ww - 0.6, by + 6, fill=th.ANSWER_COLOURS[k], radius=1.5)
            bx += ww
    c.text(PAD, 204, th.DISCLAIMER, 7.5, "regular", th.FAINT, anchor="ls")
    softkeys(c, right=("TRIGGER", "Back"))


def draw_message(c, d, t):
    """Something to tell the user: not set up, camera missing, quit?, shutting down."""
    tone = d.get("tone", "info")
    col = {"error": th.ANSWER_COLOURS["refer"], "warn": th.ANSWER_COLOURS["unsure_refer"]}.get(tone, th.ACCENT)
    top_bar(c, d, right="")
    x = PAD + 4
    icon(c, {"error": "error", "warn": "warn"}.get(tone, "info"), x + 11, 50, 11, col)
    c.text(x + 30, 50.5, d.get("title", ""), 15, "semibold", th.TEXT, anchor="lm")
    y = 86
    for para in d.get("lines", []):
        for ln in c.wrap(para, th.W - 2 * x, 10, "regular"):
            if y > 196:
                break
            c.text(x, y, ln, 10, "regular", th.MUTED, anchor="ls")
            y += 15
        y += 5
    hint_ = d.get("hint")
    if hint_ and d.get("confirm"):                      # a yes / no question: FOCUS = no, TRIGGER = yes
        softkeys(c, left=("FOCUS", "Cancel"), right=(hint_[0], hint_[1].capitalize()))
    elif hint_:
        key, label = hint_
        if key == "TRIGGER":
            softkeys(c, right=(key, label.capitalize()), note=None)
        else:
            softkeys(c, left=(key, label.capitalize()))
    else:
        softkeys(c, note=d.get("footer", th.DISCLAIMER))


SCREENS = {"boot": draw_boot, "ready": draw_ready, "analysing": draw_analysing, "result": draw_result,
           "menu": draw_menu, "summary": draw_summary, "message": draw_message}


def render(name, data, t=0.0):
    """Draw screen `name` with `data` at time t -> a 320 x 240 RGB picture."""
    if name == "aim":                    # the live aiming preview draws itself (cached parts, a live picture)
        from . import aim
        return aim.render(data, t)
    c = Canvas()
    SCREENS[name](c, data, t)
    return c.finish()


# ---------------------------------------------------------------------------------------------------------
# Example data for every screen: `aetheris_ui.py render` draws these (previews, design work, the check)
# ---------------------------------------------------------------------------------------------------------

def samples(photo_for, heat_for=None, marks_for=None):
    """[(file name, screen, data, t)] for previews. photo_for(answer) -> a PIL photo (engines.demo_photo);
    heat_for(photo) -> that photo with a (pretend) heat map over it (engines.demo_heat), or None;
    marks_for(photo) -> (that photo with pretend lesion rings, kinds) (engines.demo_marks): adds two more samples,
    a result with lesion marks and one with the both-eyes answer."""
    tiers = (-0.40, 0.55)
    def res(ans, score, reason="", pid="S017", secs=1.8, agree=True):
        photo = photo_for(ans)
        return {"result": {"answer": ans, "score": score, "reason": reason, "print_id": pid, "seconds": secs,
                           "tiers": tiers, "photo": photo, "views_agree": agree,
                           "heat": heat_for(photo) if heat_for else None,
                           "views_same_side": "8/8" if agree else "5/8"}, "count": 17}
    extra = []
    if marks_for:
        marked = res("refer", 2.31, pid="P012-L")
        marked["result"]["marks"], marked["result"]["marks_kinds"] = marks_for(marked["result"]["photo"])
        both = res("unsure_refer", 0.21, pid="P012-R")
        both["result"]["pair"] = {"answer": "refer", "score": 0.84, "fellow_answer": "refer", "with": "P012-L_1"}
        extra = [("22_result_marks", "result", marked, 0), ("23_result_both_eyes", "result", both, 0)]
    return [
        ("01_boot", "boot", {"status": "Loading the model"}, 0.9),
        ("02_ready", "ready", {"print_id": "S018", "count": 17,
                               "last": {"print_id": "S017", "answer": "refer"}}, 0.6),
        ("03_analysing", "analysing", {"print_id": "S018", "stage": "analyse", "photo": photo_for("refer"),
                                       "elapsed": 1.2, "expected": 1.8, "count": 17}, 0.35),
        ("04_result_refer", "result", res("refer", 2.31), 0),
        ("05_result_clear", "result", res("clear", -1.62, pid="S018"), 0),
        ("06_result_unsure", "result", res("unsure_refer", 0.21, pid="S019", agree=False), 0),
        ("07_result_retake", "result", res("retake", 0.0, reason="low_detail", pid="S020"), 0),
        ("08_ready_retake", "ready", {"print_id": "S020", "retake": True, "count": 20,
                                      "last": {"print_id": "S020", "answer": "retake"}}, 1.4),
        ("09_menu", "menu", {"items": ["Session summary", "Skip to next print", "Heat map: on", "Shut down",
                                       "Close menu"],
                             "selected": 0}, 0),
        ("10_summary", "summary", {"counts": {"clear": 9, "refer": 6, "unsure_refer": 3, "retake": 2},
                                   "count": 20, "avg_seconds": 1.8, "session": "session 2026-12-07"}, 0),
        ("11_not_set_up", "message", {"tone": "warn", "title": "Rig not set up",
                                      "lines": ["No site.json in sites/rig_site1.",
                                                "Run rig/pi_screen.py setup with 200 set-up prints first "
                                                "(rig/PI_SETUP.md)."],
                                      "hint": ("HOLD FOCUS", "menu")}, 0),
    ] + extra                                # the newer samples last, so the older files keep their numbers
