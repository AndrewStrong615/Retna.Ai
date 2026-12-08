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

    def photo_disc(self, photo, cx, cy, r):
        """The processed fundus photo (square, black outside the eye) shown as a disc of radius r."""
        size = int(2 * r * S)
        pic = photo.convert("RGB").resize((size, size), Image.Resampling.LANCZOS)
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
        self.img.paste(pic, (int((cx - r) * S), int((cy - r) * S)), mask)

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
# ---------------------------------------------------------------------------------------------------------

def logo_mark(c, cx, cy, r, colour=th.ACCENT, t=None):
    """The Aetheris mark: an outer ring (the halo), a thin inner ring (the iris) and a pupil dot."""
    c.circle(cx, cy, r, outline=colour, width=max(1.2, r * 0.09))
    c.circle(cx, cy, r * 0.58, outline=mix(colour, th.BG, 0.45), width=max(1, r * 0.05))
    c.circle(cx, cy, r * 0.2, fill=colour)
    if t is not None:                                # a slow orbiting spark on the outer ring
        a = math.radians((t * 90) % 360)
        c.circle(cx + r * math.cos(a), cy + r * math.sin(a), max(1.6, r * 0.1), fill=th.TEXT)


def top_bar(c, d, right=None):
    """Brand on the left; on the right the print id and how many photos this session (or `right`)."""
    logo_mark(c, 17, 15, 6)
    c.text(29, 15, th.BRAND, 9.5, "semibold", th.MUTED, anchor="lm", tracking=2.2)
    if right is None:
        n = d.get("count", 0)
        right = f"{n} photo{'s' if n != 1 else ''}" if n else d.get("mode", "")
    if right:
        c.text(308, 15, right, 9.5, "medium", th.FAINT, anchor="rm")


def footer(c, text=th.DISCLAIMER):
    c.line(12, 220, 308, 220, th.LINE)
    c.text(160, 230.5, text, 8.5, "regular", th.FAINT, anchor="mm")


def hint(c, x, y, key, label, anchor="l"):
    """A small key cap ('TRIGGER' / 'FOCUS') and what it does."""
    w = c.text_width(key, 7, "semibold") + 8
    x0 = x if anchor == "l" else x - w - 4 - c.text_width(label, 9, "medium")
    c.rect(x0, y - 6.5, x0 + w, y + 6.5, outline=th.FAINT, width=0.8, radius=3)
    c.text(x0 + w / 2, y + 0.3, key, 7, "semibold", th.MUTED, anchor="mm")
    c.text(x0 + w + 5, y, label, 9, "medium", th.MUTED, anchor="lm")


def gauge(c, x0, x1, y, score, t_sick, t_healthy, colour):
    """Where the score sits: clear zone | unsure zone | refer zone (the conformal tier cutoffs), and a marker."""
    lo, hi = t_sick - 2.0, t_healthy + 2.0
    def px(v):
        return x0 + (min(max(v, lo), hi) - lo) / (hi - lo) * (x1 - x0)
    a, b = px(t_sick), px(t_healthy)
    zc, zu, zr = (mix(th.ANSWER_COLOURS[k], th.BG, 0.62) for k in ("clear", "unsure_refer", "refer"))
    c.rect(x0, y - 2, a - 1, y + 2, fill=zc, radius=2)
    c.rect(a + 1, y - 2, b - 1, y + 2, fill=zu, radius=1)
    c.rect(b + 1, y - 2, x1, y + 2, fill=zr, radius=2)
    m = px(score)
    c.circle(m, y, 5.5, fill=th.BG)
    c.circle(m, y, 4.2, fill=colour)
    c.circle(m, y, 1.6, fill=th.BG)
    c.text(x0, y + 11, "clear", 7.5, "medium", th.FAINT, anchor="lm")
    c.text(x1, y + 11, "refer", 7.5, "medium", th.FAINT, anchor="rm")


# ---------------------------------------------------------------------------------------------------------
# The screens
# ---------------------------------------------------------------------------------------------------------

def draw_boot(c, d, t):
    """Start-up: the mark, the wordmark, and what is loading."""
    logo_mark(c, 160, 82, 30, t=t)
    c.text(160, 140, th.BRAND, 22, "semibold", th.TEXT, anchor="mm", tracking=7)
    c.text(160, 163, "Retinal screening · bench demo", 9.5, "regular", th.MUTED, anchor="mm")
    # an indeterminate progress line: a short bright segment sliding along a track
    c.rect(110, 192, 210, 194, fill=th.LINE, radius=1)
    p = d.get("progress")
    if p is None:
        k = (t * 0.8) % 1.0
        a, b = 110 + max(0, k * 130 - 30), 110 + min(100, k * 130)
    else:
        a, b = 110, 110 + 100 * max(0.0, min(1.0, p))
    if b > a:
        c.rect(a, 192, b, 194, fill=th.ACCENT, radius=1)
    c.text(160, 207, d.get("status", "Starting"), 8.5, "regular", th.FAINT, anchor="mm")


def draw_ready(c, d, t):
    """Waiting for the trigger: which print to put in, a breathing ring, the last answer."""
    top_bar(c, d)
    cx, cy, r = 98, 118, 62
    breathe = 0.5 + 0.5 * math.sin(t * 2.2)
    c.circle(cx, cy, r + 7, outline=mix(th.BG, th.ACCENT, 0.10 + 0.12 * breathe), width=1)
    c.circle(cx, cy, r, outline=th.LINE, width=2)
    a = (t * 70) % 360
    c.arc(cx, cy, r, a, a + 70, th.ACCENT, width=2)
    c.circle(cx, cy, r - 10, fill=th.SURFACE)
    retake = d.get("retake")
    c.text(cx, cy - 17, "RETAKE" if retake else "NEXT PRINT", 7.5, "semibold",
           th.ANSWER_COLOURS["retake"] if retake else th.MUTED, anchor="mm", tracking=1.2)
    pid = d.get("print_id", "")
    size = 24 if len(pid) <= 5 else max(13, 24 - 2.2 * (len(pid) - 5))
    c.text(cx, cy + 4, pid, size, "semibold", th.TEXT, anchor="mm")
    # right column: what to do
    x = 186
    c.text(x, 76, "Ready", 22, "semibold", th.TEXT, anchor="ls")
    c.text(x, 96, "Put the print in the model", 9.5, "regular", th.MUTED, anchor="ls")
    c.text(x, 109, "eye, then press the trigger.", 9.5, "regular", th.MUTED, anchor="ls")
    hint(c, x, 136, "TRIGGER", "capture")
    hint(c, x, 156, "HOLD FOCUS", "menu")
    last = d.get("last")
    if last:
        col = th.ANSWER_COLOURS[last["answer"]]
        c.rect(x - 2, 178, 308, 204, fill=th.SURFACE, radius=7)
        c.circle(x + 9, 191, 3.5, fill=col)
        c.text(x + 18, 191, f"{last['print_id']}", 9.5, "medium", th.MUTED, anchor="lm")
        c.text(302, 191, th.ANSWER_WORDS[last["answer"]], 9.5, "semibold", col, anchor="rm")
    footer(c)


STAGES = [("capture", "Photo taken"), ("prepare", "Prepared"), ("analyse", "Reading the retina")]


def draw_analysing(c, d, t):
    """While the worker thread shoots and scores: the photo (once prepared) inside a spinning arc, and the steps."""
    top_bar(c, d, right=d.get("print_id", ""))
    cx, cy, r = 98, 118, 66
    photo = d.get("photo")
    if photo is not None:
        c.photo_disc(photo, cx, cy, r - 6)
    else:                                            # no picture yet: a dark disc with the mark, dimmed
        c.circle(cx, cy, r - 6, fill=th.SURFACE)
        logo_mark(c, cx, cy, 18, colour=th.FAINT)
    c.circle(cx, cy, r, outline=th.LINE, width=2.5)
    a = (t * 300) % 360
    sweep = 60 + 50 * (0.5 + 0.5 * math.sin(t * 3))
    c.arc(cx, cy, r, a, a + sweep, th.ACCENT, width=2.5)
    x = 186
    c.text(x, 70, "Analysing", 20, "semibold", th.TEXT, anchor="ls")
    stage = d.get("stage", "capture")
    idx = [k for k, _ in STAGES].index(stage) if stage in [k for k, _ in STAGES] else 0
    for i, (_, label) in enumerate(STAGES):
        y = 96 + i * 22
        if i < idx:                                   # done: a check mark
            c.circle(x + 5, y, 5, fill=mix(th.ACCENT, th.BG, 0.75))
            c.line(x + 2.6, y + 0.2, x + 4.4, y + 2.1, th.ACCENT, 1.3)
            c.line(x + 4.4, y + 2.1, x + 7.6, y - 2.0, th.ACCENT, 1.3)
            col = th.MUTED
        elif i == idx:                                # now: a pulsing dot
            k = 0.5 + 0.5 * math.sin(t * 6)
            c.circle(x + 5, y, 5, outline=th.ACCENT, width=1)
            c.circle(x + 5, y, 1.5 + 1.5 * k, fill=th.ACCENT)
            col = th.TEXT
        else:
            c.circle(x + 5, y, 5, outline=th.FAINT, width=1)
            col = th.FAINT
        c.text(x + 16, y, label, 10, "medium", col, anchor="lm")
    expected, elapsed = d.get("expected"), d.get("elapsed", 0.0)
    if expected:                                       # a thin time bar: elapsed vs the usual seconds per photo
        elapsed = max(0.0, elapsed)
        k = min(1.0, elapsed / expected)
        c.rect(x, 172, 308, 174, fill=th.LINE, radius=1)
        c.rect(x, 172, x + (308 - x) * k, 174, fill=mix(th.ACCENT, th.BG, 0.35), radius=1)
        c.text(x, 186, f"{elapsed:.1f} s", 8.5, "medium", th.FAINT, anchor="lm")
        c.text(308, 186, f"usually {expected:.1f} s", 8.5, "regular", th.FAINT, anchor="rm")
    c.text(x, 204, "Hold still", 9, "regular", th.FAINT, anchor="lm")
    footer(c)


def draw_result(c, d, t):
    """One answer: the photo in a ring of the answer's colour, the word, a plain sentence, where the score sits."""
    r_ = d["result"]
    ans = r_["answer"]
    col = th.ANSWER_COLOURS[ans]
    top_bar(c, d, right=f"{r_['print_id']} · {r_.get('seconds', 0):.1f} s")
    cx, cy, r = 98, 118, 66
    c.glow(cx, cy, r, col, 0.30)
    # The heat map ("where the model looked") over the photo when there is one; never on RETAKE (unreadable photo).
    heat = r_.get("heat") if d.get("show_heat", True) and ans != "retake" else None
    if heat is not None:
        c.photo_disc(heat, cx, cy, r - 5)
    elif r_.get("photo") is not None:
        c.photo_disc(r_["photo"], cx, cy, r - 5)
    else:
        c.circle(cx, cy, r - 5, fill=th.SURFACE)
    c.circle(cx, cy, r, outline=col, width=3)
    if heat is not None:                                 # a tiny key under the photo: low -> full evidence
        c.heat_key(cx - 34, cx + 34, cy + r + 13)
        c.text(cx, cy + r + 24, "where it looked", 7, "medium", th.FAINT, anchor="mm")
    x = 186
    word = th.ANSWER_WORDS[ans]
    size = 30
    while size > 18 and c.text_width(word, size, "bold") > 304 - x:   # UNSURE / RETAKE: shrink to fit
        size -= 1
    c.text(x, 76, word, size, "bold", col, anchor="ls")
    line = th.RETAKE_REASONS.get(r_.get("reason", ""), th.ANSWER_LINES["retake"]) if ans == "retake" \
        else th.ANSWER_LINES[ans]
    for i, ln in enumerate(c.wrap(line, 308 - x, 11, "medium")[:2]):
        c.text(x, 96 + 15 * i, ln, 11, "medium", th.TEXT, anchor="ls")
    if ans == "retake":
        c.text(x, 136, "Photograph this print again.", 9, "regular", th.MUTED, anchor="ls")
    elif r_.get("tiers") and r_.get("score") is not None:
        c.text(x, 128, "SCORE", 6.5, "semibold", th.FAINT, anchor="ls", tracking=0.8)
        if r_.get("views_agree") is False:          # the 8 views fell on both sides of the cutoff
            c.text(247, 151, "views disagreed", 7.5, "medium", col, anchor="mm")
        c.text(308, 128, f"{r_['score']:+.2f}", 8.5, "medium", th.MUTED, anchor="rs")
        gauge(c, x, 308, 139, r_["score"], r_["tiers"][0], r_["tiers"][1], col)
    if ans == "retake":
        hint(c, x, 176, "TRIGGER", "retake")
    else:
        hint(c, x, 176, "TRIGGER", "next print")
        hint(c, x, 197, "FOCUS", "retake this one")
    footer(c)


def draw_menu(c, d, t):
    """A short list: FOCUS moves, TRIGGER picks."""
    top_bar(c, d, right="")
    c.text(24, 52, d.get("title", "Menu"), 18, "semibold", th.TEXT, anchor="ls")
    items, sel = d.get("items", []), d.get("selected", 0)
    for i, item in enumerate(items):
        y = 76 + i * 30
        if i == sel:
            c.rect(16, y, 304, y + 24, fill=th.SURFACE, outline=mix(th.ACCENT, th.BG, 0.4), width=1, radius=8)
            c.circle(30, y + 12, 3, fill=th.ACCENT)
        c.text(42, y + 12, item, 11.5, "medium", th.TEXT if i == sel else th.MUTED, anchor="lm")
    footer(c, "FOCUS  next item     ·     TRIGGER  choose")


def draw_summary(c, d, t):
    """This session: how many of each answer, and the average time per photo."""
    top_bar(c, d, right=d.get("session", ""))
    n = d.get("count", 0)
    c.text(24, 54, "Session", 18, "semibold", th.TEXT, anchor="ls")
    avg = d.get("avg_seconds")
    c.text(296, 54, f"{n} photo{'s' if n != 1 else ''}" + (f" · {avg:.1f} s each" if avg else ""), 9.5,
           "regular", th.MUTED, anchor="rs")
    counts = d.get("counts", {})
    for i, k in enumerate(("clear", "refer", "unsure_refer", "retake")):
        x0 = 16 + i * 74
        col = th.ANSWER_COLOURS[k]
        c.rect(x0, 72, x0 + 68, 160, fill=th.SURFACE, radius=10)
        c.rect(x0 + 12, 82, x0 + 30, 85, fill=col, radius=1.5)
        c.text(x0 + 12, 124, str(counts.get(k, 0)), 30, "semibold", th.TEXT, anchor="ls")
        c.text(x0 + 12, 146, th.ANSWER_WORDS[k], 8, "semibold", col, anchor="ls", tracking=1)
    hint(c, 24, 190, "TRIGGER", "back")
    footer(c)


def draw_message(c, d, t):
    """Something to tell the user: not set up, camera missing, shutting down."""
    tone = d.get("tone", "info")
    col = {"error": th.ANSWER_COLOURS["refer"], "warn": th.ANSWER_COLOURS["unsure_refer"]}.get(tone, th.ACCENT)
    top_bar(c, d, right="")
    c.circle(44, 66, 17, outline=col, width=2)
    c.text(44, 66.5, "!" if tone in ("error", "warn") else "i", 17, "bold", col, anchor="mm")
    c.text(72, 66, d.get("title", ""), 15, "semibold", th.TEXT, anchor="lm")
    y = 102
    for para in d.get("lines", []):
        for ln in c.wrap(para, 280, 10, "regular"):
            if y > 196:
                break
            c.text(24, y, ln, 10, "regular", th.MUTED, anchor="ls")
            y += 15
        y += 4
    if d.get("hint"):
        key, label = d["hint"]
        hint(c, 24, 206, key, label)
    else:
        footer(c, d.get("footer", th.DISCLAIMER))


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

def samples(photo_for, heat_for=None):
    """[(file name, screen, data, t)] for previews. photo_for(answer) -> a PIL photo (engines.demo_photo);
    heat_for(photo) -> that photo with a (pretend) heat map over it (engines.demo_heat), or None."""
    tiers = (-0.40, 0.55)
    def res(ans, score, reason="", pid="S017", secs=1.8, agree=True):
        photo = photo_for(ans)
        return {"result": {"answer": ans, "score": score, "reason": reason, "print_id": pid, "seconds": secs,
                           "tiers": tiers, "photo": photo, "views_agree": agree,
                           "heat": heat_for(photo) if heat_for else None}, "count": 17}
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
    ]
