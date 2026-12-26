"""
Do the real parts work? One command, run ON THE PI, that tries every part of the device in turn:

    python rig/device_test.py                     everything
    python rig/device_test.py camera flash        only these parts (camera screen ui flash buttons halo buzzer)
    python rig/device_test.py --aim-pin 13        a rig with the light-safety board (tests its timers first)
    python rig/device_test.py check               tests THIS script with pretend parts (anywhere; also in selftest.py)

What each test does, and who judges it:

    camera    finds it, takes a full-resolution photo, times the preview, moves the focus motor     the script
    screen    a test picture: white frame, TOP, colour bars with their names                        you (y / n)
    ui        the device's own screens with made-up answers, then its aiming screen, live           you
    flash     takes photos with the LED off and on, at the SAME camera settings: is the lit one     the script
              brighter? Each flash photo then appears on the device's screen
    buttons   asks for the trigger, then the focus button                                           the script
    halo      green, red, amber, blue on the ring                                                   you
    buzzer    three notes                                                                           you

A part ends as WORKS, BROKEN, NOT CONNECTED or NOT SURE, with what to check next. Each test uses the device's own
code (capture.py's camera, lights and shot, the LCD driver, the buttons), so WORKS means that code works on the part.
The other `check` commands use pretend parts and say nothing about the wiring. Nothing here needs a bundle, a
calibration or a site. Results: ~/aetheris_tests/<date-time>/ (report.txt, the photos, light_log.csv).

Light: the flash goes through light_safety.SafeLights like every other (at most 0.7 s each, logged); two flashes per
test. Like capture.py's `focus` and `settings` they are not counted against a print's light budget. Point the device
at a wall or a print: NEVER AT AN EYE.
"""

import argparse
import csv
import os
import sys
import time

import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import capture                                              # noqa: E402
import light_safety                                         # noqa: E402
from aetheris import aim, beeper, buttons, displays, engines, halo, screens, theme  # noqa: E402

PARTS = ["camera", "screen", "ui", "flash", "buttons", "halo", "buzzer"]
WORKS, BROKEN, MISSING, UNSURE = "WORKS", "BROKEN", "NOT CONNECTED", "NOT SURE"

MAX_EXPOSURE_US, MAX_GAIN = 30_000, 4.0     # the off/on photos' settings: short enough for a 0.7 s flash
GRID = (9, 16)                              # the photo is compared in 9 x 16 blocks: the LED may light only a part of it
MIN_RISE = 4.0                              # grey levels (0-255) a block must gain under the flash
FOCUS_GAIN = 1.3                            # sharpest / blurriest picture of the focus sweep: the motor really moves
SUBJECT = "device test (no eye)"            # the name in the light log


class Problem(Exception):
    """A part that ends as something other than WORKS: Problem(status, what to check)."""

    def __init__(self, status, text):
        super().__init__(text)
        self.status = status


# ---------------------------------------------------------------------------------------------------------
# Pictures and measures
# ---------------------------------------------------------------------------------------------------------

def test_picture():
    """The LCD test picture (320 x 240): each thing in it shows one kind of wrong set-up."""
    w, h, s = theme.W, theme.H, theme.SUPERSAMPLE
    img = Image.new("RGB", (w * s, h * s), (0, 0, 0))
    d = ImageDraw.Draw(img)
    d.text((w * s / 2, 30 * s), "TOP", font=theme.font(26, "bold"), fill="white", anchor="mm")
    bars = [("RED", (255, 0, 0)), ("GREEN", (0, 255, 0)), ("BLUE", (0, 0, 255)), ("WHITE", (255, 255, 255))]
    bw = (w - 24) / len(bars)
    for i, (name, colour) in enumerate(bars):
        x = 12 + i * bw
        d.rectangle([x * s, 60 * s, (x + bw) * s, 160 * s], fill=colour)
        d.text(((x + bw / 2) * s, 176 * s), name, font=theme.font(13, "bold"), fill="white", anchor="mm")
    d.text((w * s / 2, 208 * s), "Aetheris screen test", font=theme.font(14), fill="white", anchor="mm")
    img = img.resize((w, h), Image.Resampling.LANCZOS)
    ImageDraw.Draw(img).rectangle([0, 0, w - 1, h - 1], outline="white", width=2)     # sharp, at the very edge
    return img


def words(text):
    """One line of text on the device's screen."""
    s = theme.SUPERSAMPLE
    img = Image.new("RGB", (theme.W * s, theme.H * s), theme.BG)
    ImageDraw.Draw(img).text((theme.W * s / 2, theme.H * s / 2), text, font=theme.font(24, "bold"), fill=theme.TEXT,
                             anchor="mm")
    return img.resize((theme.W, theme.H), Image.Resampling.LANCZOS)


def blocks(img):
    """Mean grey of each block of GRID: averages the sensor noise away, keeps WHERE the picture is bright."""
    small = Image.fromarray(img) if isinstance(img, np.ndarray) else img
    return np.asarray(small.convert("L").resize(GRID[::-1], Image.Resampling.BOX), dtype=np.float32)


def light_rise(off, on):
    """
    off = n + 1 dark block pictures, on = n lit ones, taken in turn (off on off on off). Returns (rise, drift):
    rise   grey levels gained by the block that gained most, in EVERY lit picture, over BOTH its dark neighbours
    drift  the most any block changed between two dark pictures (a moving hand, a lamp switched, mains flicker)
    """
    gains = [on[k] - np.maximum(off[k], off[k + 1]) for k in range(len(on))]
    drift = max(float(np.abs(a - b).max()) for a, b in zip(off, off[1:]))
    return float(np.min(gains, axis=0).max()), drift


def explain(e):
    """An exception from a driver -> what to do about it."""
    text = f"{type(e).__name__}: {e}"
    low = text.lower()
    if isinstance(e, ImportError):
        return (f"{text}. Start it with the Pi's own Python: ~/rig-venv/bin/python rig/device_test.py "
                "(rig/PI_SETUP.md section 2; the screen also needs `sudo apt install python3-spidev`).")
    if "busy" in low or "in use" in low or "did not complete" in low:
        return f"{text}. Another program is using it: `sudo systemctl stop aetheris-ui`, close other rig programs, try again."
    return text


# ---------------------------------------------------------------------------------------------------------
# The tests
# ---------------------------------------------------------------------------------------------------------

class DeviceTest:
    """Each test_<part>() returns the text for WORKS or raises Problem. The open_* methods are the only places that
    touch hardware; the check replaces them."""

    photo_size = capture.FULL_SIZE
    flash_settle_s = 0.3                    # as capture.do_shoot
    pause_s = 1.0                           # how long a halo colour stays, among others

    def __init__(self, args, out):
        self.args, self.out = args, out
        self.cam = self.lcd = self.held = None
        self.lens = 1.0                     # focus (dioptres); test_camera finds the sharpest
        self.cleared = False

    # --- hardware --------------------------------------------------------------------------------------------

    def cameras(self):
        from picamera2 import Picamera2
        return Picamera2.global_camera_info()

    def open_camera(self):
        return capture.Camera(capture.FULL_SIZE, lores=capture.AIM_LORES)        # exactly as the handheld opens it

    def open_lcd(self):
        a = self.args
        if not os.path.exists("/dev/spidev0.0"):
            raise Problem(MISSING, "the Pi's SPI port is off: `sudo raspi-config nonint do_spi 0`, then `sudo reboot`.")
        return displays.ST7789Display(speed_hz=a.lcd_mhz * 1e6, rotate=a.lcd_rotate, invert=not a.lcd_no_invert,
                                      bgr=a.lcd_bgr)

    def open_lights(self):
        a = self.args
        if a.aim_pin is not None:           # the board's flash is refused until its timers have passed
            try:
                light_safety.cmd_hwtest(argparse.Namespace(flash_pin=a.white_pin, sense_pin=26,
                                                           out=light_safety.SELFTEST))
            except SystemExit:
                raise Problem(BROKEN, "the light-safety board failed its timer test (the FAIL lines above): no flash.")
        return capture.open_lights(None, a.white_pin, None, a.aim_pin, os.path.join(self.out, "light_log.csv"))

    def open_buttons(self):
        return buttons.GpioButtons()

    def open_strip(self):
        if not os.path.exists("/dev/spidev1.0"):
            raise Problem(MISSING, "the ring's SPI port is off (rig/PI_SETUP.md section 9 turns it on).")
        return halo.SpiStrip()

    def open_buzzer(self):
        return beeper.buzzer_sink()

    def ask(self, question):
        """'y', 'n', 'x' (not connected) or '' (no answer)."""
        try:
            return input(f"   {question}\n   [y = yes, n = no, x = this part is not connected] ").strip().lower()[:1]
        except EOFError:
            return ""

    def confirm(self, text):
        try:
            input(f"   {text}")
            return True
        except EOFError:
            return False

    # --- shared ----------------------------------------------------------------------------------------------

    def judge(self, question, good, bad):
        a = self.ask(question)
        if a == "y":
            return good
        raise Problem(*{"n": (BROKEN, bad), "x": (MISSING, "you said it is not connected.")}.get(
            a, (UNSURE, "nobody answered y, n or x.")))

    def camera(self):
        if self.cam is None:
            found = self.cameras()
            if not found:
                raise Problem(MISSING, "the Pi sees no camera. Power off, push the ribbon fully in at both ends (on the Pi: "
                                       "the CAMERA port, metal contacts facing the HDMI ports), close the latches.")
            self.model = found[0].get("Model", "unknown")
            self.cam = self.open_camera()
        return self.cam

    def screen(self):
        if self.lcd is None:
            self.lcd = self.open_lcd()
        return self.lcd

    def hold(self):
        """Let auto exposure settle on the room, then hold its numbers (clipped), so that only the LED can change the
        picture's brightness. Keeps the settings in the form capture.do_shoot reads."""
        if self.held is None:
            cam = self.camera()
            cam.set({"AeEnable": True, "AwbEnable": True, "FrameDurationLimits": capture.AIM_FRAME_LIMITS_US})
            for _ in range(20):
                cam.preview_rgb()
            md = cam.metadata()
            self.held = {"lens_position": self.lens, "exposure_us": int(min(md["ExposureTime"], MAX_EXPOSURE_US)),
                         "analogue_gain": float(min(md["AnalogueGain"], MAX_GAIN)),
                         "colour_gains": [float(g) for g in md["ColourGains"]]}
            cam.set({"FrameDurationLimits": capture.STILL_FRAME_LIMITS_US}, settle=False)
            cam.set(capture.locked_controls(self.held))
        return self.held

    # --- one per part ----------------------------------------------------------------------------------------

    def test_camera(self):
        cam = self.camera()
        cam.set({"AeEnable": True, "AwbEnable": True})
        t0 = time.monotonic()
        for _ in range(20):
            preview = cam.preview_rgb()
        fps = 20 / max(time.monotonic() - t0, 1e-6)
        img, _ = cam.image()
        img.save(os.path.join(self.out, "camera.jpg"), quality=92)
        about = f"{self.model}, photo {img.width} x {img.height}, preview {fps:.0f} pictures/s"
        if img.size != tuple(self.photo_size):
            raise Problem(BROKEN, f"{about}: the photo should be {self.photo_size[0]} x {self.photo_size[1]}.")
        grey = capture.to_gray(preview)
        if grey.mean() < 5 or grey.std() < 1:
            raise Problem(UNSURE, f"{about}, but the picture is {'black' if grey.mean() < 5 else 'one flat colour'}. Take "
                                  "off any cover, point it at something lit, and look at camera.jpg.")
        # The motor has no position sensor (the camera repeats the number it was asked for), so judge the picture:
        # between far and near focus it must get sharper and blurrier.
        rng = cam.lens_range()
        if rng is None:
            raise Problem(BROKEN, f"{about}, but no focus motor: the device needs the Camera Module 3.")
        self.hold()
        scores = {}
        for pos in np.linspace(rng[0], min(rng[1], 12.0), 6):
            cam.set({"AfMode": "manual", "LensPosition": float(pos)})
            scores[float(pos)] = capture.sharpness(capture.to_gray(cam.preview_rgb()))
        self.lens = self.held["lens_position"] = max(scores, key=scores.get)
        cam.set(capture.locked_controls(self.held))
        if max(scores.values()) < FOCUS_GAIN * min(scores.values()):
            raise Problem(UNSURE, f"{about}. The camera works, but the picture never got sharper while the focus moved: "
                                  "point it at something with detail (a printed page) 10 to 50 cm away and try again.")
        return f"{about}, focus motor moves (sharpest at {self.lens:.1f} dioptres)."

    def test_screen(self):
        self.screen().show(test_picture())
        return self.judge("Device screen: do you see a white line along all four edges, TOP at the top, and four bars "
                          "whose colours match their names?", "test picture seen, colours and direction right.",
                          "black: check the 8 wires (rig/PI_SETUP.md section 7), above all VCC, BL and RST. Upside down: add "
                          "--lcd-rotate 270. Colours like a negative: --lcd-no-invert. Red and blue swapped: --lcd-bgr. "
                          "Noise or stripes: --lcd-mhz 20.")

    def test_ui(self):
        lcd = self.screen()
        print("   The device's own screens are going past, with made-up answers (nothing has been read).")
        for name, screen, data, t in screens.samples(engines.demo_photo):
            if screen != "message":
                lcd.show(screens.render(screen, data, t))
                time.sleep(self.pause_s)
        try:
            cam = self.camera()
        except Exception as e:
            return self.judge("Did the device's screens go past (ready, analysing, CLEAR, REFER, menu ...)?",
                              f"all screens seen; no live picture, because of the camera ({explain(e)})", UI_HINT)
        # the aiming screen, live, drawn by the code the device uses; the ring sits in the middle (no calibration here)
        print("   Now the aiming screen for 8 seconds, live: move your hand in front of the camera.")
        cam.set({"AeEnable": True, "AwbEnable": True, "FrameDurationLimits": capture.AIM_FRAME_LIMITS_US})
        self.held = None                                    # auto exposure runs again: measured anew for the flash
        h, w = cam.preview_rgb().shape[:2]
        finder = aim.Viewfinder(None, (w / 2, h / 2, h / 3), thread=False)
        n, fps, t0 = 0, 0.0, time.monotonic()
        while n == 0 or time.monotonic() - t0 < 8 * self.pause_s:
            seen = finder.process(cam.preview_rgb())
            lcd.show(screens.render("aim", dict(seen, print_id="TEST", count=0, light=0, live=True, fps=fps,
                                                left_s=8 * self.pause_s - (time.monotonic() - t0))))
            n += 1
            fps = n / max(time.monotonic() - t0, 1e-6)
        return self.judge("Did the device's screens go past, and then the live camera picture?",
                          f"all screens seen, live picture at {fps:.0f} pictures/s.", UI_HINT)

    def test_flash(self):
        if not self.confirm("The white LED will flash. Point the device at a wall or a print 10-50 cm away, NEVER AT AN "
                            "EYE, hold it still, then press Enter. "):
            raise Problem(UNSURE, "nobody pressed Enter, so the light stayed off.")
        try:
            self.hold()
            cam = self.cam
        except Exception as e:                              # no camera: flash all the same, and ask
            print(f"   (No camera to judge the light: {explain(e)})")
            cam = None
        lights = self.open_lights()
        try:
            lights.set_subject(SUBJECT, budgeted=False)
            if cam is None:
                for _ in range(2):
                    lights.only("white")
                    time.sleep(self.flash_settle_s)
                    lights.only(None)
                    time.sleep(self.flash_settle_s)
                return self.judge("Did the LED flash twice?", "you saw it flash; no camera to measure it.", LED_HINT)
            return self.measure_flash(cam, lights)
        finally:
            lights.close()                                  # off, whatever happened

    def measure_flash(self, cam, lights):
        settings = os.path.join(self.out, "test_settings.json")
        capture.save_settings(settings, self.held)

        def small():                                        # a fresh small picture (a few frames after a change)
            for _ in range(capture.SETTLE_FRAMES):
                p = cam.preview_rgb()
            return blocks(p)
        # the dim aiming light, on the small preview pictures
        aim_off = [small()]
        lights.dim(capture.AIM_LIGHT)
        aim_on = [small()]
        lights.only(None)
        aim_off.append(small())
        aim_rise, aim_drift = light_rise(aim_off, aim_on)
        aim_seen = aim_rise > max(MIN_RISE / 2, 3 * aim_drift)

        # the flash, with the very function that takes the device's photos
        def dark(name=None):
            cam.set(capture.locked_controls(self.held))     # (waits a few frames: the light is really gone)
            img, _ = cam.image()
            if name:
                img.save(os.path.join(self.out, name), quality=92)
            return blocks(img)
        off, on = [dark("light_off.jpg")], []
        for k in (1, 2):
            path = capture.do_shoot(cam, lights, settings, self.out, f"light_on_{k}", settle_s=self.flash_settle_s,
                                    subject=SUBJECT)[0]
            with Image.open(path) as img:
                on.append(blocks(img))
                if self.lcd is not None:                    # the photo just taken, where the device shows it
                    tile = img.convert("RGB").crop(((img.width - img.height) // 2, 0, (img.width + img.height) // 2,
                                                    img.height)).resize((320, 320))
                    self.lcd.show(screens.render("analysing", {"print_id": f"TEST {k}", "stage": "prepare",
                                                               "photo": tile}))
            off.append(dark())
        rise, drift = light_rise(off, on)
        measured = f"the flash made the photo up to {max(rise, 0):.0f} of 255 grey levels brighter (without it: {drift:.0f})"
        if rise <= max(MIN_RISE, 3 * drift):
            if drift >= MIN_RISE:
                raise Problem(UNSURE, f"{measured}. The picture moved or the room light changed: put the device down, make "
                                      "the room darker and try again.")
            if self.ask("The camera saw no flash. Did YOU see the LED light up?") == "y":
                raise Problem(UNSURE, f"{measured}, but you saw the LED. Point camera and LED at the same spot, closer and in "
                                      "a darker room; if it stays like this, the photo is taken before the light is on.")
            raise Problem(BROKEN, f"{measured}. {LED_HINT}")
        with open(os.path.join(self.out, "capture_log.csv"), newline="") as f:
            warned = sorted({r["warnings"] for r in csv.DictReader(f) if r["warnings"]})
        if warned:
            raise Problem(UNSURE, f"the LED works ({measured}), but the camera did not use the settings it was given: "
                                  + "; ".join(warned) + ".")
        if not aim_seen:
            if self.args.aim_pin is not None:               # the board has a separate wire for it
                raise Problem(UNSURE, f"{measured}. The dim aiming light (GPIO{self.args.aim_pin}) was not visible: try again in "
                                      "a dark room; if it stays like this, check its 10 kOhm path.")
            return f"{measured}. The dim aiming light is too weak to see in this room light (same LED, so its wiring is fine)."
        return f"{measured}, and the dim aiming light works."

    def test_buttons(self):
        b = self.open_buttons()
        try:
            time.sleep(0.1 * self.pause_s)
            for name, dev in (("trigger", b.trigger), ("focus", b.focus)):
                if dev.is_pressed:
                    raise Problem(BROKEN, f"the {name} button reads as pressed all the time: a short to ground, or the "
                                          "microswitch is wired to NC instead of NO.")
            b.poll()
            seen = []
            for name in ("trigger", "focus"):
                print(f"   Press the {name.upper()} button now (15 seconds).")
                if self.lcd is not None:
                    self.lcd.show(words(f"Press {name.upper()}"))
                got, t0 = [], time.monotonic()
                while not got and time.monotonic() - t0 < 15 * self.pause_s:
                    got = b.poll()
                    time.sleep(0.02)
                seen.append(got[0].replace("focus_long", "focus") if got else None)
        finally:
            b.close()
        if seen == ["trigger", "focus"]:
            return "trigger and focus both answer."
        if seen == ["focus", "trigger"]:
            raise Problem(BROKEN, "the two are swapped: trigger belongs on GPIO5 (pin 29), focus on GPIO6 (pin 31).")
        if seen == [None, None]:
            raise Problem(MISSING, "no press arrived. Trigger: GPIO5 (pin 29) and GND; focus: GPIO6 (pin 31) and GND.")
        raise Problem(BROKEN, "asked for trigger, then focus; got " + ", then ".join(s or "nothing" for s in seen) +
                      ". Trigger: GPIO5 (pin 29); focus: GPIO6 (pin 31).")

    def test_halo(self):
        ring = halo.Halo(strip=self.open_strip()).start()
        try:
            for answer, colour in (("clear", "green"), ("refer", "red"), ("unsure_refer", "amber"), ("retake", "blue")):
                print(f"   ring: {colour}")
                ring.set_state(("result", answer))
                time.sleep(1.5 * self.pause_s)
        finally:
            ring.close(fade=False)
        return self.judge("Did the ring show green, red, amber, then blue?", "all four colours seen.",
                          "dark: data goes in at the strip's DIN end, and the strip and the Pi share GND. Red and green "
                          "swapped: use --halo-order RGB with aetheris_ui.py (rig/PI_SETUP.md section 9).")

    def test_buzzer(self):
        play = self.open_buzzer()
        for hz in (1000, 1500, 2000):
            play(hz, 250)
        time.sleep(self.pause_s)
        return self.judge("Did you hear three rising notes?", "three notes heard.",
                          "it goes between GPIO23 (pin 16) and GND, + to the pin, and must be a PASSIVE buzzer.")

    # --- running them ----------------------------------------------------------------------------------------

    def run(self, parts):
        results = []
        try:
            for part in parts:
                print(f"\n{part.upper()}")
                try:
                    status, text = WORKS, getattr(self, f"test_{part}")()
                except Problem as e:
                    status, text = e.status, str(e)
                except (Exception, SystemExit) as e:        # a driver's own error; the next part still gets its turn
                    status, text = BROKEN, explain(e)
                print(f"   {status}: {text}", flush=True)
                results.append((part, status, text))
        except KeyboardInterrupt:
            print("\nStopped.")
        finally:
            for dev in (self.cam, self.lcd):
                if dev is not None:
                    try:
                        dev.close()
                    except Exception as e:
                        print(f"(closing: {explain(e)})")
        return results


UI_HINT = "the camera and the screen are tested on their own above: fix the one that is not WORKS first."
LED_HINT = ("Always dark: check the LED's direction (long leg towards 5 V), the transistor's leg order on its datasheet, "
            "and GPIO12 = pin 32. Always lit: collector and emitter are swapped or shorted.")


def report(results, out):
    lines = [f"Aetheris device test {time.strftime('%Y-%m-%d %H:%M:%S')}", ""]
    lines += [f"{status:<14} {part:<8} {text}" for part, status, text in results]
    with open(os.path.join(out, "report.txt"), "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n" + "\n".join(lines) + f"\n\nReport and photos: {out}")


# ---------------------------------------------------------------------------------------------------------
# CPU checks: the same tests on pretend parts, working, broken and missing
# ---------------------------------------------------------------------------------------------------------

class _Room:
    """A pretend camera looking at a wall with a pattern, lit by the room and by the (pretend) LED on the left half."""

    def __init__(self, lights, led=100.0, moves=False, motor=True, ignores_settings=False):
        self.lights, self.led, self.moves, self.motor, self.ignores = lights, led, moves, motor, ignores_settings
        self.c, self.n, self.rng, self.closed = {}, 0, np.random.default_rng(0), False
        self.wall = np.kron(self.rng.uniform(60, 120, (27, 48)), np.ones((10, 10))).astype(np.float32)

    def set(self, controls, settle=True):
        self.c.update(controls)

    def lens_range(self):
        return (0.0, 15.0)

    def metadata(self):
        auto = self.c.get("AeEnable", True)
        md = {"ExposureTime": 60000, "AnalogueGain": 6.0, "ColourGains": (1.9, 1.6)} if auto else {
            k: self.c[k] for k in ("ExposureTime", "AnalogueGain", "ColourGains")}
        if self.ignores and not auto:
            md["ExposureTime"] *= 2
        return dict(md, LensPosition=self.c.get("LensPosition", 0.0))

    def preview_rgb(self):
        from PIL import ImageFilter
        self.n += 1
        g = self.wall.copy()
        if self.moves:
            g = np.roll(g, 37 * self.n, axis=1)
        state = self.lights[-1].state if self.lights else None
        level = 1.0 if state == "white" else float(state.split()[1][:-1]) / 100 if state else 0.0
        g[:, :240] += self.led * level
        img = Image.fromarray(np.clip(g + self.rng.normal(0, 1, g.shape), 0, 255).astype(np.uint8))
        if self.motor:
            img = img.filter(ImageFilter.GaussianBlur(0.5 * abs(self.c.get("LensPosition", 0.0) - 5.0)))
        return np.stack([np.asarray(img)] * 3, axis=-1)

    def image(self):
        return Image.fromarray(self.preview_rgb()), self.metadata()

    def close(self):
        self.closed = True


def _pretend(out, answers="yyyyyyy", presses=("trigger", "focus"), camera=True, enter=True, stuck=False, aim_pin=None,
             **room):
    """A DeviceTest whose hardware is pretend."""
    from types import SimpleNamespace
    t = DeviceTest(SimpleNamespace(aim_pin=aim_pin, white_pin=12), out)
    t.photo_size, t.flash_settle_s, t.pause_s = (480, 270), 0.0, 0.01
    t.all_lights, t.answers, t.tones, t.strip = [], list(answers), [], halo.MemoryStrip()
    t.room, t.shown = _Room(t.all_lights, **room), displays.MemoryDisplay()
    t.cameras = lambda: [{"Model": "pretend"}] if camera else []
    t.open_camera, t.open_lcd, t.open_strip = lambda: t.room, lambda: t.shown, lambda: t.strip

    def open_lights():
        t.all_lights.append(capture.open_lights("pretend", light_log=os.path.join(out, "light_log.csv")))
        return t.all_lights[-1]
    t.open_lights = open_lights
    t.open_buzzer = lambda: lambda hz, ms: t.tones.append(hz)

    class Pressed(buttons.ScriptedButtons):
        trigger, focus = SimpleNamespace(is_pressed=stuck), SimpleNamespace(is_pressed=False)
    # the first poll only empties the queue; then one press per question (None = nobody presses)
    t.open_buttons = lambda: Pressed([None, *presses])
    t.ask = lambda q: t.answers.pop(0) if t.answers else ""
    t.confirm = lambda text: enter
    return t


def _checks():
    """Returns {check name: passed}."""
    import contextlib
    import io
    import tempfile
    results = {}

    def go(parts=PARTS, **kw):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            t = _pretend(tmp, **kw)
            r = t.run(parts)
            report(r, tmp)
            t.files = sorted(os.listdir(tmp))
            t.log = []
            if "light_log.csv" in t.files:
                with open(os.path.join(tmp, "light_log.csv"), newline="") as f:
                    t.log = list(csv.DictReader(f))
        return t, {p: s for p, s, _ in r}, {p: x for p, _, x in r}

    t, st, text = go()
    results["the device's own screens are shown, then the live picture, then both flash photos"] = (
        len(t.shown.frames) >= 1 + 9 + 1 + 2 + 2 and all(f.size == (320, 240) for f in t.shown.frames))
    results["everything working: all seven parts WORK; camera and lights closed, light off"] = (
        st == {p: WORKS for p in PARTS} and t.room.closed and t.all_lights[0].state is None
        and "aiming light works" in text["flash"] and t.tones == [1000, 1500, 2000]
        and t.strip.closed and not t.strip.frames[-1].any())
    results["it leaves a report, the photos and a light log with two flashes, none over the limit"] = (
        {"report.txt", "camera.jpg", "light_off.jpg", "light_on_1.png", "light_on_2.png"} <= set(t.files)
        and [r["channel"] for r in t.log] == ["aim", "flash", "flash"]
        and all(float(r["seconds"]) <= light_safety.MAX_FLASH_S for r in t.log if r["channel"] == "flash"))
    _, st, text = go(["flash"], led=0.0, answers="n")
    results["a dead LED is BROKEN, with the wiring to check"] = st["flash"] == BROKEN and "long leg" in text["flash"]
    _, st, _ = go(["flash"], led=0.0, answers="y")
    results["the LED was seen by you but not by the camera: NOT SURE"] = st["flash"] == UNSURE
    got = [go(["flash"], led=led, moves=True)[1]["flash"] for led in (0.0, 15.0)]
    results["a picture that moves never passes for a flash"] = got == [UNSURE, UNSURE]
    _, st, text = go(["flash"], led=20.0)
    _, st13, _ = go(["flash"], led=20.0, aim_pin=13)
    results["aiming light too weak to see: said on the simple wiring, NOT SURE on the board's own wire"] = (
        st["flash"] == WORKS and "too weak" in text["flash"] and st13["flash"] == UNSURE)
    _, st, text = go(["flash"], ignores_settings=True)
    results["a camera that ignores its settings is reported"] = st["flash"] == UNSURE and "settings" in text["flash"]
    t, st, _ = go(["flash"], enter=False)
    results["no light at all until somebody has pressed Enter"] = st["flash"] == UNSURE and not t.all_lights
    t, st, _ = go(camera=False, answers="yyyyy")
    results["no camera: NOT CONNECTED, the other parts are still tested, and you judge the flash"] = (
        st["camera"] == MISSING and all(st[p] == WORKS for p in PARTS if p != "camera")
        and len(t.log) == 2)
    _, st, _ = go(["camera"], motor=False)
    results["a picture that never gets sharper: the focus motor is NOT SURE"] = st["camera"] == UNSURE
    _, st, _ = go(["screen", "halo", "buzzer"], answers="nx")
    results["your answers: no = BROKEN, x = NOT CONNECTED, nothing = NOT SURE"] = (
        [st[p] for p in ("screen", "halo", "buzzer")] == [BROKEN, MISSING, UNSURE])
    got = {k: go(["buttons"], **kw)[1]["buttons"] for k, kw in {
        "swapped": dict(presses=("focus", "trigger")), "none": dict(presses=()), "stuck": dict(stuck=True),
        "one": dict(presses=("trigger",)), "held": dict(presses=("trigger", "focus_long"))}.items()}
    results["buttons: swapped, one dead or stuck = BROKEN, no press = NOT CONNECTED, focus held counts"] = got == {
        "swapped": BROKEN, "none": MISSING, "stuck": BROKEN, "one": BROKEN, "held": WORKS}

    def boom():
        raise RuntimeError("GPIO busy")
    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
        t = _pretend(tmp)
        t.open_buttons = boom
        r = t.run(["buttons", "buzzer"])
    results["pins used by the running device UI: says how to stop it, and goes on"] = (
        r[0][1] == BROKEN and "systemctl stop" in r[0][2] and r[1][1] == WORKS)
    pic = np.asarray(test_picture()).astype(int)
    results["the screen's test picture: a white line on all four edges, the bars in their colours"] = (
        pic.shape == (240, 320, 3) and min(pic[0].min(), pic[-1].min(), pic[:, 0].min(), pic[:, -1].min()) == 255
        and [tuple(pic[110, x]) for x in (49, 123, 197, 271)] == [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255,) * 3])
    return results


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("parts", nargs="*", metavar="part", help=f"{' '.join(PARTS)} (default: all), or `check`")
    p.add_argument("--out", default=None, help="results folder (default: ~/aetheris_tests/<date-time>)")
    p.add_argument("--white-pin", type=int, default=capture.WHITE_PIN, help="BCM pin of the white LED's transistor")
    p.add_argument("--aim-pin", type=int, default=None, help="13 with the light-safety board; leave out without it")
    p.add_argument("--lcd-mhz", type=float, default=40)
    p.add_argument("--lcd-rotate", type=int, choices=[0, 90, 180, 270], default=90)
    p.add_argument("--lcd-no-invert", action="store_true")
    p.add_argument("--lcd-bgr", action="store_true")
    args = p.parse_args()
    if args.parts == ["check"]:
        results = _checks()
        for name, ok in results.items():
            print(f"{'PASS' if ok else 'FAIL'}  {name}")
        sys.exit(0 if all(results.values()) else 1)
    unknown = [x for x in args.parts if x not in PARTS]
    if unknown:
        p.error(f"unknown part: {' '.join(unknown)} (choose from {' '.join(PARTS)})")
    out = args.out or os.path.expanduser(time.strftime("~/aetheris_tests/%Y-%m-%d_%H%M%S"))
    os.makedirs(out, exist_ok=True)
    parts = args.parts or PARTS
    results = DeviceTest(args, out).run(parts)
    report(results, out)
    sys.exit(0 if len(results) == len(parts) and all(s == WORKS for _, s, _ in results) else 1)


if __name__ == "__main__":
    main()
