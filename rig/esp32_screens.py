"""
The Aetheris handheld's screens on an ESP32 driving the same 2-inch ST7789 LCD (Alejandro). Every screen that
`aetheris_ui.py render` draws, at its real 320 x 240, is packed into rig/esp32/aetheris_screens/screens.h for the
Arduino sketch next to it, which plays them one after another. The ESP32 only shows pictures: no camera, no model,
no buttons. A look-and-feel demo of the device screen. Bench demo on prints in a model eye: not a diagnosis.

    python rig/esp32_screens.py export     writes screens.h (generated, not in git); then upload the .ino
    python rig/esp32_screens.py check      packs and unpacks test pictures (also in selftest.py)

screens.h: RGB565 (the LCD's 16-bit colour), run-length packed in 16-bit words, decoded by drawFrame() in the .ino:
a word n < 0x8000 means n copies of the next word's colour; n >= 0x8000 means (n - 0x8000) colours follow as they
are (photos, text edges). Runs of 3 or more same-colour pixels are packed; the screens' flat panels shrink a lot.
The ~1 MB it comes to needs Arduino IDE's "Huge APP (3MB No OTA/1MB SPIFFS)" partition scheme (see the .ino).
"""

import argparse
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
SKETCH = os.path.join(HERE, "esp32", "aetheris_screens")
HOLD_MS = 2500                      # how long the ESP32 shows each screen


def to_rgb565(img):
    """PIL RGB picture -> (H, W) uint16 in the LCD's 5-6-5 bits (as displays.rgb565, before byte order)."""
    a = np.asarray(img.convert("RGB"), dtype=np.uint16)
    return ((a[..., 0] & 0xF8) << 8) | ((a[..., 1] & 0xFC) << 3) | (a[..., 2] >> 3)


def pack(pixels):
    """Pixels in row order -> the words described at the top (runs of 3+ repeated, the rest literal)."""
    flat = [int(v) for v in np.asarray(pixels).reshape(-1)]
    out, lit, i, n = [], [], 0, len(flat)

    def flush():
        for k in range(0, len(lit), 0x7FFF):
            part = lit[k:k + 0x7FFF]
            out.append(0x8000 | len(part))
            out.extend(part)
        lit.clear()

    while i < n:
        j = i
        while j < n and flat[j] == flat[i] and j - i < 0x7FFF:
            j += 1
        if j - i >= 3:
            flush()
            out += [j - i, flat[i]]
        else:
            lit.extend(flat[i:j])
        i = j
    flush()
    return out


def unpack(words):
    """The .ino's drawFrame() in Python: words -> pixels in row order (the reference for the check)."""
    out, i = [], 0
    while i < len(words):
        head = words[i]
        i += 1
        if head & 0x8000:
            n = head & 0x7FFF
            out.extend(words[i:i + n])
            i += n
        else:
            out.extend([words[i]] * head)
            i += 1
    return np.array(out, dtype=np.uint16)


def shots():
    """(name, 320 x 240 picture) for every screen, the same list as `aetheris_ui.py render`."""
    import aetheris_ui
    from aetheris import aim, engines, screens
    photo = lambda kind: engines.demo_photo(kind)                       # noqa: E731
    todo = list(screens.samples(photo, engines.demo_heat))
    todo += [(name, "aim", data, 0.0) for name, data in aim.samples(photo)]
    todo += [(name, "aim", data, 0.0) for name, data in aetheris_ui.auto_samples(photo)]
    return [(name, screens.render(screen, data, t)) for name, screen, data, t in todo]


def write_header(path, named):
    """screens.h for the sketch: SCREEN_DATA (all words), SCREENS (start, words per screen), names in comments."""
    data, index = [], []
    for name, img in named:
        if img.size != (320, 240):
            raise ValueError(f"{name} is {img.size[0]} x {img.size[1]}, the sketch shows 320 x 240")
        words = pack(to_rgb565(img))
        index.append((name, len(data), len(words)))
        data += words
    with open(path, "w") as f:
        f.write("// Made by rig/esp32_screens.py export (do not edit): the Aetheris screens, 320 x 240 RGB565, packed.\n")
        f.write("#pragma once\n#include <stdint.h>\n\nstruct Screen { uint32_t start, words; };\n\n")
        f.write(f"const int HOLD_MS = {HOLD_MS};\n")
        f.write(f"const uint16_t SCREEN_DATA[{len(data)}] = {{\n")
        for k in range(0, len(data), 20):
            f.write("  " + ",".join(map(str, data[k:k + 20])) + ",\n")
        f.write("};\n\n")
        f.write(f"const Screen SCREENS[{len(index)}] = {{\n")
        f.write("".join(f"  {{{start}, {n}}},   // {name}\n" for name, start, n in index))
        f.write("};\n")
        f.write(f"const int SCREEN_COUNT = {len(index)};\n")
    return len(data) * 2


def cmd_export(args):
    named = shots()
    path = os.path.join(args.out, "screens.h")
    size = write_header(path, named)
    print(f"Wrote {path}: {len(named)} screens, {size / 1e6:.2f} MB of screen data "
          f"(raw would be {len(named) * 320 * 240 * 2 / 1e6:.2f} MB).")
    print("Next: open rig/esp32/aetheris_screens/aetheris_screens.ino in Arduino IDE (steps at its top).")


def checks():
    """{check: passed}. Packing is lossless and the header indexes every screen."""
    import tempfile
    from PIL import Image
    results = {}
    rng = np.random.default_rng(0)
    flat = np.full((240, 320), 0x1234, np.uint16)
    noisy = rng.integers(0, 65536, (240, 320)).astype(np.uint16)
    mixed = flat.copy()
    mixed[50:120, 60:200] = noisy[50:120, 60:200]
    mixed[200, :] = rng.integers(0, 4, 320)                         # runs of 1, 2 and 3+ next to each other
    lossless = all(np.array_equal(unpack(pack(p)), p.reshape(-1)) for p in (flat, noisy, mixed))
    long_run = np.zeros(40000, np.uint16)                             # longer than one run word holds
    long_lit = np.arange(40000, dtype=np.uint16)                      # longer than one literal block holds
    results["esp32: packing is lossless (flat, noisy, mixed, runs and literals longer than one word)"] = (
        lossless and np.array_equal(unpack(pack(long_run)), long_run)
        and np.array_equal(unpack(pack(long_lit)), long_lit)
        and max(pack(long_run) + pack(long_lit)) <= 0xFFFF)
    results["esp32: a flat screen packs small (under 1% of raw)"] = len(pack(flat)) * 2 < 0.01 * flat.size * 2
    img = Image.new("RGB", (320, 240), (10, 11, 13))
    img.putpixel((5, 7), (255, 0, 0))
    v = to_rgb565(img)
    results["esp32: RGB565 colours as the Pi driver's (red = 0xF800)"] = v[7, 5] == 0xF800 and v[0, 0] == 0x0841
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "screens.h")
        write_header(path, [("a", img), ("b", img.transpose(Image.Transpose.FLIP_LEFT_RIGHT))])
        text = open(path).read()
        try:
            write_header(path, [("small", img.resize((160, 120)))])
            refused = False
        except ValueError:
            refused = True
        results["esp32: screens.h indexes every screen, refuses a picture of another size"] = (
            "SCREEN_COUNT = 2;" in text and "// a" in text and "// b" in text and refused)
    return results


def cmd_check(args):
    res = checks()
    for name, ok in res.items():
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if not all(res.values()):
        sys.exit(1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    ex = sub.add_parser("export", help="write screens.h for the ESP32 sketch")
    ex.add_argument("--out", default=SKETCH, help=f"folder for screens.h (default: the sketch's, {SKETCH})")
    sub.add_parser("check", help="pack / unpack checks")
    args = ap.parse_args()
    {"export": cmd_export, "check": cmd_check}[args.cmd](args)


if __name__ == "__main__":
    main()
