"""
Aetheris device UI: the handheld's 2-inch screen and its two buttons (TRIGGER, FOCUS), on top of rig/pi_screen.py.

    ready -> TRIGGER -> analysing (~1.8 s on the Pi 4) -> CLEAR / REFER / UNSURE / RETAKE -> TRIGGER -> next print

Every answer is rig/pi_screen.py's own (same crop, preprocessing, model, quality gate and three answers); the UI
only shows it and writes the same answers.csv / rig_log.csv as `pi_screen.py live`. Bench demo on PRINTS in a model
eye: not a diagnosis, never for a real person's eye.

Commands:
  demo    no model, no camera, no files: made-up retina pictures and answers with the real timing. Try the UI on any
          computer (a desktop window; keys: Space = TRIGGER, F = FOCUS, M = hold FOCUS / menu, Q = quit):
              python rig/aetheris_ui.py demo
  run     the real screener: a set-up rig (pi_screen.py setup) and locked camera settings (capture.py):
              python rig/aetheris_ui.py run --site sites/rig_site1 --settings rig_settings.json --display lcd
          before the camera arrives, a pretend camera from saved frames (`--fake`, as capture.py):
              python rig/aetheris_ui.py run --site sites/rig_site1 --settings rig_settings.json --fake frames/session1
  --web   (demo and run) also the results page on the home network: http://<Pi>:8080/ on a phone or laptop shows
          each answer with its photo and lets you pick the eye (left / right) for the next shot (rig/results_web.py,
          page: src/screenings.html):
              python rig/aetheris_ui.py run --site sites/rig_site1 --settings rig_settings.json --display lcd --web
  render  every screen as a PNG (2x) + one contact sheet: previews, and for working on the design without a Pi
              python rig/aetheris_ui.py render --out ui_previews
  halo    the lit ring alone (halo.py): `--gif halo.gif` / `--sheet halo.png` previews, or every pattern in turn on
          the real strip as a wiring test (`--halo spi`, rig/PI_SETUP.md section 9)
  fonts   which font files the UI found (Inter looks best: `sudo apt install fonts-inter` on the Pi)
  check   CPU checks: screens, buttons, the LCD driver's bytes (pretend SPI), and the whole flow with a pretend model
          and the pretend camera (also run by selftest.py)

Displays (--display): window (desktop, default), lcd (the SPI LCD), png (writes the current screen to --png-out).
On the Pi with the LCD, the buttons are on GPIO (--buttons gpio, the default with --display lcd); `--buttons terminal`
reads Enter / f / m / q from the shell instead (Raspberry Pi Connect, before the buttons are wired).

Pins (BCM; rig/PI_SETUP.md has the wiring table): LCD DC 25, RST 27, BL 18, SPI0 CE0; TRIGGER 5, FOCUS 6;
white LED 12 (capture.py's WHITE_PIN, moved from 27, which the LCD's reset uses); halo strip data GPIO20 (SPI1 MOSI).
Halo (--halo): off by default; `spi` = the LED strip, `preview` = the ring drawn beside the screen (no hardware).
"""

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

from aetheris import buttons as btn  # noqa: E402
from aetheris import displays, engines, halo as halo_mod, screens, theme  # noqa: E402
from aetheris.app import App, next_print_id, power_off, run  # noqa: E402


# ---------------------------------------------------------------------------------------------------------
# Building the pieces from the command line
# ---------------------------------------------------------------------------------------------------------

def make_display(args):
    if args.display == "window":
        try:
            return displays.WindowDisplay(scale=args.scale)
        except Exception as e:                     # no Tk, or no desktop (e.g. over ssh)
            raise SystemExit(f"Cannot open a window ({type(e).__name__}: {e}). Use --display png --png-out "
                             f"screen.png, or --display lcd on the Pi.")
    if args.display == "lcd":
        return displays.ST7789Display(dc=args.lcd_dc, rst=args.lcd_rst, bl=args.lcd_bl, speed_hz=args.lcd_mhz * 1e6,
                                      rotate=args.lcd_rotate, invert=not args.lcd_no_invert, bgr=args.lcd_bgr,
                                      brightness=args.brightness)
    return displays.PngDisplay(args.png_out, scale=args.scale)


def make_inputs(args, display):
    choice = args.buttons or ("gpio" if args.display == "lcd" else "window" if args.display == "window"
                              else "terminal")
    sources = []
    if isinstance(display, displays.WindowDisplay):
        sources.append(display)                    # the window's keyboard always works
    if choice == "gpio":
        sources.append(btn.GpioButtons(args.trigger_pin, args.focus_pin))
    elif choice == "terminal":
        sources.append(btn.TerminalButtons())
    return btn.Inputs(*sources)


def start_web(args, folder):
    """--web: the results page (src/screenings.html) on the home network, fed by the app (rig/results_web.py)."""
    if args.web is None:
        return None
    import results_web
    try:
        return results_web.ResultsWeb(folder, port=args.web).start()
    except OSError as e:                         # port taken (another screener still running?): the device goes on
        print(f"Results page not started ({e}); is another screener using port {args.web}?")
        return None


def make_halo(args, preview=None):
    """The lit ring (halo.py): 'spi' = the real LED strip, 'preview' = drawn beside the screen, 'off' = none."""
    choice = preview or args.halo
    if choice == "off":
        return None
    strip = None
    if choice == "spi":
        bus, dev = (int(v) for v in args.halo_spi.split("."))
        strip = halo_mod.SpiStrip(bus, dev, order=args.halo_order)
    return halo_mod.Halo(strip=strip, n=args.halo_leds, brightness=args.halo_brightness, fps=args.halo_fps,
                         first_deg=args.halo_first_deg, reverse=args.halo_reverse, max_ma=args.halo_max_ma)


def go(engine, args, mode, web_folder):
    import signal
    display = make_display(args)
    halo = make_halo(args)
    inputs = make_inputs(args, display)
    if halo is not None and halo.strip is None:              # preview: the ring drawn beside the screen
        display = halo_mod.HaloPreviewDisplay(display, halo)
    web = start_web(args, web_folder)
    app = App(engine, first_id=args.first, names=args.names, allow_shutdown=args.allow_shutdown, mode=mode, web=web)
    # `systemctl stop` sends SIGTERM: treat it like Ctrl-C, so the LED, camera and backlight are switched off.
    signal.signal(signal.SIGTERM, lambda *a: (_ for _ in ()).throw(KeyboardInterrupt()))
    try:
        why = run(app, display, inputs, fps=args.fps, halo=halo.start() if halo is not None else None,
                  redraw_always=halo is not None and halo.strip is None)
    except KeyboardInterrupt:
        print("Stopped.")
        return
    finally:
        if web is not None:
            web.close()
    if why == "shutdown":
        power_off()


def cmd_demo(args):
    import tempfile
    go(engines.DemoEngine(photos=args.photos, seconds=args.seconds), args, "demo",
       os.path.join(tempfile.gettempdir(), "aetheris_demo_web"))


def cmd_run(args):
    import capture
    engine = engines.RigEngine(args.site, args.settings, out=args.out, fake=args.fake,
                               white_pin=args.white_pin or capture.WHITE_PIN, threads=args.threads)
    go(engine, args, "pretend camera" if args.fake else "", os.path.join(engine.out, "web"))


def record_demo(path, scale=2, fps=12, halo=None):
    """An animated GIF of a demo session (real timing): boot, ready, a REFER, a CLEAR, an UNSURE, a RETAKE + retake,
    then the summary. Takes ~25 s: the demo engine waits as long as the Pi would.
    halo (a strip-less halo.Halo): the ring is drawn beside the screen."""
    import time
    from PIL import Image
    app = App(engines.DemoEngine(seconds=1.8), first_id="S017")
    # (seconds after start, button)
    script = [(2.4, "trigger"), (6.6, "trigger"), (7.8, "trigger"), (12.0, "trigger"), (13.2, "trigger"),
              (17.4, "trigger"), (18.6, "trigger"), (22.8, "trigger"), (27.0, "focus")]
    end, frames, t0 = 29.0, [], time.monotonic()
    while True:
        now = time.monotonic()
        t = now - t0
        if t > end:
            break
        while script and script[0][0] <= t:
            app.handle(script.pop(0)[1])
        app.update()
        img = app.render(now)
        if halo is not None:
            halo.set_view(app.screen, app.data, now)
            img = halo_mod.side_by_side(img, halo_mod.draw_ring(halo.frame(now), halo.ang, halo.brightness,
                                                                label=halo.describe()))
        frames.append(img.resize((img.width * scale, img.height * scale), Image.Resampling.LANCZOS))
        time.sleep(max(0.0, 1.0 / fps - (time.monotonic() - now)))
    pal = [f.quantize(colors=128, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE) for f in frames]
    pal[0].save(path, save_all=True, append_images=pal[1:], duration=int(1000 / fps), loop=0, optimize=True)
    return len(frames)


def cmd_render(args):
    from PIL import Image
    os.makedirs(args.out, exist_ok=True)
    shots = []
    for name, screen, data, t in screens.samples(lambda a: engines.demo_photo(a)):
        img = screens.render(screen, data, t)
        big = img.resize((img.width * args.scale, img.height * args.scale), Image.Resampling.LANCZOS)
        big.save(os.path.join(args.out, f"{name}.png"))
        shots.append(big)
    # one contact sheet, 3 across, on a dark grey
    w, h, pad, cols = shots[0].width, shots[0].height, 16, 3
    rows = (len(shots) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * (w + pad) + pad, rows * (h + pad) + pad), (40, 42, 46))
    for i, im in enumerate(shots):
        sheet.paste(im, (pad + (i % cols) * (w + pad), pad + (i // cols) * (h + pad)))
    sheet.save(os.path.join(args.out, "contact_sheet.png"))
    print(f"Wrote {len(shots)} screens and contact_sheet.png to {args.out} (fonts: {theme.font_path('semibold')}).")
    if args.gif:
        n = record_demo(os.path.join(args.out, "demo.gif"), scale=args.scale)
        print(f"Wrote demo.gif ({n} frames).")


def cmd_halo(args):
    """The halo on its own: a preview GIF / a sheet of every pattern, or every pattern on the real strip in turn."""
    import time
    from PIL import Image
    if args.gif or args.sheet:
        h = make_halo(args, preview="preview")
        if args.sheet:
            ring = []
            for st in halo_mod.ALL_STATES:
                # a moment that shows each pattern well (retake: during a blink; messages: blink on)
                t = {"boot": 0.8, "analysing": 0.3, "ready": 2.0, "message": 0.3}.get(st[0], 1.0)
                t = 0.05 if st == ("result", "retake") else t
                hh = make_halo(args, preview="preview")
                hh.set_state(st, now=0.0)
                hh.prev = None
                ring.append(halo_mod.draw_ring(hh.frame(t), hh.ang, hh.brightness, label=halo_mod.describe(st)))
            cols, pad = 5, 8
            w, ht = ring[0].size
            rows = (len(ring) + cols - 1) // cols
            sheet = Image.new("RGB", (cols * (w + pad) + pad, rows * (ht + pad) + pad), (40, 42, 46))
            for i, im in enumerate(ring):
                sheet.paste(im, (pad + (i % cols) * (w + pad), pad + (i // cols) * (ht + pad)))
            sheet = sheet.resize((sheet.width * args.scale, sheet.height * args.scale), Image.Resampling.LANCZOS)
            sheet.save(args.sheet)
            print(f"Wrote {args.sheet} ({len(ring)} patterns).")
        if args.gif:
            n = record_demo(args.gif, scale=args.scale, halo=h)
            print(f"Wrote {args.gif} ({n} frames): the demo session with the halo beside the screen.")
        return
    # every pattern in turn on the real strip (wiring test), or in a window
    h = make_halo(args)
    if h is None:
        raise SystemExit("Choose --halo spi (the strip) or --halo preview (a window), or --gif / --sheet.")
    win = None
    if h.strip is None:
        win = displays.WindowDisplay(scale=args.scale, title="Aetheris halo preview")
    h.start()
    try:
        for st in halo_mod.ALL_STATES:
            print(f"  {halo_mod.describe(st)}")
            h.set_state(st)
            t_end = time.monotonic() + args.seconds
            while time.monotonic() < t_end:
                if win is not None:
                    win.show(halo_mod.draw_ring(h.frame(), h.ang, h.brightness, label=h.describe()))
                    if win.pump() == "quit":
                        return
                time.sleep(1 / 30)
    except KeyboardInterrupt:
        pass
    finally:
        h.close()
        if win is not None:
            win.close()


def cmd_fonts(args):
    for w, p in theme.font_report().items():
        print(f"{w:9s} {p}")


# ---------------------------------------------------------------------------------------------------------
# Checks (no Pi, no model, no window)
# ---------------------------------------------------------------------------------------------------------

def _wait(app, timeout=20.0):
    """Let the worker finish (the check's stand-in for the main loop's waiting)."""
    import time
    t0 = time.monotonic()
    while True:
        app.update()
        if not app.busy and app.inbox.empty():
            return
        if time.monotonic() - t0 > timeout:
            raise TimeoutError("worker did not finish")
        time.sleep(0.01)


def _fake_hw_modules(log):
    """Stand-ins for spidev and gpiozero that record what the LCD driver sends."""
    import types

    class Spi:
        def open(self, bus, dev):
            log.append(("open", bus, dev))

        def writebytes(self, data):
            log.append(("bytes", bytes(data)))

        def writebytes2(self, data):
            log.append(("bytes", bytes(data)))

        def close(self):
            log.append(("close",))

    class Pin:
        def __init__(self, pin, **kw):
            self.pin, self.value = pin, kw.get("initial_value", 0)

        def on(self):
            self.value = 1
            log.append(("pin", self.pin, 1))

        def off(self):
            self.value = 0
            log.append(("pin", self.pin, 0))

        def close(self):
            pass

    spidev = types.SimpleNamespace(SpiDev=Spi)
    gz = types.SimpleNamespace(DigitalOutputDevice=Pin, PWMOutputDevice=Pin)
    return spidev, gz


def checks():
    """{check name: passed}"""
    import argparse as ap
    import csv
    import io
    import json
    import tempfile
    from contextlib import redirect_stdout

    import numpy as np

    results = {}
    photo = lambda a: engines.demo_photo(a, size=160)          # noqa: E731
    # (a) every screen draws, at the panel's size
    ok = True
    for name, screen, data, t in screens.samples(photo):
        img = screens.render(screen, data, t)
        ok &= img.size == (theme.W, theme.H) and img.mode == "RGB" and np.asarray(img).std() > 5
    results["screens: every sample screen draws at 320 x 240"] = bool(ok)
    long_reason = screens.render("result", {"result": {"answer": "unsure_refer", "score": 99.0, "tiers": (-0.4, 0.5),
                                                       "print_id": "AVERYLONGPRINTNAME_12", "seconds": 12.3,
                                                       "photo": None, "views_agree": False}})
    results["screens: off-scale score, long id, no photo still draw"] = long_reason.size == (320, 240)

    # (b) print ids
    results["print ids count up keeping zeros (S017 -> S018, P099 -> P100, A -> A_2)"] = (
        next_print_id("S017") == "S018" and next_print_id("P099") == "P100" and next_print_id("U9") == "U10"
        and next_print_id("A") == "A_2")

    # (c) the LCD driver: colours packed right, the right commands, a full frame of pixels
    from PIL import Image
    px = Image.new("RGB", (3, 1))
    px.putdata([(255, 0, 0), (0, 255, 0), (255, 255, 255)])
    results["LCD: RGB565 packing (red F800, green 07E0, white FFFF, high byte first)"] = (
        displays.rgb565(px) == bytes([0xF8, 0x00, 0x07, 0xE0, 0xFF, 0xFF]))
    log = []
    spidev, gz = _fake_hw_modules(log)
    saved = {k: sys.modules.get(k) for k in ("spidev", "gpiozero")}
    sys.modules["spidev"], sys.modules["gpiozero"] = spidev, gz
    try:
        lcd = displays.ST7789Display(rotate=90)
        log.clear()
        lcd.show(screens.render("ready", {"print_id": "S001"}))
        cmds = [e[1][0] for e, prev in zip(log[1:], log) if e[0] == "bytes" and prev == ("pin", 25, 0)]
        frame = [e[1] for e in log if e[0] == "bytes" and len(e[1]) > 100]
        results["LCD: window 240 x 320, RAMWR, then 153,600 bytes of pixels"] = (
            cmds == [0x2A, 0x2B, 0x2C] and len(frame) == 1 and len(frame[0]) == 240 * 320 * 2
            and log[3] == ("bytes", bytes([0, 0, 0, 239])) and log[7] == ("bytes", bytes([0, 0, 1, 63])))
        panel = displays.ui_to_panel(screens.render("ready", {"print_id": "S001"}), 90)
        results["LCD: landscape UI turned to the portrait panel"] = (
            panel.size == (240, 320) and displays.rgb565(panel) == frame[0])
        lcd.close()
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v

    # (d) the flow with the demo engine (fast): ready -> shoot -> result -> next / retake / menu
    app = App(engines.DemoEngine(seconds=0.01), first_id="S001")
    _wait(app)
    seq = [app.screen]
    app.handle("trigger"); seq.append(app.screen); _wait(app); seq.append(app.screen)
    first = app.results[-1]
    app.handle("trigger"); seq.append((app.screen, app.pid))                # next print
    app.handle("trigger"); _wait(app)
    app.handle("focus"); seq.append((app.screen, app.pid, app.retake))      # retake this one on purpose
    results["flow: boot -> ready -> analysing -> result -> next print S002 -> retake keeps S002"] = (
        seq == ["ready", "analysing", "result", ("ready", "S002"), ("ready", "S002", True)]
        and first.answer == "refer" and first.photo is not None)
    app.handle("trigger"); _wait(app)                   # 3rd: unsure
    app.handle("trigger"); app.handle("trigger"); _wait(app)    # 4th: retake (S003)
    retake_pid = app.pid
    app.handle("trigger"); seq2 = (app.screen, app.pid); _wait(app)
    results["flow: a RETAKE answer shoots the same print again on TRIGGER"] = (
        app.results[-2].answer == "retake" and seq2 == ("analysing", retake_pid) and app.results[-1].print_id ==
        retake_pid)
    app.handle("focus_long"); m1 = app.screen
    app.handle("focus"); app.handle("trigger")          # "Skip to next print"
    results["flow: hold FOCUS = menu; FOCUS moves, TRIGGER chooses (skip a print)"] = (
        m1 == "menu" and app.screen == "ready" and app.pid == next_print_id(retake_pid))
    app.handle("focus"); summ = (app.screen, app.data.get("counts"))
    app.handle("trigger")
    app.handle("focus_long"); app.handle("focus"); app.handle("focus"); app.handle("trigger")
    confirm = app.screen == "message" and app.data.get("confirm") == "Quit"
    app.handle("focus")                                  # no
    back = app.screen
    app.handle("focus_long"); app.handle("focus"); app.handle("focus"); app.handle("trigger"); app.handle("trigger")
    results["flow: summary counts; Quit asks first, FOCUS = no, TRIGGER = yes"] = (
        summ[0] == "summary" and sum(summ[1].values()) == 5 and confirm and back == "ready" and app.done
        and not app.shutdown)

    # (e) start-up errors are shown, not crashed on
    class Broken(engines.DemoEngine):
        def start(self, status):
            raise engines.EngineError("Rig not set up", "No site.json")
    app = App(Broken())
    _wait(app)
    results["flow: a start-up problem shows a message screen (TRIGGER = try again)"] = (
        app.screen == "message" and app.data["title"] == "Rig not set up" and app.data["hint"][1] == "try again")

    # (e2) the web results page follows the app: idle -> scanning -> the answer, with the eye picked on the page
    import urllib.request
    import results_web
    with tempfile.TemporaryDirectory() as tmp:
        web = results_web.ResultsWeb(os.path.join(tmp, "web"), port=0, host="127.0.0.1").start(quiet=True)
        try:
            app = App(engines.DemoEngine(seconds=0.01), first_id="S010", web=web)
            _wait(app)
            idle = json.load(open(os.path.join(tmp, "web", "latest.json")))
            req = urllib.request.Request(f"http://127.0.0.1:{web.port}/eye", data=b'{"eye": "left"}', method="POST")
            urllib.request.urlopen(req, timeout=5).read()
            app.handle("trigger"); _wait(app)
            with urllib.request.urlopen(f"http://127.0.0.1:{web.port}/latest.json", timeout=5) as r:
                latest = json.loads(r.read())
            results["web: ready -> idle, then the answer with its photo and the eye picked on the page"] = (
                idle["state"] == "idle" and idle["print_id"] == "S010" and latest["answer"] == "refer"
                and latest["print_id"] == "S010" and latest["eye"] == "left" and app.results[-1].eye == "left"
                and latest["views_agree"] == "8/8" and os.path.exists(os.path.join(tmp, "web", latest["image"])))
            app.handle("trigger")                               # next print: the page goes back to Ready
            nxt = json.load(open(os.path.join(tmp, "web", "latest.json")))
            def broken(data):
                raise OSError("disk full")
            web._write = broken                                 # a broken page must not stop the device
            with redirect_stdout(io.StringIO()):
                app.handle("trigger"); _wait(app)
            results["web: next print -> Ready on the page; a broken page never stops the device"] = (
                nxt["state"] == "idle" and nxt["print_id"] == "S011" and app.screen == "result")
        finally:
            web.close()

    # (f) the runner, headless, with scripted presses
    app = App(engines.DemoEngine(seconds=0.01))
    mem = displays.MemoryDisplay()
    presses = [None] * 30 + ["trigger"] + [None] * 30 + ["quit"]
    why = run(app, mem, btn.ScriptedButtons(presses), fps=200, idle_fps=200)
    results["runner: redraws, takes presses, stops on quit"] = why == "quit" and len(mem.frames) > 10 and \
        len(app.results) == 1

    # (g) the real screener chain: pi_screen.py setup with a pretend model, then the UI with the pretend camera
    import capture
    import crop as rig_crop
    import pi_screen
    with tempfile.TemporaryDirectory() as tmp:
        bdir, frames = os.path.join(tmp, "bundle"), os.path.join(tmp, "frames")
        pi_screen.pretend_bundle(bdir)
        os.makedirs(frames)
        small = dict(w=640, h=360, center=(330, 170), radius=120)
        for k in range(12):
            rig_crop.synthetic_frame(seed=k, **small).save(os.path.join(frames, f"U{k:03d}_1.png"))
        calib_path = os.path.join(tmp, "calib.json")
        with open(calib_path, "w") as fh:
            json.dump({"version": rig_crop.CALIB_VERSION, "frame_size": [640, 360], "center": [330.0, 170.0],
                       "radius": 120.0, "margin": 0.03, "rotate180": True}, fh)
        real_open = pi_screen.open_model
        pi_screen.open_model = lambda bundle, threads=None: pi_screen.PretendModel()   # no ONNX file here
        try:
            site = os.path.join(tmp, "site")
            with redirect_stdout(io.StringIO()):
                pi_screen.cmd_setup(ap.Namespace(bundle=bdir, calib=calib_path, frames=frames, out=site,
                                                 min_photos=12, allow_repeats=False, gate_limits="site",
                                                 threads=None, quality_share=pi_screen.RIG_QUALITY_SHARE))
                settings = os.path.join(tmp, "rig_settings.json")
                fcam, fl = capture.FileCamera(frames), capture.PrintLights()
                capture.do_focus(fcam, fl, "white", 4.0, 12.0, settings)
                capture.do_settings(fcam, fl, settings, wait_s=0)
                missing = App(engines.RigEngine(os.path.join(tmp, "nosite"), settings, fake=frames))
                _wait(missing)
                eng = engines.RigEngine(site, settings, out=os.path.join(tmp, "session"), fake=frames)
                app = App(eng, first_id="S001")
                _wait(app)
                for _ in range(3):
                    app.handle("trigger"); _wait(app)
                    if app.results[-1].answer != "retake":
                        app.handle("trigger")
                app.engine.stop()
            with open(os.path.join(tmp, "session", "answers.csv")) as fh:
                rows = list(csv.DictReader(fh))
            with open(os.path.join(site, "setup_answers.csv")) as fh:
                setup_rows = {r["frame"]: r for r in csv.DictReader(fh)}
            # the pretend camera hands out U000_1, U001_1, U002_1 in order: same pictures as at set-up
            same = all(abs(float(r["score"]) - float(setup_rows[f"U{k:03d}_1"]["score"])) < 1e-4
                       and r["answer"] == setup_rows[f"U{k:03d}_1"]["answer"] for k, r in enumerate(rows))
            results["rig: a missing set-up shows 'Rig not set up'"] = (
                missing.screen == "message" and missing.data["title"] == "Rig not set up")
            results["rig: UI answers = pi_screen.py's answers (answers.csv, rig_log.csv, processed photos)"] = (
                len(rows) == 3 and same and [r.answer for r in app.results] == [r["answer"] for r in rows]
                and all(r.photo is not None and r.photo.size[0] > 0 for r in app.results)
                and os.path.exists(os.path.join(site, "rig_log.csv"))
                and len(os.listdir(os.path.join(tmp, "session", "processed"))) == 3)
        finally:
            pi_screen.open_model = real_open
    # (h) the halo (halo.py): patterns, the SPI encoding, the strip driver, and the ring following the runner
    results.update(halo_mod.checks())
    app = App(engines.DemoEngine(seconds=0.01))
    strip = halo_mod.MemoryStrip()
    h = halo_mod.Halo(strip=strip, n=24, fps=200)
    seen = []

    class Watch(displays.MemoryDisplay):
        def show(self, img):
            seen.append(h.state)
            super().show(img)
    presses = [None] * 30 + ["trigger"] + [None] * 30 + ["quit"]
    why = run(app, Watch(), btn.ScriptedButtons(presses), fps=200, idle_fps=200, halo=h.start())
    results["halo: follows the runner (ready -> dark for the shot -> the answer's colour), off and closed at the end"] = (
        why == "quit" and ("ready", False) in seen and ("result", app.results[-1].answer) in seen
        and any(not f.any() for f in strip.frames) and strip.closed and not strip.frames[-1].any())
    return results


def cmd_check(args):
    res = checks()
    for name, ok in res.items():
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if not all(res.values()):
        sys.exit(1)


# ---------------------------------------------------------------------------------------------------------

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    demo = sub.add_parser("demo", help="the UI with made-up answers: no model, no camera")
    demo.add_argument("--photos", default=None, help="folder of processed photos to show instead of cartoons")
    demo.add_argument("--seconds", type=float, default=1.8, help="pretend time per photo")
    rn = sub.add_parser("run", help="the real screener (a set-up rig)")
    rn.add_argument("--site", required=True, help="folder made by rig/pi_screen.py setup (site.json)")
    rn.add_argument("--settings", required=True, help="rig_settings.json from rig/capture.py focus + settings")
    rn.add_argument("--out", default=None, help="session folder (default: <site>/sessions/ui-<date-time>)")
    rn.add_argument("--fake", default=None, metavar="FOLDER", help="pretend camera from the frames in FOLDER")
    rn.add_argument("--white-pin", type=int, default=None, help="BCM pin of the white LED (default capture.py's, 12)")
    rn.add_argument("--threads", type=int, default=None, help="ONNX Runtime threads (default: all cores)")
    for q in (demo, rn):
        q.add_argument("--display", choices=["window", "lcd", "png"], default="window")
        q.add_argument("--buttons", choices=["gpio", "terminal", "window", "none"], default=None,
                       help="default: gpio with --display lcd, the window's keys with --display window")
        q.add_argument("--first", default="P001", help="first print id (e.g. S001); counted up after each print")
        q.add_argument("--names", nargs="*", default=None, help="print ids in order (then counted up)")
        q.add_argument("--scale", type=int, default=2, help="window / png size: 2 = 640 x 480")
        q.add_argument("--png-out", default="aetheris_screen.png")
        q.add_argument("--fps", type=int, default=12, help="animation frames per second (lower = less CPU)")
        q.add_argument("--web", type=int, nargs="?", const=8080, default=None, metavar="PORT",
                       help="also show each answer on the results page at http://<Pi>:PORT/ (default 8080) for a "
                            "phone or laptop on the same Wi-Fi; the eye (left / right) is picked there")
        q.add_argument("--allow-shutdown", action="store_true",
                       help="the menu's 'Shut down' powers the Pi off (sudo shutdown -h now)")
        q.add_argument("--trigger-pin", type=int, default=btn.TRIGGER_PIN)
        q.add_argument("--focus-pin", type=int, default=btn.FOCUS_PIN)
        q.add_argument("--lcd-dc", type=int, default=25)
        q.add_argument("--lcd-rst", type=int, default=27)
        q.add_argument("--lcd-bl", type=int, default=18)
        q.add_argument("--lcd-mhz", type=float, default=40, help="SPI clock; try 20 if the picture has noise")
        q.add_argument("--lcd-rotate", type=int, choices=[0, 90, 180, 270], default=90,
                       help="turn the landscape UI for the portrait panel; 270 if it shows upside down")
        q.add_argument("--lcd-no-invert", action="store_true", help="for clones whose colours look negative")
        q.add_argument("--lcd-bgr", action="store_true", help="for clones with red and blue swapped")
        q.add_argument("--brightness", type=float, default=1.0, help="backlight 0..1")
    hl = sub.add_parser("halo", help="the lit ring alone: preview GIF / pattern sheet, or test the real strip")
    hl.add_argument("--gif", default=None, help="write the demo session with the halo beside the screen (~30 s)")
    hl.add_argument("--sheet", default=None, help="write one PNG with every pattern")
    hl.add_argument("--seconds", type=float, default=4.0, help="test: seconds per pattern")
    hl.add_argument("--scale", type=int, default=2)
    for q in (demo, rn, hl):
        q.add_argument("--halo", choices=["off", "spi", "preview"], default="off",
                       help="the lit ring: spi = the LED strip (rig/PI_SETUP.md section 9), preview = drawn "
                            "beside the screen (no hardware), off (default)")
        q.add_argument("--halo-leds", type=int, default=halo_mod.DEFAULT_LEDS, help="LEDs round the ring")
        q.add_argument("--halo-brightness", type=float, default=halo_mod.DEFAULT_BRIGHTNESS, help="0..1 of full")
        q.add_argument("--halo-spi", default="1.0", help="SPI bus.device of the strip (1.0 = /dev/spidev1.0, GPIO20)")
        q.add_argument("--halo-order", default="GRB", choices=["GRB", "RGB", "GRBW"],
                       help="colour order on the wire: GRB (WS2812B, SK6812), GRBW (SK6812 RGBW)")
        q.add_argument("--halo-first-deg", type=float, default=180.0,
                       help="where LED 0 sits, degrees clockwise from the top (180 = bottom, where the wires come in)")
        q.add_argument("--halo-reverse", action="store_true", help="the strip runs anticlockwise")
        q.add_argument("--halo-fps", type=int, default=30)
        q.add_argument("--halo-max-ma", type=float, default=halo_mod.DEFAULT_MAX_MA,
                       help="current limit for the strip in mA (it runs off the Pi's 5 V pin)")
    rd = sub.add_parser("render", help="every screen as a PNG + a contact sheet")
    rd.add_argument("--out", default="ui_previews")
    rd.add_argument("--scale", type=int, default=2)
    rd.add_argument("--gif", action="store_true", help="also record demo.gif, a ~30 s demo session (takes ~30 s)")
    sub.add_parser("fonts", help="which fonts the UI uses")
    sub.add_parser("check", help="CPU checks (no Pi, no model, no window)")
    args = p.parse_args()
    {"demo": cmd_demo, "run": cmd_run, "render": cmd_render, "halo": cmd_halo, "fonts": cmd_fonts,
     "check": cmd_check}[args.cmd](args)


if __name__ == "__main__":
    main()
