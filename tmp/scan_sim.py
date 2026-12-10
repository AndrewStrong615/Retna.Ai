"""
Retna.Ai scan simulation: two LEDs + a 0.96" OLED (SSD1306, I2C), no camera and no model.

One "scan" goes through the same steps as the real handheld, with a MADE-UP answer:

    1. Aiming     LED 1 (camera light) dim, screen "Aiming..."
    2. Photo      LED 1 full for a short flash, screen "Photo"
    3. Scanning   LED 1 off, screen "Scanning" with moving dots
    4. Answer     screen shows CLEAR / REFER / UNSURE / RETAKE in big letters, LED 2 shows it too:
                      CLEAR   LED 2 steady on
                      REFER   LED 2 fast blink
                      UNSURE  LED 2 slow blink
                      RETAKE  LED 2 two short blinks

Wiring (BCM numbers, physical pins in brackets):
    OLED   VCC -> 3.3 V (1)   GND -> GND (9)   SCL -> GPIO3 (5)   SDA -> GPIO2 (3)
    LED 1  GPIO12 (32) -> 220 ohm -> LED long leg; short leg -> GND (34)     (--flash-pin)
    LED 2  GPIO13 (33) -> 220 ohm -> LED long leg; short leg -> GND (39)     (--status-pin)
    Optional button: GPIO5 (29) and GND (30)                                 (--button 5)

On the Pi, once:
    sudo raspi-config nonint do_i2c 0 && sudo reboot
    sudo apt install -y python3-gpiozero python3-pil python3-numpy python3-smbus i2c-tools
    i2cdetect -y 1          # the screen should show up as 3c (or 3d: then use --addr 0x3d)

Run:
    python3 scan_sim.py                         # Enter = scan, q + Enter = quit; answers take turns
    python3 scan_sim.py --button 5              # the button also scans
    python3 scan_sim.py --answers refer         # always this answer (or e.g. clear,refer)
    python3 scan_sim.py --height 32             # a 128 x 32 screen
    python3 scan_sim.py --fake --scans 4        # no hardware at all: the screen is drawn in the terminal

Bench test only. The answers are made up. Do not shine the LED into anyone's eye.
"""

import argparse
import itertools
import sys
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ANSWERS = {
    "clear":  ("CLEAR",  "No referral"),
    "refer":  ("REFER",  "See a doctor"),
    "unsure": ("UNSURE", "Send for review"),
    "retake": ("RETAKE", "Photo unclear"),
}

# ---------------------------------------------------------------------------------------------------------
# The screen
# ---------------------------------------------------------------------------------------------------------


class SSD1306:
    """A 128 x 64 (or 128 x 32) SSD1306 OLED on I2C, hand-written driver (smbus only, no vendor library)."""

    def __init__(self, bus=1, addr=0x3C, width=128, height=64):
        try:
            from smbus2 import SMBus
        except ImportError:
            from smbus import SMBus
        self.bus, self.addr, self.width, self.height = SMBus(bus), addr, width, height
        self.pages = height // 8
        init = [0xAE,                       # display off
                0xD5, 0x80,                 # clock
                0xA8, height - 1,           # multiplex = rows
                0xD3, 0x00,                 # no vertical offset
                0x40,                       # start line 0
                0x8D, 0x14,                 # charge pump on (the module's own 3.3 V supply)
                0x20, 0x00,                 # horizontal addressing
                0xA1, 0xC8,                 # flip so (0, 0) is top-left
                0xDA, 0x12 if height == 64 else 0x02,
                0x81, 0xCF,                 # contrast
                0xD9, 0xF1, 0xDB, 0x40,
                0xA4, 0xA6,                 # show RAM, normal (not inverted)
                0xAF]                       # display on
        for c in init:
            self._cmd(c)

    def _cmd(self, c):
        self.bus.write_byte_data(self.addr, 0x00, c)

    def show(self, img):
        a = np.asarray(img.convert("1"), dtype=np.uint8).reshape(self.pages, 8, self.width)
        data = np.zeros((self.pages, self.width), dtype=np.uint8)
        for bit in range(8):                # each byte = 8 rows of one column, lowest bit on top
            data |= (a[:, bit, :] & 1) << bit
        for c in (0x21, 0, self.width - 1, 0x22, 0, self.pages - 1):
            self._cmd(c)
        flat = data.tobytes()
        for i in range(0, len(flat), 16):   # I2C block writes are limited to 32 bytes
            self.bus.write_i2c_block_data(self.addr, 0x40, list(flat[i:i + 16]))

    def close(self):
        self.show(Image.new("1", (self.width, self.height)))
        self._cmd(0xAE)
        self.bus.close()


class TerminalScreen:
    """--fake: the screen drawn in the terminal with # for lit pixels (every 2nd row, to keep it short)."""

    def __init__(self, width=128, height=64):
        self.width, self.height = width, height

    def show(self, img):
        a = np.asarray(img.convert("1"), dtype=bool)
        print("+" + "-" * self.width + "+")
        for row in a[::2]:
            print("|" + "".join("#" if p else " " for p in row) + "|")
        print("+" + "-" * self.width + "+")

    def close(self):
        pass


def font(size, bold=False):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    for path in (f"/usr/share/fonts/truetype/dejavu/{name}", name, "arialbd.ttf" if bold else "arial.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    try:
        return ImageFont.load_default(size=size)       # Pillow 10.1+
    except TypeError:
        return ImageFont.load_default()


def frame(w, h, big, small=""):
    """One screen: a big word in the middle, a small line under it."""
    img = Image.new("1", (w, h))
    d = ImageDraw.Draw(img)
    big_size = 22 if h == 64 else 16
    fb = font(big_size, bold=True)
    while d.textlength(big, font=fb) > w - 4 and big_size > 8:      # shrink until it fits
        big_size -= 2
        fb = font(big_size, bold=True)
    tw = d.textlength(big, font=fb)
    if h == 32:                                  # a 128 x 32 screen: only the big word
        small = ""
    y_big = (h - big_size) // 2 - (6 if small else 0)
    d.text(((w - tw) / 2, y_big), big, font=fb, fill=1)
    if small:
        fs = font(11)
        sw = d.textlength(small, font=fs)
        d.text(((w - sw) / 2, h - 14), small, font=fs, fill=1)
    return img


# ---------------------------------------------------------------------------------------------------------
# The LEDs
# ---------------------------------------------------------------------------------------------------------


class FakeLED:
    def __init__(self, name):
        self.name = name

    def _say(self, what):
        print(f"  [{self.name}] {what}")

    def on(self):
        self._say("ON")

    def off(self):
        pass

    @property
    def value(self):
        return 0

    @value.setter
    def value(self, v):
        self._say(f"{v:.0%}")

    def blink(self, on_time=1, off_time=1, n=None, background=True):
        self._say(f"blink on {on_time}s / off {off_time}s" + (f" x{n}" if n else " (until the next scan)"))

    def close(self):
        pass


def open_leds(args):
    if args.fake:
        return FakeLED(f"LED 1 GPIO{args.flash_pin}"), FakeLED(f"LED 2 GPIO{args.status_pin}")
    from gpiozero import PWMLED
    return PWMLED(args.flash_pin), PWMLED(args.status_pin)


def show_answer(led, answer):
    led.off()
    if answer == "clear":
        led.on()
    elif answer == "refer":
        led.blink(on_time=0.15, off_time=0.15)
    elif answer == "unsure":
        led.blink(on_time=0.6, off_time=0.6)
    else:                                                        # retake
        led.blink(on_time=0.15, off_time=0.25, n=2)


# ---------------------------------------------------------------------------------------------------------
# One scan
# ---------------------------------------------------------------------------------------------------------


def scan(screen, flash, status, answer, args):
    w, h = screen.width, screen.height
    status.off()
    t0 = time.perf_counter()

    screen.show(frame(w, h, "Aiming...", "hold still"))         # 1. aiming: camera light dim
    flash.value = args.aim_light
    time.sleep(args.aim_s)

    screen.show(frame(w, h, "Photo"))                           # 2. the photo: short full flash
    flash.value = 1.0
    time.sleep(args.flash_s)
    flash.value = 0.0

    for i in range(max(1, int(args.scan_s / 0.25))):            # 3. "analysing"
        screen.show(frame(w, h, "Scanning" + "." * (i % 4)))
        if not args.fake:
            time.sleep(0.25)

    word, line = ANSWERS[answer]                                # 4. the answer
    screen.show(frame(w, h, word, line))
    show_answer(status, answer)
    print(f"Answer: {word} (made up)  {time.perf_counter() - t0:.1f} s")


def wait_for_scan(button):
    """Returns True to scan, False to quit. Enter (or the button) scans, q + Enter quits."""
    if button is None:
        try:
            return input("Enter = scan, q = quit: ").strip().lower() != "q"
        except EOFError:
            return False
    import select
    print("Press the button (or Enter) to scan, q + Enter to quit.")
    while True:
        if button.is_pressed:
            while button.is_pressed:
                time.sleep(0.01)
            return True
        r, _, _ = select.select([sys.stdin], [], [], 0.02)
        if r:
            return sys.stdin.readline().strip().lower() != "q"


def main():
    p = argparse.ArgumentParser(description="Retna.Ai scan simulation: two LEDs + a 0.96\" SSD1306 OLED.")
    p.add_argument("--flash-pin", type=int, default=12, help="BCM pin of LED 1, the camera light (12)")
    p.add_argument("--status-pin", type=int, default=13, help="BCM pin of LED 2, the answer light (13)")
    p.add_argument("--button", type=int, default=None, help="BCM pin of a scan button to GND (e.g. 5)")
    p.add_argument("--addr", type=lambda s: int(s, 0), default=0x3C, help="I2C address of the screen (0x3c)")
    p.add_argument("--height", type=int, choices=[32, 64], default=64, help="screen height in pixels")
    p.add_argument("--answers", default="clear,refer,unsure,retake",
                   help="made-up answers, used in turn (comma separated)")
    p.add_argument("--aim-light", type=float, default=0.05, help="LED 1 brightness while aiming, 0..1 (0.05)")
    p.add_argument("--aim-s", type=float, default=1.5, help="seconds of aiming")
    p.add_argument("--flash-s", type=float, default=0.3, help="seconds of full flash (max 0.7)")
    p.add_argument("--scan-s", type=float, default=1.0, help="seconds of 'Scanning'")
    p.add_argument("--fake", action="store_true", help="no hardware: draw the screen in the terminal")
    p.add_argument("--scans", type=int, default=None, help="do this many scans without waiting, then stop")
    args = p.parse_args()

    answers = [a.strip().lower() for a in args.answers.split(",") if a.strip()]
    bad = [a for a in answers if a not in ANSWERS]
    if bad:
        sys.exit(f"Unknown answer(s): {', '.join(bad)}. Use: {', '.join(ANSWERS)}")
    args.flash_s = min(args.flash_s, 0.7)               # same flash limit as the real rig's watchdog
    args.aim_light = max(0.0, min(1.0, args.aim_light))

    if args.fake:
        screen = TerminalScreen(height=args.height)
        args.aim_s = args.flash_s = 0
    else:
        try:
            screen = SSD1306(addr=args.addr, height=args.height)
        except OSError as e:
            sys.exit(f"Screen not found at I2C address {hex(args.addr)} ({e}). Is I2C on (raspi-config) and does "
                     f"`i2cdetect -y 1` show 3c or 3d? Check SDA -> pin 3, SCL -> pin 5.")
    flash, status = open_leds(args)
    button = None
    if args.button is not None and not args.fake:
        from gpiozero import Button
        button = Button(args.button)

    order = itertools.cycle(answers)
    try:
        screen.show(frame(screen.width, screen.height, "Retna.Ai", "Ready - press scan"))
        n = 0
        while args.scans is None or n < args.scans:
            if args.scans is None and not wait_for_scan(button):
                break
            scan(screen, flash, status, next(order), args)
            n += 1
            if args.scans is not None and not args.fake:
                time.sleep(3)
    except KeyboardInterrupt:
        pass
    finally:
        flash.off()
        status.off()
        screen.close()
        for dev in (flash, status, button):
            if dev is not None:
                dev.close()
        print("Stopped: LEDs off, screen off.")


if __name__ == "__main__":
    main()
