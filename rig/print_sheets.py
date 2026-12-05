"""
Print sheets for the bench rig: 200+ DISTINCT fundus photos laid out at true size (default 21 mm fundus diameter) for a
photo lab or a home printer, with a manifest saying which photo is where. Model-eye use only.

Two kinds of prints, never the same patient in both:

  set-up prints (U001, U002, ...)  photographed once per rig build for `rig/rig_screen.py setup` (>= 200 distinct
                                   prints: the quality gate places its limits on them). Their grades are not needed.
  scored prints (S001, S002, ...)  photographed and answered by `rig/rig_screen.py screen`; their grades are kept
                                   in a SEPARATE file (scored_grades.csv), so whoever photographs them is not primed.
                                   Drawn with a fixed share of referable eyes (--scored-referable).

Which photos (recommended, laptop): EyePACS VALIDATION patients (`runs\\exp15\\val_split.csv`) for both kinds:
graded, never trained on by exp15 or rig1, not the test set, and their clean scores already exist, so each print
can later be compared with its own clean photo (same eye, rig vs camera). One eye per patient; set-up and scored
patients are kept apart. `--exclude` refuses any photo named in the given CSVs (column `image`): pass exp15's
test_split.csv, the clinic study's label files (DeepDRiD, SUSTech, Paraguay, IDRiD, APTOS, Messidor-2) and rig1's
eval_labels.csv, and the script stops if any of them is picked. The RAW photos are printed (the rig photographs a
colour fundus picture, not the preprocessed grey one).

Licence: follow each dataset's terms. EyePACS (Kaggle) is for non-commercial research; printing for this bench
experiment is research use, but the photos must not be handed on: printing at home (matte photo paper) avoids
sending them to a third party. --credit puts the source on every sheet.

Print settings: print at ACTUAL SIZE / 100% (never "fit to page"); every sheet has a 50 mm ruler to check this with a
real ruler. Matte paper (glossy paper reflects the LED straight into the camera). Resolution: at 300 dpi a 21 mm
disc is only ~248 dots across, so tiny lesions (microaneurysms) may not survive printing; 600 dpi (--dpi 600)
if the printer can.

  python rig/print_sheets.py --images %USERPROFILE%\\retina-data\\data\\train --labels runs\\exp15\\val_split.csv
      --exclude runs\\exp15\\test_split.csv <clinic label CSVs> --n-setup 240 --n-scored 200 --out prints\\batch1
  python rig/print_sheets.py check          (CPU self-check; also in selftest.py)

Writes: sheet_01.png ... (and prints.pdf, all sheets at true size), manifest.csv (print_id, role, image, sheet,
row, col, centre in mm from the sheet's top-left), scored_grades.csv (print_id, image, level), print_sheets.json.

Disc size (--diameter) follows the rig's hand lens, because the lens sets how much of the model eye's back wall the
camera sees (model-eye lens f = 20 mm): a 30 D lens (the v1 rig, 2026-12-05) sees ~58 degrees, about 22 mm across, so
the default is 21 mm (prints of 20-22 mm fill the view with a thin black edge left for the crop); a 20 D lens sees
~46 degrees, about 17 mm, so use --diameter 18 or 19 with a 20 D. A letter sheet holds 42 discs at 21 mm (56 at 19).
Hand-written layout with Pillow only.
"""

import argparse
import json
import math
import os
import sys

import numpy as np
import pandas as pd
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from preprocess import crop_black_border, pad_to_square  # noqa: E402

PAGES_MM = {"letter": (215.9, 279.4), "a4": (210.0, 297.0), "8x10": (203.2, 254.0), "5x7": (127.0, 177.8),
            "4x6": (101.6, 152.4)}
EXTENSIONS = (".jpeg", ".jpg", ".png", ".tif", ".tiff")
REFERABLE_FROM = 2


def mm(v, dpi):
    return int(round(v / 25.4 * dpi))


def font(size_px):
    try:
        return ImageFont.load_default(size=size_px)
    except TypeError:                                    # very old Pillow: fixed-size bitmap font
        return ImageFont.load_default()


def patient_of(table):
    """EyePACS names are {patient}_{left|right}; a `patient` column wins if there is one."""
    if "patient" in table:
        return table["patient"].astype(str)
    return table["image"].astype(str).str.rsplit("_", n=1).str[0]


def find_photos(folders):
    found = {}
    for folder in folders:
        for f in os.listdir(folder):
            stem, ext = os.path.splitext(f)
            if ext.lower() in EXTENSIONS:
                found.setdefault(stem, os.path.join(folder, f))
    return found


def choose(labels, photos, exclude, n_setup, n_scored, referable_share, seed):
    """
    One eye per patient (chosen at random), then patients split: scored prints drawn with the asked referable share,
    set-up prints from the remaining patients. Returns (setup table, scored table).
    """
    lab = labels.copy()
    lab["image"] = lab["image"].astype(str)
    lab["patient"] = patient_of(lab)
    banned = lab["image"].isin(exclude)
    if banned.any():
        print(f"  {int(banned.sum())} photos in --labels are named in --exclude: left out.")
    lab = lab[~banned & lab["image"].isin(set(photos))]
    rng = np.random.default_rng(seed)
    lab = lab.iloc[rng.permutation(len(lab))].drop_duplicates("patient")          # one random eye per patient
    sick = lab["level"] >= REFERABLE_FROM
    n_sick = int(round(n_scored * referable_share))
    if sick.sum() < n_sick or (~sick).sum() < n_scored - n_sick:
        raise SystemExit(f"Not enough photos for {n_scored} scored prints at {referable_share:.0%} referable "
                         f"({int(sick.sum())} referable and {int((~sick).sum())} not referable patients available).")
    scored = pd.concat([lab[sick].iloc[:n_sick], lab[~sick].iloc[:n_scored - n_sick]])
    scored = scored.iloc[rng.permutation(len(scored))]                             # mix the grades on the sheets
    rest = lab[~lab["patient"].isin(set(scored["patient"]))]
    if len(rest) < n_setup:
        raise SystemExit(f"Only {len(rest)} patients left for {n_setup} set-up prints.")
    setup = rest.iloc[:n_setup]
    return setup, scored


def fundus_disc(path, diameter_px):
    """The raw photo with its black border cropped and padded to a square, sized so the eye is diameter_px wide."""
    img = Image.open(path).convert("RGB")
    eye = crop_black_border(img)
    w = eye.size[0]                                  # the eye's width = its diameter (top/bottom may be cut off)
    sq = pad_to_square(eye)
    side = max(1, int(round(sq.size[0] * diameter_px / max(w, 1))))
    return sq.resize((side, side), Image.Resampling.LANCZOS)


def layout(items, page, diameter_mm, dpi, margin_mm=10.0, gap_mm=6.0, header=""):
    """
    items: list of (print_id, path). Returns (sheets as PIL images, rows for the manifest). Each cell is a black
    square a little bigger than the disc (dark around the fundus, as inside an eye), with the print id below it.
    """
    pw, ph = PAGES_MM[page]
    cell = diameter_mm + 2.0                          # black square around the disc: 1 mm each side
    pitch_x, pitch_y = cell + gap_mm, cell + gap_mm + 3.0      # 3 mm for the label
    top = margin_mm + 12.0                            # header
    bottom = margin_mm + 12.0                         # ruler
    cols = int((pw - 2 * margin_mm + gap_mm) // pitch_x)
    rows = int((ph - top - bottom + gap_mm) // pitch_y)
    if cols < 1 or rows < 1:
        raise SystemExit(f"A {diameter_mm} mm print does not fit on a {page} page.")
    per = cols * rows
    n_sheets = math.ceil(len(items) / per)
    x0 = (pw - (cols * pitch_x - gap_mm)) / 2         # centre the grid
    disc_px = mm(diameter_mm, dpi)
    small, tiny = font(mm(2.4, dpi)), font(mm(2.0, dpi))
    sheets, rows_out = [], []
    for s in range(n_sheets):
        page_img = Image.new("RGB", (mm(pw, dpi), mm(ph, dpi)), "white")
        d = ImageDraw.Draw(page_img)
        d.text((mm(margin_mm, dpi), mm(margin_mm, dpi)), f"{header}   sheet {s + 1}/{n_sheets}", fill="black", font=small)
        d.text((mm(margin_mm, dpi), mm(margin_mm + 4, dpi)),
               "Print at ACTUAL SIZE (100%), matte paper. Model-eye bench use only: not for diagnosis.",
               fill="black", font=tiny)
        for k, (pid, path) in enumerate(items[s * per:(s + 1) * per]):
            r, c = divmod(k, cols)
            cx = x0 + c * pitch_x + cell / 2
            cy = top + r * pitch_y + cell / 2
            box = [mm(cx - cell / 2, dpi), mm(cy - cell / 2, dpi), mm(cx + cell / 2, dpi), mm(cy + cell / 2, dpi)]
            d.rectangle(box, fill="black")
            disc = fundus_disc(path, disc_px)
            # Keep only a square of the cell's size (a padded photo may be wider than the disc at the corners).
            lim = mm(cell, dpi)
            if disc.size[0] > lim:
                o = (disc.size[0] - lim) // 2
                disc = disc.crop((o, o, o + lim, o + lim))
            page_img.paste(disc, (mm(cx, dpi) - disc.size[0] // 2, mm(cy, dpi) - disc.size[1] // 2))
            d.text((box[0], box[3] + mm(0.6, dpi)), pid, fill="black", font=small)
            rows_out.append({"print_id": pid, "sheet": s + 1, "row": r + 1, "col": c + 1,
                             "centre_x_mm": round(cx, 2), "centre_y_mm": round(cy, 2)})
        # 50 mm ruler with 10 mm ticks: measure it on the paper to check nothing was scaled.
        ry = ph - margin_mm - 6
        d.line([mm(margin_mm, dpi), mm(ry, dpi), mm(margin_mm + 50, dpi), mm(ry, dpi)], fill="black", width=max(1, mm(0.3, dpi)))
        for t in range(6):
            tx = mm(margin_mm + 10 * t, dpi)
            d.line([tx, mm(ry - 2, dpi), tx, mm(ry, dpi)], fill="black", width=max(1, mm(0.3, dpi)))
        d.text((mm(margin_mm + 53, dpi), mm(ry - 2.5, dpi)),
               f"must measure 50 mm; disc diameter {diameter_mm} mm", fill="black", font=tiny)
        sheets.append(page_img)
    return sheets, rows_out


def make(args):
    if os.path.exists(os.path.join(args.out, "manifest.csv")):
        raise SystemExit(f"{args.out} already holds a print batch; use a new --out (prints must stay distinct).")
    labels = pd.read_csv(args.labels, dtype={"image": str})
    exclude = set()
    for path in args.exclude or []:
        exclude |= set(pd.read_csv(path, dtype={"image": str})["image"].astype(str))
    photos = find_photos(args.images)
    setup, scored = choose(labels, photos, exclude, args.n_setup, args.n_scored, args.scored_referable, args.seed)
    # Last guard: nothing excluded, no patient in both roles, no photo twice.
    picked = pd.concat([setup.assign(role="setup"), scored.assign(role="scored")])
    assert not picked["image"].isin(exclude).any(), "an excluded photo was picked"
    assert not set(setup["patient"]) & set(scored["patient"]), "a patient is in both roles"
    assert picked["image"].is_unique
    setup = setup.assign(print_id=[f"U{i + 1:03d}" for i in range(len(setup))], role="setup")
    scored = scored.assign(print_id=[f"S{i + 1:03d}" for i in range(len(scored))], role="scored")
    os.makedirs(args.out, exist_ok=True)
    rows = []
    for role, table in (("setup", setup), ("scored", scored)):
        items = [(r.print_id, photos[r.image]) for r in table.itertuples()]
        header = f"Retina.AI bench-rig prints: {role} {args.batch_name}" + (f"   {args.credit}" if args.credit else "")
        sheets, placed = layout(items, args.page, args.diameter, args.dpi, header=header)
        first = len({r["sheet_file"] for r in rows}) if rows else 0
        for k, sheet in enumerate(sheets):
            name = f"sheet_{first + k + 1:02d}_{role}.png"
            sheet.save(os.path.join(args.out, name), dpi=(args.dpi, args.dpi))
        for p in placed:
            p["sheet_file"] = f"sheet_{first + p['sheet']:02d}_{role}.png"
            p["role"] = role
        rows += placed
        if args.pdf:
            sheets[0].save(os.path.join(args.out, f"prints_{role}.pdf"), save_all=True, append_images=sheets[1:],
                           resolution=args.dpi)
    ids = pd.concat([setup, scored])[["print_id", "image"]]
    manifest = pd.DataFrame(rows).merge(ids, on="print_id")
    manifest = manifest[["print_id", "role", "image", "sheet_file", "row", "col", "centre_x_mm", "centre_y_mm"]]
    manifest.to_csv(os.path.join(args.out, "manifest.csv"), index=False)
    scored[["print_id", "image", "patient", "level"]].to_csv(os.path.join(args.out, "scored_grades.csv"), index=False)
    info = {"labels": os.path.abspath(args.labels), "images": [os.path.abspath(i) for i in args.images],
            "exclude": [os.path.abspath(e) for e in args.exclude or []], "n_excluded_names": len(exclude),
            "n_setup": len(setup), "n_scored": len(scored), "scored_referable": float((scored["level"] >= 2).mean()),
            "page": args.page, "diameter_mm": args.diameter, "dpi": args.dpi, "seed": args.seed,
            "credit": args.credit, "sheets": sorted(manifest["sheet_file"].unique().tolist())}
    with open(os.path.join(args.out, "print_sheets.json"), "w") as f:
        json.dump(info, f, indent=2)
    print(f"{len(setup)} set-up + {len(scored)} scored prints ({info['scored_referable']:.0%} referable) on "
          f"{len(info['sheets'])} {args.page} sheets at {args.diameter} mm, {args.dpi} dpi -> {args.out}\n"
          f"Grades of the scored prints are ONLY in scored_grades.csv. Print at actual size and check the 50 mm ruler.")


def checks():
    import tempfile
    sys.path.insert(0, os.path.dirname(HERE))
    from rig_sim import _cartoon_eye
    ok = True

    def check(name, cond):
        nonlocal ok
        print(f"  [{'ok' if cond else 'FAIL'}] {name}")
        ok &= bool(cond)

    with tempfile.TemporaryDirectory() as tmp:
        img_dir = os.path.join(tmp, "raw")
        os.makedirs(img_dir)
        rows = []
        for p in range(40):
            for side in ("left", "right"):
                name = f"{p}_{side}"
                _cartoon_eye(300, seed=p).save(os.path.join(img_dir, name + ".jpeg"))
                rows.append((name, 2 if p % 4 == 0 else 0))
        pd.DataFrame(rows, columns=["image", "level"]).to_csv(os.path.join(tmp, "labels.csv"), index=False)
        pd.DataFrame({"image": ["3_left", "3_right"]}).to_csv(os.path.join(tmp, "test.csv"), index=False)
        out = os.path.join(tmp, "prints")
        ns = argparse.Namespace(images=[img_dir], labels=os.path.join(tmp, "labels.csv"),
                                exclude=[os.path.join(tmp, "test.csv")], n_setup=12, n_scored=10, scored_referable=0.3,
                                out=out, page="letter", diameter=19.0, dpi=150, seed=0, credit="test", pdf=True,
                                batch_name="check")
        make(ns)
        man = pd.read_csv(os.path.join(out, "manifest.csv"), dtype={"image": str})
        grades = pd.read_csv(os.path.join(out, "scored_grades.csv"), dtype={"image": str})
        pat = man["image"].str.rsplit("_", n=1).str[0]
        check("12 set-up + 10 scored prints, every photo once", (man["role"] == "setup").sum() == 12
              and (man["role"] == "scored").sum() == 10 and man["image"].is_unique)
        check("one eye per patient, no patient in both roles", pat.is_unique)
        check("excluded photos never picked", not man["image"].isin(["3_left", "3_right"]).any())
        check("scored prints: 30% referable, grades only in scored_grades.csv",
              (grades["level"] >= 2).sum() == 3 and "level" not in man)
        sheet = Image.open(os.path.join(out, man["sheet_file"].iloc[0]))
        check("sheet is letter size at 150 dpi", sheet.size == (mm(215.9, 150), mm(279.4, 150)))
        # Disc size: the print's black-bordered cell holds a disc 19 mm wide (measured on the page).
        r = man.iloc[0]
        a = np.asarray(sheet.convert("L")).astype(int)
        cy, cx = mm(r["centre_y_mm"], 150), mm(r["centre_x_mm"], 150)
        line = a[cy, cx - mm(10, 150):cx + mm(10, 150)] > 10      # inside the 21 mm black cell
        width_mm = line.sum() / 150 * 25.4
        check(f"disc measures {width_mm:.1f} mm across on the page (asked 19)", abs(width_mm - 19) < 1.0)
        check("PDF written", os.path.exists(os.path.join(out, "prints_scored.pdf")))
        try:
            make(ns)
            check("refuses to overwrite a batch", False)
        except SystemExit:
            check("refuses to overwrite a batch", True)
        ns2 = argparse.Namespace(**{**vars(ns), "out": os.path.join(tmp, "p2"), "n_scored": 70})
        try:
            make(ns2)
            check("refuses when there are not enough patients", False)
        except SystemExit:
            check("refuses when there are not enough patients", True)
    print("print_sheets checks:", "all passed" if ok else "SOME FAILED")
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    if len(sys.argv) > 1 and sys.argv[1] == "check":
        sys.exit(0 if checks() else 1)
    ap.add_argument("--images", nargs="+", required=True, help="folder(s) of RAW photos (not preprocessed)")
    ap.add_argument("--labels", required=True, help="CSV with image, level (and patient): where prints are drawn from")
    ap.add_argument("--exclude", nargs="*", default=[], help="CSVs whose `image` names must never be printed")
    ap.add_argument("--n-setup", type=int, default=240)
    ap.add_argument("--n-scored", type=int, default=200)
    ap.add_argument("--scored-referable", type=float, default=0.30, help="share of referable eyes among scored prints")
    ap.add_argument("--out", required=True)
    ap.add_argument("--page", choices=list(PAGES_MM), default="letter")
    ap.add_argument("--diameter", type=float, default=21.0, help="fundus disc diameter in mm: 20-22 with a 30 D lens (default), 18-19 with a 20 D")
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--credit", default="", help="source/licence line printed on every sheet")
    ap.add_argument("--batch-name", default="batch 1")
    ap.add_argument("--no-pdf", dest="pdf", action="store_false")
    make(ap.parse_args())


if __name__ == "__main__":
    main()
