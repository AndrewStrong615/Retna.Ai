"""
Where the screen's pictures go. Every display has show(img), pump() and close():

    WindowDisplay  a desktop window (Tk; Windows, Mac, Linux, the Pi's own desktop): the 320 x 240 screen shown
                   2x bigger; it also reads the keyboard (see KEYS) and turns key presses into button presses.
    ST7789Display  the handheld's 2-inch SPI LCD (240 x 320, ST7789 driver chip), written from scratch with spidev
                   and gpiozero: no vendor library. The UI is drawn landscape and turned here.
    PngDisplay     writes the latest picture to a PNG file (headless runs, checks, remote viewing).
    MemoryDisplay  keeps the pictures in a list (the CPU check).
"""

import os
import queue
import time

import numpy as np
from PIL import Image

# Keyboard in the desktop window = the handheld's buttons.
KEYS = {"space": "trigger", "Return": "trigger", "t": "trigger",
        "f": "focus", "m": "focus_long", "q": "quit", "Escape": "quit"}


class MemoryDisplay:
    def __init__(self):
        self.frames = []

    def show(self, img):
        self.frames.append(img)

    def pump(self):
        return None

    def close(self):
        pass


class PngDisplay:
    """The latest picture as a PNG (written to a temporary name, then renamed, so a viewer never reads half a file)."""

    def __init__(self, path, scale=1):
        self.path, self.scale = path, scale
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)

    def show(self, img):
        if self.scale != 1:
            img = img.resize((img.width * self.scale, img.height * self.scale), Image.Resampling.NEAREST)
        tmp = self.path + ".tmp.png"
        img.save(tmp)
        os.replace(tmp, self.path)

    def pump(self):
        return None

    def close(self):
        pass


class WindowDisplay:
    """
    A desktop window showing the screen `scale` times bigger, on a dark "visor" frame with the key help below.
    Uses plain Tk PhotoImage with PPM data, so no Pillow-Tk extra is needed.
    """

    def __init__(self, scale=2, title="Aetheris screen preview"):
        import tkinter as tk
        self.tk, self.scale = tk, scale
        self.root = tk.Tk()
        self.root.title(title)
        self.root.configure(bg="#050607")
        self.root.resizable(False, False)
        self.label = tk.Label(self.root, bg="#050607", bd=0, highlightthickness=0)
        self.label.pack(padx=18, pady=(18, 6))
        tk.Label(self.root, text="Space / Enter = TRIGGER     F = FOCUS     M = hold FOCUS (menu)     Q = quit",
                 bg="#050607", fg="#6b7480", font=("Helvetica", 10)).pack(pady=(0, 12))
        self.presses = queue.Queue()
        self.closed = False
        for key, button in KEYS.items():
            self.root.bind(f"<KeyPress-{key}>", lambda e, b=button: self.presses.put(b))
        self.label.bind("<Button-1>", lambda e: self.presses.put("trigger"))       # click = trigger
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._photo = None

    def _on_close(self):
        self.closed = True

    def show(self, img):
        if self.scale != 1:
            img = img.resize((img.width * self.scale, img.height * self.scale), Image.Resampling.LANCZOS)
        ppm = f"P6 {img.width} {img.height} 255 ".encode() + img.convert("RGB").tobytes()
        self._photo = self.tk.PhotoImage(data=ppm, format="PPM")
        self.label.configure(image=self._photo)

    def pump(self):
        if self.closed:
            return "quit"
        self.root.update()
        return "quit" if self.closed else None

    def poll(self):
        """Key presses since the last call (WindowDisplay is also an input source)."""
        out = []
        while not self.presses.empty():
            out.append(self.presses.get())
        return out

    def close(self):
        try:
            self.root.destroy()
        except Exception:
            pass


# ---------------------------------------------------------------------------------------------------------
# The 2-inch SPI LCD
# ---------------------------------------------------------------------------------------------------------

def rgb565(img):
    """
    An RGB picture -> the bytes the ST7789 reads in 16-bit colour mode: per pixel 5 bits red, 6 green, 5 blue,
    high byte first. (Our eyes are most sensitive to green, so it gets the extra bit.)
    """
    a = np.asarray(img.convert("RGB"), dtype=np.uint16)
    v = ((a[..., 0] & 0xF8) << 8) | ((a[..., 1] & 0xFC) << 3) | (a[..., 2] >> 3)
    return v.astype(">u2").tobytes()


class ST7789Display:
    """
    A 240 x 320 ST7789 SPI LCD (the Waveshare 2-inch module and its clones), hand-written driver.

    Wiring (Waveshare's own table; BCM numbers, physical pins in brackets):
        VCC -> 3.3 V (1)   GND -> GND (6)   DIN -> GPIO10 / MOSI (19)   CLK -> GPIO11 / SCLK (23)
        CS  -> GPIO8 / CE0 (24)   DC -> GPIO25 (22)   RST -> GPIO27 (13)   BL -> GPIO18 (12)
    SPI must be on: `sudo raspi-config nonint do_spi 0` (then reboot once).

    How it talks to the chip: the DC pin says whether the next SPI bytes are a COMMAND (DC low) or DATA (DC high).
    Start-up: hardware reset, then SWRESET, SLPOUT (wake), COLMOD 0x55 (16-bit colour), MADCTL (memory order,
    RGB/BGR), INVON (this panel shows true colours with inversion on), NORON, DISPON. Every picture: CASET/RASET
    (the whole 240 x 320 window), RAMWR, then all 153,600 bytes of RGB565 in one go (spidev splits them up).

    rotate: the UI is drawn landscape (320 x 240); the panel is portrait. 90 turns it a quarter turn
    counter-clockwise; if the picture is upside down in the case, use 270. invert / bgr: for clones whose colours
    come out negative (invert=False) or with red and blue swapped (bgr=True).
    """

    WIDTH, HEIGHT = 240, 320
    partial = True          # show(img, box=...) sends only a part of the screen (the aiming preview uses it)

    def __init__(self, dc=25, rst=27, bl=18, bus=0, device=0, speed_hz=40_000_000, rotate=90, invert=True,
                 bgr=False, brightness=1.0):
        import spidev
        from gpiozero import DigitalOutputDevice, PWMOutputDevice
        self.rotate, self.invert, self.bgr = rotate, invert, bgr
        self.spi = spidev.SpiDev()
        self.spi.open(bus, device)
        self.spi.max_speed_hz = int(speed_hz)
        self.spi.mode = 0
        self.dc = DigitalOutputDevice(dc)
        self.rst = DigitalOutputDevice(rst, initial_value=True) if rst is not None else None
        self.bl = PWMOutputDevice(bl, frequency=1000, initial_value=0) if bl is not None else None
        self._init_panel()
        self.set_brightness(brightness)

    def command(self, cmd, *data):
        self.dc.off()
        self.spi.writebytes([cmd])
        if data:
            self.dc.on()
            self.spi.writebytes(list(data))

    def _init_panel(self):
        if self.rst is not None:                    # hardware reset: low for 10 ms, then wait for it to wake
            self.rst.on(); time.sleep(0.01)
            self.rst.off(); time.sleep(0.01)
            self.rst.on(); time.sleep(0.12)
        self.command(0x01); time.sleep(0.15)        # SWRESET
        self.command(0x11); time.sleep(0.12)        # SLPOUT: leave sleep mode
        self.command(0x3A, 0x55)                    # COLMOD: 16 bits per pixel (RGB565)
        self.command(0x36, 0x08 if self.bgr else 0x00)   # MADCTL: normal order; bit 3 = BGR panels
        self.command(0x21 if self.invert else 0x20)      # INVON / INVOFF
        self.command(0x13)                          # NORON: normal display mode
        self.command(0x29); time.sleep(0.02)        # DISPON

    def set_brightness(self, value):
        if self.bl is not None:
            self.bl.value = max(0.0, min(1.0, value))

    def _window(self, x0, y0, x1, y1):
        """Tell the chip which rectangle of the panel the next pixels fill (columns x0..x1, rows y0..y1, inclusive)."""
        self.command(0x2A, x0 >> 8, x0 & 0xFF, x1 >> 8, x1 & 0xFF)    # CASET: columns
        self.command(0x2B, y0 >> 8, y0 & 0xFF, y1 >> 8, y1 & 0xFF)    # RASET: rows
        self.command(0x2C)                                            # RAMWR: pixels follow
        self.dc.on()

    def show(self, img, box=None):
        """
        The whole screen, or with box = (x0, y0, x1, y1) in the landscape UI's pixels only that part (the rest of the
        panel keeps what it showed). Every byte costs time on the SPI bus (153,600 for a full screen: ~31 ms at
        40 MHz), so the aiming preview sends just its camera square.
        """
        if box is not None and self.rotate in (90, 270) and img.size == (self.HEIGHT, self.WIDTH):
            x0, y0, x1, y1 = box
            part = img.crop(box).rotate(self.rotate, expand=True)
            W, H = img.size                                   # 320 x 240
            # Where the UI rectangle lands on the portrait panel. PIL turns counter-clockwise:
            #   90:  UI (x, y) -> panel (y, W - 1 - x)        270: UI (x, y) -> panel (H - 1 - y, x)
            if self.rotate == 90:
                px0, py0 = y0, W - x1
            else:
                px0, py0 = H - y1, x0
            self._window(px0, py0, px0 + part.width - 1, py0 + part.height - 1)
            self.spi.writebytes2(rgb565(part))
            return
        if self.rotate:
            img = img.rotate(self.rotate, expand=True)      # PIL turns counter-clockwise
        if img.size != (self.WIDTH, self.HEIGHT):
            img = img.resize((self.WIDTH, self.HEIGHT))
        self._window(0, 0, self.WIDTH - 1, self.HEIGHT - 1)  # the whole 240 x 320 panel
        self.spi.writebytes2(rgb565(img))

    def pump(self):
        return None

    def close(self, keep_picture=False):
        """Backlight off (a dark visor = the device is off), then let go of the pins and the SPI bus."""
        if not keep_picture:
            self.set_brightness(0.0)
            self.command(0x28)                       # DISPOFF
        for dev in (self.bl, self.dc, self.rst):
            if dev is not None:
                dev.close()
        self.spi.close()


def ui_to_panel(img, rotate=90):
    """What ST7789Display sends, as a picture (for the check and for looking at the rotation on a computer)."""
    return img.rotate(rotate, expand=True) if rotate else img

