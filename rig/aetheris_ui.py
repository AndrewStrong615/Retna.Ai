"""
Aetheris device UI: the handheld's 2-inch screen and its two buttons (TRIGGER, FOCUS), on top of rig/pi_screen.py.

    aim -> TRIGGER -> analysing (~1.8 s on the Pi 4) -> CLEAR / REFER / UNSURE / RETAKE -> TRIGGER -> next print

"aim" is the live aiming preview (aetheris/aim.py): the camera's picture with the calibrated ring, READY when the
aerial image sits in it, under a DIMMED white LED that switches itself off after --aim-timeout seconds without a
press (FOCUS = light off / on). `--no-aim` gives the old still "ready" screen.

Point-and-shoot (aetheris/autocapture.py, `--auto on`, the default): on the aim screen the device says the ONE thing to
fix ("Move left", "Move closer", "Tilt: glare", "Find focus", "Hold still"), with an arrow on the picture and, with
`--beep buzzer|audio`, ticks that speed up as the image comes in. Once it is centred, the right size, glare-free,
at its sharpest and STILL for ~0.5 s, the device shoots ITSELF: the white LED at full, a burst of `--burst` (3)
full-resolution frames, the sharpest kept (capture.do_burst; burst_log.csv says which). TRIGGER still shoots by hand
at any time (the fallback). After an answer it waits until the old print is taken out before shooting the next one.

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
  bench   how long each step of a preview frame takes on THIS computer (run it on the Pi), and what the SPI bus
          allows at --lcd-mhz:  python rig/aetheris_ui.py bench
  check   CPU checks: screens, buttons, the LCD driver's bytes (pretend SPI), and the whole flow with a pretend model
          and the pretend camera (also run by selftest.py)

Displays (--display): window (desktop, default), lcd (the SPI LCD), png (writes the current screen to --png-out).
On the Pi with the LCD, the buttons are on GPIO (--buttons gpio, the default with --display lcd); `--buttons terminal`
reads Enter / f / m / q from the shell instead (Raspberry Pi Connect, before the buttons are wired).

Pins (BCM; rig/PI_SETUP.md has the wiring table): LCD DC 25, RST 27, BL 18, SPI0 CE0; TRIGGER 5, FOCUS 6;
white LED 12 (capture.py's WHITE_PIN, moved from 27, which the LCD's reset uses); halo strip data GPIO20 (SPI1 MOSI).
Halo (--halo): off by default; `spi` = the LED strip, `preview` = the ring drawn beside the screen (no hardware).
Beeps (--beep buzzer): a passive piezo buzzer on GPIO23 (physical pin 16) to GND (rig/PI_SETUP.md section 11).
"""

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

from aetheris import buttons as btn  # noqa: E402
from aetheris import displays, engines, halo as halo_mod, screens, theme  # noqa: E402
from aetheris import aim, autocapture, beeper as beeper_mod  # noqa: E402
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
    beep = beeper_mod.make(args.beep, pin=args.beep_pin)
    app = App(engine, first_id=args.first, names=args.names, allow_shutdown=args.allow_shutdown, mode=mode, web=web,
              aim=not args.no_aim, aim_timeout=args.aim_timeout, auto=args.auto == "on", beeper=beep)
    # `systemctl stop` sends SIGTERM: treat it like Ctrl-C, so the LED, camera and backlight are switched off.
    signal.signal(signal.SIGTERM, lambda *a: (_ for _ in ()).throw(KeyboardInterrupt()))
    try:
        why = run(app, display, inputs, fps=args.fps, halo=halo.start() if halo is not None else None,
                  redraw_always=halo is not None and halo.strip is None, aim_fps=args.aim_fps)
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
    go(engines.DemoEngine(photos=args.photos, seconds=args.seconds, aim=not args.no_aim, aim_light=args.aim_light,
                          burst=args.burst, marks=args.marks),
       args, "demo", os.path.join(tempfile.gettempdir(), "aetheris_demo_web"))


def cmd_run(args):
    import capture
    engine = engines.RigEngine(args.site, args.settings, out=args.out, fake=args.fake,
                               white_pin=args.white_pin or capture.WHITE_PIN, threads=args.threads,
                               aim=not args.no_aim, aim_light=args.aim_light, aim_fps=args.aim_fps,
                               heatmap=not args.no_heatmap, burst=args.burst, aim_pin=args.aim_pin,
                               marks=args.marks, mark_kinds=args.mark_kinds)
    go(engine, args, "pretend camera" if args.fake else "", os.path.join(engine.out, "web"))


def record_aim(path, scale=2, fps=12):
    """An animated GIF of aiming in the demo: the aerial image settles into the ring (ALIGN -> READY), TRIGGER, the
    answer, TRIGGER, the next print's aiming. ~14 s."""
    import time
    from PIL import Image
    app = App(engines.DemoEngine(seconds=1.8), first_id="S017")
    script = [(5.2, "trigger"), (9.4, "trigger")]
    end, frames, t0 = 14.0, [], time.monotonic()
    while True:
        now = time.monotonic()
        t = now - t0
        if t > end:
            break
        while script and script[0][0] <= t:
            app.handle(script.pop(0)[1])
        app.update()
        img = app.render(now)
        frames.append(img.resize((img.width * scale, img.height * scale), Image.Resampling.LANCZOS))
        time.sleep(max(0.0, 1.0 / fps - (time.monotonic() - now)))
    app.engine.stop()
    pal = [f.quantize(colors=160, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE) for f in frames]
    pal[0].save(path, save_all=True, append_images=pal[1:], duration=int(1000 / fps), loop=0, optimize=True)
    return len(frames)


def record_demo(path, scale=2, fps=12, halo=None):
    """An animated GIF of a demo session (real timing): boot, ready, a REFER, a CLEAR, an UNSURE, a RETAKE + retake,
    then the summary. Takes ~25 s: the demo engine waits as long as the Pi would.
    halo (a strip-less halo.Halo): the ring is drawn beside the screen."""
    import time
    from PIL import Image
    app = App(engines.DemoEngine(seconds=1.8), first_id="S017")
    # (seconds after start, button). The summary is in the menu now (FOCUS on the aim screen = aiming light).
    script = [(2.4, "trigger"), (6.6, "trigger"), (7.8, "trigger"), (12.0, "trigger"), (13.2, "trigger"),
              (17.4, "trigger"), (18.6, "trigger"), (22.8, "trigger"), (25.0, "focus_long"), (26.0, "trigger")]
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
    app.engine.stop()
    pal = [f.quantize(colors=128, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE) for f in frames]
    pal[0].save(path, save_all=True, append_images=pal[1:], duration=int(1000 / fps), loop=0, optimize=True)
    return len(frames)


def cmd_render(args):
    from PIL import Image
    os.makedirs(args.out, exist_ok=True)
    shots = []
    from aetheris import aim
    todo = list(screens.samples(lambda a: engines.demo_photo(a), engines.demo_heat, engines.demo_marks))
    todo += [(name, "aim", data, 0.0) for name, data in aim.samples(lambda a: engines.demo_photo(a))]
    todo += [(name, "aim", data, 0.0) for name, data in auto_samples(lambda a: engines.demo_photo(a))]
    for name, screen, data, t in todo:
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
        n = record_aim(os.path.join(args.out, "aim.gif"), scale=args.scale)
        print(f"Wrote aim.gif ({n} frames).")


def cmd_bench(args):
    """
    Time each step of one aiming frame on this computer, and the SPI bus's share. Run it on the Pi: the numbers here
    in the cloud are ~4-6x faster than a Pi 4. The screen's frame rate is about 1 / (the main thread's total): the
    camera thread's work (YUV -> RGB, measuring) runs alongside on another core. The camera thread's two steps are
    timed with whatever runs here (Alejandro's C++, src/aimfast.cpp, when built), then numpy against C++ side by side.
    """
    import time

    import capture
    import fast_aim
    from aetheris import aim

    def timed(fn, n=20):
        fn()
        t0 = time.perf_counter()
        for _ in range(n):
            fn()
        return (time.perf_counter() - t0) / n * 1000

    cam = aim.DemoAimCamera(lambda a: engines.demo_photo(a), "clear")
    frame = cam.frame_at(6.0)
    yuv = capture.rgb_to_yuv420(frame)
    vf = aim.Viewfinder(None, aim.DEMO_CIRCLE, thread=False)
    shown = vf.process(frame)
    d = dict(shown, print_id="S018", light=0.25, live=True, fps=14.0, left_s=20.0)
    aim.render(d)
    full = aim.render(dict(d, _fresh=True))
    rows = [
        (f"camera thread: YUV420 -> RGB (640 x 360) [{fast_aim.engine()}]",
         timed(lambda: capture.yuv420_to_rgb(yuv, *capture.AIM_LORES))),
        (f"camera thread: cut the square + measure [{fast_aim.engine()}]", timed(lambda: vf.process(frame))),
        ("screen: draw the aim screen (text cached)", timed(lambda: aim.render(d))),
        ("screen: draw it with the text redrawn (<= 5x/s)", timed(lambda: aim.render(dict(d, _fresh=True)))),
        ("screen: turn + RGB565, whole screen", timed(lambda: displays.rgb565(full.rotate(90, expand=True)))),
        ("screen: turn + RGB565, camera square only", timed(
            lambda: displays.rgb565(full.crop(aim.VIEW_BOX).rotate(90, expand=True)))),
    ]
    mhz = args.lcd_mhz
    vw = aim.VIEW
    spi_full = 240 * 320 * 2 * 8 / (mhz * 1e6) * 1000
    spi_part = vw * vw * 2 * 8 / (mhz * 1e6) * 1000
    rows += [(f"SPI at {mhz:g} MHz, whole screen (153,600 bytes), wire time only", spi_full),
             (f"SPI at {mhz:g} MHz, camera square ({vw * vw * 2:,} bytes), wire time only", spi_part)]
    for name, ms in rows:
        print(f"{ms:7.1f} ms  {name}")
    main = rows[2][1] + rows[5][1] + spi_part
    main_text = rows[3][1] + rows[4][1] + spi_full
    print(f"\nScreen thread per frame: ~{main:.0f} ms (square only), ~{main_text:.0f} ms when the text is redrawn "
          f"-> at most ~{1000 / (0.8 * main + 0.2 * main_text):.0f} frames/s here (the camera gives ~14).")
    print("On the Pi: real SPI is slower than the wire time (the clock is rounded down, and spidev sends 4,096 bytes "
          "per call unless /boot/firmware/cmdline.txt has spidev.bufsiz=65536). The aim screen's top bar shows the "
          "real camera frame rate while aiming.")

    # The camera thread's two steps, numpy against Alejandro's C++ (src/aimfast.cpp; target on the Pi 4: both
    # together under 20 ms). Without the library only numpy is timed.
    steps = [("YUV420 -> RGB (640 x 360)", lambda: capture.yuv420_to_rgb(yuv, *capture.AIM_LORES)),
             ("cut the square + measure", lambda: vf.process(frame))]
    built = fast_aim.load() is not None
    print("\nCamera thread, numpy vs C++" + ("" if built else
          " (C++ not built here: python rig/fast_aim.py build; numpy only)") + ":")
    total = {"numpy": 0.0, "C++": 0.0}
    for name, fn in steps:
        with fast_aim.using(None):
            t_np = timed(fn)
        total["numpy"] += t_np
        if built:
            t_cpp = timed(fn)
            total["C++"] += t_cpp
            print(f"{t_np:7.1f} ms numpy  {t_cpp:7.1f} ms C++  ({t_np / max(t_cpp, 1e-9):.1f}x)  {name}")
        else:
            print(f"{t_np:7.1f} ms numpy  {name}")
    print(f"{total['numpy']:7.1f} ms numpy" + (f"  {total['C++']:7.1f} ms C++" if built else "")
          + "            both steps together (Pi 4 target: under 20 ms)")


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
    for name, screen, data, t in screens.samples(photo, engines.demo_heat, engines.demo_marks):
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
    app = App(engines.DemoEngine(seconds=0.01, aim=False), first_id="S001")   # the plain ready screen (no aiming)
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
    def choose(label):                                   # FOCUS until the item is selected, then TRIGGER
        for _ in range(len(app.data["items"])):
            if app.data["items"][app.data["selected"]] == label:
                break
            app.handle("focus")
        app.handle("trigger")

    app.handle("focus"); summ = (app.screen, app.data.get("counts"))
    app.handle("trigger")
    app.handle("focus_long"); choose("Quit")
    confirm = app.screen == "message" and app.data.get("confirm") == "Quit"
    app.handle("focus")                                  # no
    back = app.screen
    app.handle("focus_long"); choose("Quit"); app.handle("trigger")
    results["flow: summary counts; Quit asks first, FOCUS = no, TRIGGER = yes"] = (
        summ[0] == "summary" and sum(summ[1].values()) == 5 and confirm and back == "ready" and app.done
        and not app.shutdown)

    # (d2) heat map: the demo result carries one, the result screen shows it, the menu turns it off and on
    app = App(engines.DemoEngine(seconds=0.01), first_id="S001")
    _wait(app)
    app.handle("trigger"); _wait(app)                    # 1st demo answer: refer, with lesions -> heat
    res = app.results[-1]
    with_heat = screens.render("result", app.data)
    app.handle("focus_long")
    has_item = "Heat map: on" in app.data["items"]
    has_items = list(app.data["items"])
    for _ in range(len(app.data["items"])):
        if app.data["items"][app.data["selected"]].startswith("Heat map"):
            break
        app.handle("focus")
    app.handle("trigger")
    without = screens.render("result", app.data)
    off_state = (app.screen, app.show_heat, app.data.get("show_heat"))
    plain = screens.render("result", {"result": dict(res.as_view(), heat=None)})
    results["heat map: shown on the result screen; menu 'Heat map' turns it off (plain photo) and back"] = (
        res.heat is not None and has_item and off_state == ("result", False, False)
        and np.asarray(with_heat).tobytes() != np.asarray(without).tobytes()
        and np.asarray(without).tobytes() == np.asarray(plain).tobytes())
    # (d3) lesion marks: `demo --marks` rings the cartoon's lesions; the result screen shows the rings instead of
    # the heat map; the menu's "Lesion marks" turns them off (back to the heat map). Without --marks nothing changes.
    app = App(engines.DemoEngine(seconds=0.01, marks=True), first_id="S001")
    _wait(app)
    app.handle("trigger"); _wait(app)
    res = app.results[-1]
    with_marks = screens.render("result", app.data)
    app.handle("focus_long")
    for _ in range(len(app.data["items"])):
        if app.data["items"][app.data["selected"]].startswith("Lesion marks: on"):
            break
        app.handle("focus")
    found_item = app.data["items"][app.data["selected"]].startswith("Lesion marks: on")
    app.handle("trigger")
    marks_off = screens.render("result", app.data)
    app.engine.stop()                                    # no preview thread left running under the later checks
    heat_only = screens.render("result", {"result": dict(res.as_view(), marks=None)})
    results["lesion marks: rings on the result photo, named under it; menu 'Lesion marks' turns them off (heat "
            "map again); no menu item without --marks"] = (
        res.marks is not None and "HE" in res.marks_kinds and found_item
        and (app.screen, app.show_marks) == ("result", False)
        and np.asarray(with_marks).tobytes() != np.asarray(heat_only).tobytes()
        and np.asarray(marks_off).tobytes() == np.asarray(heat_only).tobytes()
        and np.asarray(res.marks).tobytes() != np.asarray(res.photo).tobytes()
        and not any(i.startswith("Lesion marks") for i in has_items))
    alone = dict(res.as_view(), marks=None)
    paired_view = dict(alone, pair={"answer": "refer", "score": 0.8, "fellow_answer": "refer", "with": "x"})
    results["both eyes: the pair's answer is written on the result screen when the other eye was read"] = (
        np.asarray(screens.render("result", {"result": paired_view})).tobytes()
        != np.asarray(screens.render("result", {"result": alone})).tobytes())
    cold = engines.demo_cam(engines.demo_photo("clear", seed=0))
    hot = engines.demo_cam(engines.demo_photo("refer", seed=0))
    results["heat map (demo): lesions give heat, a clear cartoon almost none"] = cold.max() < 0.1 < hot.max()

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
    app = App(engines.DemoEngine(seconds=0.01, aim=False))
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
                aim_seen = _wait_aim(app)                       # the live preview of the pretend camera
                lit_while_aiming = eng.lights.state
                aim_state = f"white {round(100 * capture.AIM_LIGHT)}%"     # the pretend lights' dimmed state
                for _ in range(3):
                    app.handle("trigger"); _wait(app)
                    if app.results[-1].answer != "retake":
                        app.handle("trigger")
                history = list(eng.lights.history)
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
            m = (aim_seen or {}).get("m") or {}
            # every shot: aiming light (dimmed) -> off -> full white for the photo -> off
            shots = [i for i, h in enumerate(history) if h == "white"]
            results["rig: live preview with the pretend camera finds the image in the calibrated ring; the light "
                    "is dimmed while aiming, off before each shot, full only for the shot"] = (
                bool(m.get("found")) and m["offset"] < 0.15 and 0.9 <= m["size"] <= 1.1
                and lit_while_aiming == aim_state and len(shots) == 3
                and all(history[i - 1] is None and history[i + 1] is None and aim_state in history[:i]
                        for i in shots) and eng.lights.state is None)
            # (g2) point-and-shoot on the real engine with the pretend camera: nobody presses anything; the device
            # shoots itself, as a burst of 3, keeps the sharpest frame (the pretend camera's first, the one a single
            # shot gives), and answers exactly as pi_screen.py did for that picture at set-up.
            with redirect_stdout(io.StringIO()):
                eng2 = engines.RigEngine(site, settings, out=os.path.join(tmp, "session_auto"), fake=frames, burst=3)
                app2 = App(eng2, first_id="A001", auto=True)
                _wait(app2)
                got = _wait_result(app2, timeout=40.0)
                app2.engine.stop()
            with open(os.path.join(tmp, "session_auto", "answers.csv")) as fh:
                arow = list(csv.DictReader(fh))
            with open(os.path.join(tmp, "session_auto", "frames", "burst_log.csv")) as fh:
                brow = list(csv.DictReader(fh))
            r0 = app2.results[0] if app2.results else None
            results["rig + auto-capture: no press needed; burst of 3, sharpest kept, same answer as pi_screen.py at "
                    "set-up; light full only for the burst"] = (
                got and r0 is not None and r0.capture["mode"] == "auto" and r0.capture["n"] == 3
                and r0.capture["kept"] == 0 and len(arow) == 1 and len(brow) == 1 and brow[0]["mode"] == "auto"
                and abs(float(arow[0]["score"]) - float(setup_rows["U000_1"]["score"])) < 1e-4
                and arow[0]["answer"] == setup_rows["U000_1"]["answer"]
                and "white" in eng2.lights.history and eng2.lights.state is None)
            # (g3) lesion marks and both eyes on the real engine: the pretend marks model (dark / bright cells as
            # "HE" / "EX"), a bundle with a both_eyes block, and one person's two eyes (P1_left, P1_right). The
            # answers must stay pi_screen.py's; the second eye's result carries the pair exactly when both photos
            # were readable (pi_screen.pair_up never blends a retake photo).
            bj_path = os.path.join(bdir, "bundle.json")
            with open(bj_path) as fh:
                bj = json.load(fh)
            bj["both_eyes"] = {"w": 0.4, "cutoff": 0.0, "tiers": {"t_sick": -0.5, "t_healthy": 0.5}}
            with open(bj_path, "w") as fh:
                json.dump(bj, fh, indent=2)
            real_marks = pi_screen.open_marks_model
            pi_screen.open_marks_model = lambda bundle, threads=None: pi_screen.PretendModel(cam=True, marks=True)
            try:
                with redirect_stdout(io.StringIO()):
                    eng3 = engines.RigEngine(site, settings, out=os.path.join(tmp, "session_marks"), fake=frames,
                                             marks=True, mark_kinds=("HE",))
                    app3 = App(eng3, first_id="P1_left", names=["P1_left", "P1_right"])
                    _wait(app3)
                    for _ in range(2):
                        app3.handle("trigger"); _wait(app3)
                        if app3.results[-1].answer != "retake":
                            app3.handle("trigger")
                    app3.engine.stop()
            finally:
                pi_screen.open_marks_model = real_marks
            with open(os.path.join(tmp, "session_marks", "answers.csv")) as fh:
                mrows = list(csv.DictReader(fh))
            r1, r2 = app3.results[:2] if len(app3.results) >= 2 else (None, None)
            readable = r1 is not None and r1.answer != "retake" and r2.answer != "retake"
            same3 = len(mrows) == 2 and all(
                abs(float(r["score"]) - float(setup_rows[f"U{k:03d}_1"]["score"])) < 1e-4
                and r["answer"] == setup_rows[f"U{k:03d}_1"]["answer"] for k, r in enumerate(mrows))
            results["rig + marks + both eyes: same answers as pi_screen.py; rings only of the chosen kinds; the "
                    "second eye carries the pair's answer (also in answers.csv) when both photos were readable"] = (
                r1 is not None and same3 and eng3.marks_available
                and all(r.marks is not None and set(r.marks_kinds) <= {"HE"} for r in (r1, r2) if r.answer != "retake")
                and r1.pair is None and (r2.pair is not None) == readable
                and (not readable or (r2.pair["with"] == r1.frame and mrows[1]["pair_answer"] == r2.pair["answer"]
                                      and mrows[1]["pair_with"] == r1.frame)))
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
    results.update(aim_checks())
    results.update(auto_checks())
    return results


def _wait_result(app, timeout=20.0, n=1):
    """Run the main loop's side (update + view) until the app has `n` results and is on the result screen."""
    import time
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        app.update()
        app.view(time.monotonic())
        if len(app.results) >= n and app.screen == "result" and not app.busy:
            return True
        time.sleep(0.02)
    return False


def auto_checks():
    """Point-and-shoot (autocapture.py, beeper.py, capture.do_burst, fast_sharpness, fast_aim): logic, simulated
    frames, flow."""
    import time

    import numpy as np
    from PIL import Image, ImageDraw

    import fast_aim
    import fast_sharpness
    from aetheris import aim

    results = {}
    results.update(autocapture.checks())
    results.update(beeper_mod.checks())
    results.update(fast_sharpness.checks())
    results.update(fast_aim.checks())

    # (a) simulated rig frames (the demo's aerial image settling into the ring, then a small fading tremor) through
    # the real preview measures: it locks only once the frame really is READY and at its sharpest, a few seconds in
    def run_frames(frame_at, seconds=12.0, fps=14.0):
        vf = aim.Viewfinder(None, aim.DEMO_CIRCLE, thread=False)
        vf.auto = autocapture.AutoCapture()
        vf.start(True)
        for i in range(int(seconds * fps)):
            t = i / fps
            shown = vf.process(frame_at(t), now=t)
            if shown["auto"]["fire"]:
                return t, shown
        return None, None
    cam = aim.DemoAimCamera(lambda kind: engines.demo_photo(kind), "clear", gap=0.7, shake=0.05)
    t_fire, shown = run_frames(cam.frame_at)
    results["auto (simulated frames): locks 3-6 s after the print goes in, on a READY frame at its sharpest"] = (
        t_fire is not None and 3.0 <= t_fire - 0.7 <= 6.0 and shown["m"]["ready"] and shown["m"]["focus"] >= 0.9)
    rng = np.random.default_rng(1)

    def shaky(t):                                         # a hand that never settles: +-6 px (5% of the ring)
        return np.roll(cam.frame_at(t), (int(rng.integers(-6, 7)), int(rng.integers(-6, 7))), axis=(0, 1))

    def glary(t):                                         # a reflection the user never gets rid of
        img = Image.fromarray(cam.frame_at(t))
        cx, cy, _ = aim.DEMO_CIRCLE
        ImageDraw.Draw(img).ellipse((cx - 9, cy - 9, cx + 9, cy + 9), fill=(255, 255, 255))
        return np.asarray(img)
    results["auto (simulated frames): never shoots a shaking image or one with glare (12 s each)"] = (
        run_frames(shaky)[0] is None and run_frames(glary)[0] is None)

    # (b) the whole flow with the demo engine, no presses: RETAKE -> TRIGGER -> aims the SAME print, auto retakes it
    # -> TRIGGER = next print: the old print still in place is NOT shot again -> TRIGGER shoots by hand (fallback).
    # The aiming timeout is short (1.5 s): lining up must keep the light on, or auto could never fire.
    rec = beeper_mod.RecordSink()
    script = [("retake", 0.0, "low_detail"), ("clear", -1.2, ""), ("refer", 1.9, "")]
    eng = engines.DemoEngine(seconds=0.05, script=script, swap_gap=0.0)
    app = App(eng, first_id="S001", auto=True, beeper=beeper_mod.Beeper(rec), aim_timeout=1.5)
    _wait(app)
    phases, ok1 = set(), _wait_result(app, timeout=15.0)
    first_pid = app.results[-1].print_id if app.results else None
    app.handle("trigger"); after_retake = (app.screen, app.pid)
    ok2 = _wait_result(app, timeout=15.0, n=2)
    app.handle("trigger"); next_pid = app.pid           # next print; the demo print appears at once (no swap gap)
    t0 = time.monotonic()
    while time.monotonic() - t0 < 6.0:                  # it lines up within ~4 s; it must still not fire
        app.update(); app.view(time.monotonic())
        phases.add((app.screen, (app.data.get("auto") or {}).get("phase") if app.screen == "aim" else None))
        time.sleep(0.02)
    no_double = len(app.results) == 2 and app.screen == "aim"
    app.handle("trigger")                               # by hand
    ok3 = _wait_result(app, timeout=10.0, n=3)
    eng.stop()
    caps = [r.capture["mode"] for r in app.results]
    hz = [h for _, h, _ in rec.tones]
    results["auto flow: shoots itself; RETAKE -> aims the same print and retakes it itself; the next print is not "
            "shot while the old one is in place; TRIGGER shoots by hand; the light stays on while lining up"] = (
        ok1 and ok2 and ok3 and first_pid == "S001" and after_retake == ("aim", "S001")
        and [r.print_id for r in app.results] == ["S001", "S001", "S002"] and next_pid == "S002"
        and caps == ["auto", "auto", "manual"] and no_double and ("aim", "swap") in phases
        and all(r.capture["n"] == 3 for r in app.results))
    results["auto flow: beeps while lining up, and a rising chirp each time it fires"] = (
        hz.count(beeper_mod.TICK_HZ) >= 3 and hz.count(beeper_mod.FIRE_HZ[1]) == 2)

    # (c) the menu switches auto-capture off (guidance stays, no auto-shot) and on again
    eng = engines.DemoEngine(seconds=0.05, swap_gap=0.0)
    app = App(eng, first_id="S001", auto=True)
    _wait(app)
    app.handle("focus_long")
    items = app.data["items"]
    for _ in range(items.index("Auto-capture: on")):
        app.handle("focus")
    app.handle("trigger")
    off = (app.screen, app.auto.enabled)
    t0 = time.monotonic()
    while time.monotonic() - t0 < 6.0:
        app.update(); app.view(time.monotonic())
        time.sleep(0.02)
    cue = (app.data.get("auto") or {}).get("cue")
    no_shot = not app.results
    img_ok = app.render(time.monotonic()).size == (320, 240)
    eng.stop()
    results["auto: the menu turns it off (still guides, 'Press TRIGGER', never shoots) and on"] = (
        off == ("aim", False) and no_shot and cue == "manual" and img_ok)

    # (d) every auto screen draws (guide arrow, size chevrons, countdown ring, swap) and the analysing / result
    # screens say "auto" and "sharpest of 3"
    ok = True
    for d in auto_samples(lambda a: engines.demo_photo(a)):
        ok &= aim.render(d[1]).size == (320, 240)
    res = engines.Result("S001", "f", "clear", "", -1.0, (-0.4, 0.55), True, 1.8, engines.demo_photo("clear"),
                         "8/8", "", capture={"mode": "auto", "n": 3, "kept": 1})
    ok &= screens.render("result", {"result": res.as_view()}).size == (320, 240)
    ok &= screens.render("analysing", {"print_id": "S1", "stage": "capture", "auto_shot": True}).size == (320, 240)
    results["auto: every point-and-shoot screen draws at 320 x 240"] = bool(ok)
    return results


def auto_samples(photo_for):
    """[(file name, aim-screen data)]: point-and-shoot moments on the demo camera, for previews and checks."""
    import numpy as np
    cam = aim.DemoAimCamera(photo_for, "clear", gap=0.0)
    out = []
    base = {"print_id": "S018", "count": 17, "light": 0.25, "fps": 14.0, "live": True}
    for name, tau, fake in (("16_auto_move", 0.35, None), ("17_auto_closer", None, "closer"),
                            ("18_auto_hold", 6.0, "hold"), ("19_auto_capturing", 6.0, "fire"),
                            ("20_auto_swap", 6.0, "swap"), ("21_auto_focus", None, "focus")):
        vf = aim.Viewfinder(None, aim.DEMO_CIRCLE, thread=False)
        vf.auto = autocapture.AutoCapture()
        vf.start(True)
        if fake == "swap":
            vf.auto.restart(armed=False)
        frames = [cam.frame_at(k) for k in np.linspace(0, tau or 6.0, 20)]
        if fake == "closer":                              # the image centred but small (the print too far)
            frames = [_small_frame(cam, 6.0, 0.75)] * 20
        for i, f in enumerate(frames):
            shown = vf.process(f, now=i / 14)
        if fake in ("hold", "fire", "focus"):            # a moment of the countdown / the shot / soft focus
            a = dict(shown["auto"])
            a.update({"hold": {"hold": 0.6, "fire": 1.0}.get(fake, 0.0)})
            if fake == "hold":
                a.update(phase="hold", cue="hold", word=autocapture.GUIDE_WORDS["hold"],
                         sub=autocapture.GUIDE_SUBS["hold"])
            elif fake == "fire":
                a.update(phase="fire", cue="fire", word=autocapture.GUIDE_WORDS["fire"],
                         sub=autocapture.GUIDE_SUBS["fire"])
            else:
                a.update(phase="guide", cue="focus", word=autocapture.GUIDE_WORDS["focus"],
                         sub=autocapture.GUIDE_SUBS["focus"])
                shown["m"]["focus"] = 0.62
            shown["auto"] = a
        out.append((name, dict(base, **shown, _fresh=True)))
    return out


def _small_frame(cam, tau, scale):
    """A demo camera frame with the aerial image shrunk around the ring's centre (for the 'Move closer' preview)."""
    import numpy as np
    from PIL import Image
    f = Image.fromarray(cam.frame_at(tau))
    cx, cy, _ = aim.DEMO_CIRCLE
    w, h = f.size
    small = f.resize((int(w * scale), int(h * scale)), Image.Resampling.BILINEAR)
    out = Image.new("RGB", (w, h), (5, 4, 4))
    out.paste(small, (int(cx - cx * scale), int(cy - cy * scale)))
    return np.asarray(out)


def _wait_aim(app, timeout=10.0):
    """Run the screen's side of aiming until a measured preview frame arrives; returns the screen's data."""
    import time
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        app.update()
        name, data, _ = app.view(time.monotonic())
        if name == "aim" and data.get("m") is not None:
            return dict(data)
        time.sleep(0.02)
    return None


def _panel_emulator(log, w=240, h=320):
    """Replays what an ST7789 driver sent (CASET, RASET, RAMWR + pixels) onto a pretend panel memory."""
    import numpy as np
    mem = np.zeros((h, w), dtype=">u2")
    cmd, cols, rows = None, (0, w - 1), (0, h - 1)
    dc = 0
    for e in log:
        if e[0] == "pin" and e[1] == 25:
            dc = e[2]
        elif e[0] == "bytes":
            data = e[1]
            if dc == 0:
                cmd = data[0]
            elif cmd == 0x2A:
                cols = (data[0] << 8 | data[1], data[2] << 8 | data[3])
            elif cmd == 0x2B:
                rows = (data[0] << 8 | data[1], data[2] << 8 | data[3])
            elif cmd == 0x2C:
                px = np.frombuffer(data, dtype=">u2").reshape(rows[1] - rows[0] + 1, cols[1] - cols[0] + 1)
                mem[rows[0]:rows[1] + 1, cols[0]:cols[1] + 1] = px
    return mem


def aim_checks():
    """The live aiming preview (aim.py): measures, the thread, the flow, the LCD's partial updates."""
    import time

    import numpy as np
    from PIL import Image, ImageDraw

    from aetheris import aim

    results = {}
    # (a) measures on made-up frames: a disc in the ring / moved right and up / too small / missing / with glare
    def frame(dx=0.0, dy=0.0, scale=1.0, glare=False):
        w, h = aim.DEMO_FRAME
        cx, cy, R = aim.DEMO_CIRCLE
        img = Image.new("RGB", (w, h), (4, 3, 3))
        d = ImageDraw.Draw(img)
        x, y, r = cx + dx * R, cy + dy * R, R * scale
        d.ellipse((x - r, y - r, x + r, y + r), fill=(190, 90, 45))
        for k in range(6):                                       # vessels: fine detail for the focus measure
            d.line((x - r * 0.7, y - r * 0.5 + k * r * 0.2, x + r * 0.7, y - r * 0.4 + k * r * 0.18),
                   fill=(110, 30, 20), width=3)
        d.arc((cx - 1.45 * R, cy - 1.45 * R, cx + 1.45 * R, cy + 1.45 * R), 200, 330, fill=(150, 150, 150), width=3)
        if glare:
            d.ellipse((x - 12, y - 12, x + 12, y + 12), fill=(255, 255, 255))
        return np.asarray(img)
    sq = lambda f: aim.view_square(f, aim.DEMO_CIRCLE)          # noqa: E731
    good, moved, small = aim.measure(sq(frame())), aim.measure(sq(frame(0.3, -0.2))), aim.measure(sq(frame(scale=0.7)))
    none, shiny = aim.measure(sq(np.zeros((360, 640, 3), np.uint8))), aim.measure(sq(frame(glare=True)))
    results["aim: a centred disc is READY; one moved right/up is found there (+x, -y), not ready"] = (
        good["ready"] and good["offset"] < 0.03 and abs(good["size"] - 1) < 0.05
        and abs(moved["dx"] - 0.3) < 0.04 and abs(moved["dy"] + 0.2) < 0.04 and not moved["ready"])
    results["aim: too small, no image and glare are each caught (lens rim arc ignored)"] = (
        abs(small["size"] - 0.7) < 0.05 and not small["ready"] and not none["found"] and not none["ready"]
        and shiny["glare"] > aim.AIM_LIMITS["glare"] and not shiny["ready"] and good["glare"] == 0.0)
    blurred = aim.measure(sq(np.asarray(Image.fromarray(frame()).filter(__import__("PIL.ImageFilter").ImageFilter
                                                                        .GaussianBlur(3)))))
    results["aim: sharpness falls when the picture is out of focus"] = blurred["sharp"] < 0.3 * good["sharp"]

    # (b) the Viewfinder thread switches the light on and off itself, and stop(wait=True) waits for "off"
    log = []
    vf = aim.Viewfinder(lambda: (time.sleep(0.01), frame())[1], aim.DEMO_CIRCLE, on_start=lambda: log.append("on"),
                        on_stop=lambda: log.append("off"), max_fps=100, temp=lambda: None)
    vf.start()
    t0 = time.monotonic()
    while vf.frames < 3 and time.monotonic() - t0 < 5:
        time.sleep(0.01)
    got = vf.latest()
    vf.stop(wait=True)
    after = (list(log), vf.idle.is_set())
    vf.close()
    results["aim: preview thread: light on, frames measured, stop(wait) returns with the light off"] = (
        got.get("m", {}).get("ready") is True and got["view"].size[0] > 100 and after == (["on", "off"], True))

    # (c) the flow with aiming: aim (live) -> FOCUS light off -> FOCUS on -> timeout -> TRIGGER shoots (light off)
    eng = engines.DemoEngine(seconds=0.01)
    app = App(eng, first_id="S001")
    _wait(app)
    first = _wait_aim(app)
    live1 = eng.viewfinder.want.is_set()
    app.handle("focus"); off = (app.data["live"], eng.viewfinder.want.is_set())
    app.handle("focus"); on = (app.data["live"], eng.viewfinder.want.is_set())
    app.aim_timeout = 0.05
    time.sleep(0.1)
    app.view(time.monotonic()); timed = (app.data["live"], eng.viewfinder.want.is_set())
    app.aim_timeout = aim.AIM_TIMEOUT
    app.handle("trigger"); shot = (app.screen, eng.viewfinder.want.is_set())
    _wait(app)
    res_screen = app.screen
    app.handle("trigger"); back = (app.screen, app.pid, eng.viewfinder.want.is_set())
    app.handle("focus_long"); menu = (app.screen, eng.viewfinder.want.is_set())
    for _ in range(len(app.data["items"]) - 1):
        app.handle("focus")
    app.handle("trigger"); closed = (app.screen, eng.viewfinder.want.is_set())
    eng.stop()
    results["aim flow: live after start; FOCUS = light off/on; timeout = light off; TRIGGER shoots with the "
            "light off; next print aims again; the menu switches it off and back on"] = (
        first is not None and first.get("light") == 0.25 and live1 and off == (False, False) and on == (True, True)
        and timed == (False, False) and shot == ("analysing", False) and res_screen == "result"
        and back == ("aim", "S002", True) and menu == ("menu", False) and closed == ("aim", True))

    # (d) the LCD's partial update: a full screen, then only the camera square -> the panel shows the new screen
    from aetheris import displays
    ok = True
    for rot in (90, 270):
        log = []
        spidev, gz = _fake_hw_modules(log)
        saved = {k: sys.modules.get(k) for k in ("spidev", "gpiozero")}
        sys.modules["spidev"], sys.modules["gpiozero"] = spidev, gz
        try:
            lcd = displays.ST7789Display(rotate=rot)
            log.clear()
            base = {"print_id": "S001", "light": 0.25, "live": True}
            vf = aim.Viewfinder(None, aim.DEMO_CIRCLE, thread=False)
            a = aim.render(dict(base, **vf.process(frame()), _fresh=True))
            lcd.show(a)
            n_full = sum(len(e[1]) for e in log if e[0] == "bytes")
            b = aim.render(dict(base, **vf.process(frame(0.1, 0.05)), _fresh=True))
            # the second picture differs only inside the camera square here (same text: _fresh redraws it the same)
            mark = len(log)
            lcd.show(b, box=aim.VIEW_BOX)
            n_part = sum(len(e[1]) for e in log[mark:] if e[0] == "bytes")
            panel = _panel_emulator(log)
            # what the panel should hold: screen a everywhere, with b's camera square pasted in
            mixed = a.copy()
            mixed.paste(b.crop(aim.VIEW_BOX), aim.VIEW_BOX[:2])
            want = np.frombuffer(displays.rgb565(displays.ui_to_panel(mixed, rot)), dtype=">u2").reshape(320, 240)
            ok &= bool(np.array_equal(panel, want)) and n_part < 0.5 * n_full
            lcd.close()
        finally:
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v
    results["LCD: partial update of the camera square lands in the right place (turned 90 and 270), < half the "
            "bytes"] = ok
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
    rn.add_argument("--aim-pin", type=int, default=None,
                    help="the light-safety board's aiming pin (13; rig/PI_SETUP.md section 10); default: v1 wiring")
    rn.add_argument("--threads", type=int, default=None, help="ONNX Runtime threads (default: all cores)")
    rn.add_argument("--mark-kinds", nargs="+", default=["HE", "EX"], choices=["MA", "HE", "EX", "SE"],
                    help="with --marks: the lesion kinds to ring (default HE EX = haemorrhages and hard exudates; "
                         "on simulated rig prints the SE and MA marks also fired on glare and noise)")
    rn.add_argument("--no-heatmap", action="store_true",
                    help="do not use the bundle's heat-map file (default: use it when there is one)")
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
        q.add_argument("--marks", action="store_true",
                       help="ring lesions on the result photo (run: needs the bundle's marks file from "
                            "rig/pi_bundle.py marks, same answers, more model time; demo: pretend rings). "
                            "Menu: Lesion marks on/off. A visual aid on a bench demo, not a finding")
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
        q.add_argument("--no-aim", action="store_true", help="no live aiming preview: the old still ready screen")
        q.add_argument("--aim-light", type=float, default=0.05,
                       help="white LED brightness while aiming, 0..1 (PWM, v1 wiring; the light-safety board's aiming "
                            "path is fixed); full brightness only for the shot")
        q.add_argument("--aim-timeout", type=float, default=30.0,
                       help="seconds without a button press before the aiming light switches itself off")
        q.add_argument("--aim-fps", type=float, default=15.0, help="preview frames per second (the camera gives ~14)")
        q.add_argument("--auto", choices=["on", "off"], default="on",
                       help="point-and-shoot: the device shoots itself once lined up, sharp and still (TRIGGER still "
                            "works; also in the menu)")
        q.add_argument("--burst", type=int, default=3, help="frames per shot; the sharpest is kept (1 = one frame)")
        q.add_argument("--beep", choices=["off", "buzzer", "audio"], default="off",
                       help="sound cues while lining up: a passive piezo buzzer on --beep-pin, or the Pi's audio")
        q.add_argument("--beep-pin", type=int, default=beeper_mod.BUZZER_PIN, help="BCM pin of the buzzer (23 = physical pin 16)")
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
    bn = sub.add_parser("bench", help="time each step of an aiming frame on this computer (run it on the Pi)")
    bn.add_argument("--lcd-mhz", type=float, default=40)
    sub.add_parser("check", help="CPU checks (no Pi, no model, no window)")
    args = p.parse_args()
    {"demo": cmd_demo, "run": cmd_run, "render": cmd_render, "halo": cmd_halo, "fonts": cmd_fonts, "bench": cmd_bench,
     "check": cmd_check}[args.cmd](args)


if __name__ == "__main__":
    main()
