"""
Turn the JustRAIGS / AIROGS glaucoma training set into one flat photo folder plus a labels CSV,
named so that train.py's patient split works unchanged. Glaucoma arm, SEPARATE from the DR
paper, exp15 and PREREG.md (see GLAUCOMA_PLAN.md).

Dataset: "JustRAIGS challenge training data set" (Zenodo 10035093; the same 101k EyePACS photos
as the "Rotterdam EyePACS AIROGS train set", Zenodo 5793241). Licence CC BY-NC-ND 4.0:
research and education only, no redistribution of the photos; cite the AIROGS/JustRAIGS papers.
Photos from EyePACS LLC, labels from the Rotterdam Eye Hospital graders. Each eye is
"RG" (referable glaucoma) or "NRG" (no referable glaucoma); 3,270 of 101,423 eyes are RG.

Why JustRAIGS's label file and not AIROGS's: it adds "Fellow Eye ID", the other eye of the same
person. Without it, both eyes of one person could land in different splits (the leak the hard
rules forbid). Here the eyes are joined into people (an eye, its fellow, the fellow's fellow...),
and every photo is renamed "<patient>_<eye>", e.g. "ag000000_000000" and "ag000000_081848", so
data.py's load_labels / split_by_patient read the patient from the name as for EyePACS.

Grades: train.py turns `level >= 2` into "referable". RG is written as level 2 and NRG as 0, so
`--target binary` learns "referable glaucoma" with no change to train.py. Do NOT use the ordinal
target on this file: it has no grade 1, 3 or 4, so those cutpoints would mean nothing.

Usage (labels only; prints the counts and writes the CSV):
  python convert_airogs.py --labels JustRAIGS_Train_labels.csv --out <retina-data>/airogs
Labels and photos (each zip is read in turn; the zips can be deleted afterwards):
  python convert_airogs.py --labels JustRAIGS_Train_labels.csv --zips JustRAIGS_Train_0.zip ... --out <retina-data>/airogs
More zips later into the same --out (same label table required, so every eye keeps its split):
  python convert_airogs.py --labels JustRAIGS_Train_labels.csv --zips JustRAIGS_Train_2.zip ... --out <retina-data>/airogs
  Eyes whose photo is not there yet are simply skipped by train.py / glaucoma_probe.py.
Then: preprocess.py --src <out>/photos --dst ... --size 512 --enhance --tight-mask
CPU checks on made-up rows: python convert_airogs.py check (also in selftest.py)
"""

import argparse
import os
import sys
import zipfile

import pandas as pd


def eye_number(eye_id):
    """'TRAIN081848' -> '081848'. Refuses anything else, so a format change cannot slip through."""
    s = str(eye_id).strip()
    if not (s.startswith("TRAIN") and s[5:].isdigit()):
        raise ValueError(f"Unexpected eye id {eye_id!r} (want TRAIN + digits).")
    return s[5:]


def group_patients(eyes, fellows):
    """
    Join eyes into people. eyes[i]'s fellow eye is fellows[i] (None when not given).
    Hand-written union-find: each eye points to a "parent" eye; following parents reaches the
    group's representative. Returns {eye: patient label}, where the label is the group's
    smallest eye number, so it never depends on the file's row order.
    """
    parent = {e: e for e in eyes}

    def root(e):
        while parent[e] != e:
            parent[e] = parent[parent[e]]     # path halving: keeps the chains short
            e = parent[e]
        return e

    for e, f in zip(eyes, fellows):
        if f is None or f not in parent:      # fellow missing, or not in this file (no label)
            continue
        a, b = root(e), root(f)
        if a != b:
            parent[max(a, b)] = min(a, b)
    groups = {}
    for e in eyes:
        groups.setdefault(root(e), []).append(e)
    return {e: min(members) for members in groups.values() for e in members}


def build_table(labels):
    """The JustRAIGS label table (columns 'Eye ID', 'Final Label', 'Fellow Eye ID', ...) -> our CSV."""
    need = {"Eye ID", "Final Label", "Fellow Eye ID"}
    if not need <= set(labels.columns):
        raise SystemExit(f"Label file lacks {sorted(need - set(labels.columns))}: is it JustRAIGS_Train_labels.csv?")
    if labels["Eye ID"].duplicated().any():
        raise SystemExit("Duplicate Eye IDs in the label file.")
    bad = set(labels["Final Label"]) - {"RG", "NRG"}
    if bad:
        raise SystemExit(f"Final Label values other than RG/NRG: {sorted(bad)}")
    eyes = [eye_number(e) for e in labels["Eye ID"]]
    fellows = [None if pd.isna(f) else eye_number(f) for f in labels["Fellow Eye ID"]]
    patient = group_patients(eyes, fellows)
    df = pd.DataFrame({
        "image": [f"ag{patient[e]}_{e}" for e in eyes],
        "level": [2 if g == "RG" else 0 for g in labels["Final Label"]],
        "glaucoma": labels["Final Label"].values,
        "source_id": labels["Eye ID"].values,
    })
    if "Age" in labels.columns:
        df["age"] = labels["Age"].values
    return df.sort_values("image").reset_index(drop=True)


def summary(df):
    people = df["image"].str.split("_").str[0]
    sizes = people.value_counts()
    return (f"{len(df)} eyes of {people.nunique()} people ({(sizes == 2).sum()} with both eyes, "
            f"{(sizes == 1).sum()} with one, {(sizes > 2).sum()} groups of 3+); "
            f"referable glaucoma {int((df['level'] == 2).sum())} ({(df['level'] == 2).mean():.1%})")


def extract_photos(df, zips, photos):
    """Copy each labelled photo out of the zips under its new name. Unlabelled photos are skipped."""
    os.makedirs(photos, exist_ok=True)
    new_name = dict(zip(df["source_id"], df["image"]))
    written, skipped = 0, 0
    for zp in zips:
        with zipfile.ZipFile(zp) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                stem, ext = os.path.splitext(os.path.basename(info.filename))
                if stem not in new_name:
                    skipped += 1
                    continue
                dst = os.path.join(photos, new_name[stem] + ext.lower())
                if os.path.exists(dst):
                    raise SystemExit(f"{dst} already exists (the same photo in two zips?).")
                with z.open(info) as src, open(dst, "wb") as out:
                    while True:
                        chunk = src.read(1 << 20)
                        if not chunk:
                            break
                        out.write(chunk)
                written += 1
        print(f"  {zp}: done ({written} photos so far)")
    missing = len(df) - written
    print(f"{written} photos written, {skipped} photos without a label skipped, "
          f"{missing} labelled eyes without a photo in the zips given.")
    return written


def checks():
    """CPU checks on made-up rows: grouping, names, grades, and train.py's patient split."""
    from data import split_by_patient
    rows = pd.DataFrame({
        "Eye ID": ["TRAIN000003", "TRAIN000001", "TRAIN000002", "TRAIN000004", "TRAIN000005", "TRAIN000009"],
        "Final Label": ["NRG", "RG", "NRG", "RG", "NRG", "NRG"],
        "Fellow Eye ID": ["TRAIN000001", "TRAIN000003", None, "TRAIN000005", "TRAIN000004", "TRAIN000777"],
        "Age": [50, 50, 61, 70, 70, 44],
    })
    df = build_table(rows)
    names = dict(zip(df["source_id"], df["image"]))
    ok = (names["TRAIN000001"] == "ag000001_000001" and names["TRAIN000003"] == "ag000001_000003"
          and names["TRAIN000002"] == "ag000002_000002"          # no fellow: own patient
          and names["TRAIN000009"] == "ag000009_000009"          # fellow without a label: own patient
          and names["TRAIN000005"] == "ag000004_000005")
    ok &= list(df.sort_values("source_id")["level"]) == [2, 0, 0, 2, 0, 0]
    # A chain (A-B, B-C) is one person, whatever the row order.
    g = group_patients(["3", "1", "2"], ["1", "2", None])
    ok &= len(set(g.values())) == 1 and g["3"] == "1"
    # train.py's loader reads the patient from the name; both eyes always share a split.
    df["label"] = (df["level"] >= 2).astype(int)
    df["patient"] = df["image"].str.split("_").str[0]
    big = pd.concat([df.assign(image=df["image"].str.replace("ag", f"ag{k}", regex=False),
                               patient=df["patient"] + str(k)) for k in range(40)])
    tr, va, te = split_by_patient(big, seed=0)
    ok &= not (set(tr["patient"]) & set(va["patient"]) or set(tr["patient"]) & set(te["patient"])
               or set(va["patient"]) & set(te["patient"]))
    for bad in (rows.assign(**{"Final Label": ["RG", "NRG", "MAYBE", "RG", "NRG", "NRG"]}),
                rows.assign(**{"Eye ID": ["x1", "TRAIN000001", "TRAIN000002", "TRAIN000004", "TRAIN000005", "TRAIN000009"]})):
        try:
            build_table(bad)
            ok = False
        except (SystemExit, ValueError):
            pass
    return bool(ok)


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "check":
        ok = checks()
        print("PASS" if ok else "FAIL")
        sys.exit(0 if ok else 1)
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--labels", required=True, help="JustRAIGS_Train_labels.csv (semicolon-separated)")
    p.add_argument("--zips", nargs="*", default=[], help="JustRAIGS_Train_<k>.zip files (optional)")
    p.add_argument("--out", required=True)
    args = p.parse_args()
    labels_path = os.path.join(args.out, "airogs_labels.csv")
    labels = pd.read_csv(args.labels, sep=";")
    df = build_table(labels)
    print(summary(df))
    if os.path.exists(labels_path):
        # A later batch of zips into the same folder (e.g. 2 zips first, the rest later): allowed
        # only if the label table is exactly the one already written, so every eye keeps its name
        # and therefore its split.
        old = pd.read_csv(labels_path, dtype={"image": str})
        same = (len(old) == len(df) and (old["image"].values == df["image"].values).all()
                and (old["level"].values == df["level"].values).all())
        if not same:
            raise SystemExit(f"{labels_path} exists with a different table; use a new --out.")
        if not args.zips:
            raise SystemExit(f"{labels_path} exists; give --zips to add photos, or use a new --out.")
        extract_photos(df, args.zips, os.path.join(args.out, "photos"))
        print("Labels unchanged. Preprocess the new photos into the same processed folder.")
        return
    os.makedirs(args.out, exist_ok=True)
    if args.zips:
        extract_photos(df, args.zips, os.path.join(args.out, "photos"))
    df.to_csv(labels_path, index=False)
    print(f"Wrote {labels_path}. Train with --target binary (RG = level 2, NRG = level 0).")


if __name__ == "__main__":
    main()
