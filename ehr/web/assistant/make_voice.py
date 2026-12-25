"""The assistant's voice: every sound it can ever make, one mp3 and its index (public/assistant/voice.mp3, lib/assistant/clips.json).

The browser plays these clips and nothing else, so no voice service hears the visit, and a word that is not in this list cannot be spoken.
Run once, by hand, when the list changes (the two files are in git):
  pip install kokoro-onnx soundfile; ffmpeg with mp3
  python assistant/make_voice.py <kokoro.onnx> <voices.npz>      # Kokoro-82M, Apache-2.0, voice af_heart
Then listen to the new ones: every clip has to be understood by itself."""
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

HERE = Path(__file__).resolve().parent.parent
VOICE, RATE, GAP = "af_heart", 24000, 0.12

MONTHS = "January February March April May June July August September October November December".split()
DAYS = ("first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth "
        "nineteenth twentieth twenty-first twenty-second twenty-third twenty-fourth twenty-fifth twenty-sixth twenty-seventh twenty-eighth twenty-ninth thirtieth thirty-first").split()
ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()


def number(n):
    return ONES[n] if n < 20 else TENS[n // 10 - 2] + ("-" + ONES[n % 10] if n % 10 else "")


CLIPS = {
    **{f"n{n}": number(n) for n in range(100)},
    **{f"n{n}": t for n, t in {100: "one hundred", 125: "one twenty-five", 150: "one fifty", 160: "one sixty", 200: "two hundred", 250: "two fifty", 300: "three hundred",
                               320: "three twenty", 400: "four hundred"}.items()},
    **{f"m{i + 1}": m for i, m in enumerate(MONTHS)}, **{f"d{i + 1}": d for i, d in enumerate(DAYS)},
    "OD": "Right eye.", "OS": "Left eye.", "OU": "Both eyes.",
    "today": "today.", "on": "on", "minus": "minus", "plus": "plus", "cc": "with correction", "sc": "without correction",
    "pressure": "Pressure.", "vision": "Vision.", "last_visit": "Last visit.", "target": "Target.", "highest": "Highest.", "last_injection": "Last injection.",
    "weeks_ago": "weeks ago.", "week_ago": "week ago.", "days_ago": "days ago.", "day_ago": "day ago.", "months_ago": "months ago.",
    "look": "Please look at the screen.", "on_screen": "It is on the screen.", "none": "Nothing on file.", "closed": "Closed.",
    "no_allergies": "No known allergies.", "not_heard": "Not heard yet.", "assessment": "Assessment.", "plan": "Plan.", "return": "Return visit.", "all_heard": "Assessment, plan and return visit were heard.",
    "drug_aflibercept": "aflibercept.", "drug_eylea": "Eylea.", "drug_eylea_hd": "Eylea, H D.", "drug_bevacizumab": "bevacizumab.", "drug_avastin": "Avastin.", "drug_ranibizumab": "ranibizumab.", "drug_lucentis": "Lucentis.",
    "drug_faricimab": "faricimab.", "drug_vabysmo": "Vabysmo.",
}


def main(model, voices):
    from kokoro_onnx import Kokoro
    kokoro, sound, index, at = Kokoro(model, voices), [], {}, 0
    keep = Path(tempfile.gettempdir()) / "assistant_voice"
    keep.mkdir(exist_ok=True)
    for key, text in CLIPS.items():
        had = keep / f"{hashlib.sha256(f'{VOICE} {text}'.encode()).hexdigest()[:16]}.npy"      # what was made once is not made again (all of it takes 5 minutes)
        if not had.exists():
            a, rate = kokoro.create(text, voice=VOICE, speed=1.0, lang="en-us")
            assert rate == RATE
            np.save(had, np.asarray(a, dtype=np.float32).ravel())
        a = np.load(had)
        loud = np.flatnonzero(np.abs(a) > 0.004)
        a = a[max(0, loud[0] - 480):loud[-1] + 1200]
        a = a * (0.08 / max(1e-6, float(np.sqrt(np.mean(a[np.abs(a) > 0.004] ** 2)))))
        a = np.clip(a, -0.95, 0.95)
        index[key] = {"at": round(at / RATE, 3), "secs": round(len(a) / RATE, 3), "text": text}
        sound += [a, np.zeros(int(GAP * RATE), dtype=np.float32)]
        at += len(a) + int(GAP * RATE)
    with tempfile.TemporaryDirectory() as tmp:
        sf.write(f"{tmp}/v.wav", np.concatenate(sound), RATE)
        (HERE / "public/assistant").mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", f"{tmp}/v.wav", "-c:a", "libmp3lame", "-b:a", "48k", str(HERE / "public/assistant/voice.mp3")], check=True)
    (HERE / "lib/assistant/clips.json").write_text("{\n" + ",\n".join(f"  {json.dumps(k)}: {json.dumps(v)}" for k, v in index.items()) + "\n}\n")
    print(f"{len(index)} clips, {at / RATE:.0f} s")


if __name__ == "__main__":
    main(*sys.argv[1:3])
