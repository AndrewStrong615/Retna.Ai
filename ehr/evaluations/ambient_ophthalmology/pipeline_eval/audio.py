"""Synthetic visit audio: every final segment spoken by a synthetic voice (eSpeak NG), placed on one timeline with
real overlaps for interruptions, then mixed with synthetic clinic noise at a fixed signal-to-noise ratio.

What this is and is not: eSpeak NG is a formant synthesizer. Its voices are robotic, and its "accents" are eSpeak's
English regional voices or a non-English voice reading English text. That makes the audio reproducible, free and
patient-free, and good for finding where the pipeline breaks (numbers, eye words, negations, overlaps, noise). It is
NOT a measure of speech recognition accuracy on real clinic recordings, which needs consented human recordings.

Output (git-ignored cache, rebuilt on demand): pipeline_audio/<split>/<encounter>.wav (16 kHz mono, int16) and
<encounter>.json (the timeline: where each segment sits in the audio, its voice, overlap flag), plus a manifest with
sha256 per file and the eSpeak version, so a run can say exactly which audio it heard."""
import hashlib
import json
import pathlib
import subprocess
import wave

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
CACHE = ROOT / "pipeline_audio"
RATE = 16000
AUDIO_VERSION = "1.0.0"   # bump when synthesis, timing or noise rules change

# name: (eSpeak voice, words per minute, pitch 0-99, accent group reported in breakdowns, relative gain dB)
PROFILES = {
    "us_m": ("en-us", 165, 40, "US English", 0), "us_m2": ("en-us+m3", 160, 30, "US English", 0),
    "us_f": ("en-us+f3", 165, 60, "US English", 0), "us_f2": ("en-us+f2", 170, 55, "US English", 0),
    "rp_f": ("en-gb-x-rp+f2", 165, 55, "British RP", 0), "rp_m": ("en-gb-x-rp", 160, 40, "British RP", 0),
    "scot_m": ("en-gb-scotland", 160, 35, "Scottish (synthetic)", 0),
    "carib_f": ("en-029+f4", 165, 60, "Caribbean (synthetic)", 0), "carib_m": ("en-029", 160, 40, "Caribbean (synthetic)", 0),
    "wmid_m": ("en-gb-x-gbcwmd", 160, 40, "West Midlands (synthetic)", 0),
    "wmid_f": ("en-gb-x-gbcwmd+f2", 165, 55, "West Midlands (synthetic)", 0),
    "es_m": ("es", 150, 40, "Spanish-accented (synthetic)", 0), "es_f": ("es+f3", 150, 60, "Spanish-accented (synthetic)", 0),
    "hi_m": ("hi", 150, 40, "Hindi-accented (synthetic)", 0), "hi_f": ("hi+f2", 150, 60, "Hindi-accented (synthetic)", 0),
    "de_f": ("de+f2", 150, 55, "German-accented (synthetic)", 0), "de_m": ("de", 150, 40, "German-accented (synthetic)", 0),
    "vi_f": ("vi+f2", 145, 60, "Vietnamese-accented (synthetic)", 0),
    "child": ("en-us+f5", 175, 90, "child voice", 0),
    "tv": ("en-gb-x-rp+m2", 170, 45, "television in the room", -12),
}
# noise level: (speech-to-noise ratio in dB, extras)
NOISE = {"quiet": (35, ()), "moderate": (15, ("hum", "beeps")), "loud": (6, ("hum", "beeps", "babble", "door"))}


def espeak_version() -> str:
    try:
        return subprocess.run(["espeak-ng", "--version"], capture_output=True, text=True).stdout.strip()
    except FileNotFoundError:
        return "espeak-ng not installed"


def _read_wav(b: bytes) -> tuple[np.ndarray, int]:
    import io
    with wave.open(io.BytesIO(b)) as w:
        sr, n = w.getframerate(), w.getnframes()
        x = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768.0
    return x, sr


def resample(x: np.ndarray, sr_in: int, sr_out: int = RATE) -> np.ndarray:
    """Band-limited resampling by FFT (numpy only)."""
    if sr_in == sr_out or len(x) == 0:
        return x.astype(np.float32)
    n_out = int(round(len(x) * sr_out / sr_in))
    X = np.fft.rfft(x)
    keep = n_out // 2 + 1
    Y = np.zeros(keep, dtype=complex)
    m = min(keep, len(X))
    Y[:m] = X[:m]
    return (np.fft.irfft(Y, n_out) * (n_out / len(x))).astype(np.float32)


def synth(text: str, profile: str) -> np.ndarray:
    voice, wpm, pitch, _, gain_db = PROFILES[profile]
    p = subprocess.run(["espeak-ng", "-v", voice, "-s", str(wpm), "-p", str(pitch), "--stdout", text],
                       capture_output=True, check=True)
    x, sr = _read_wav(p.stdout)
    x = resample(x, sr)
    rms = float(np.sqrt(np.mean(x ** 2))) or 1.0
    return x * (10 ** (-20 / 20) / rms) * (10 ** (gain_db / 20))   # every voice at -20 dBFS RMS before its gain


def _pink(n: int, rng) -> np.ndarray:
    X = np.fft.rfft(rng.standard_normal(n))
    f = np.arange(len(X)); f[0] = 1
    y = np.fft.irfft(X / np.sqrt(f), n)
    return (y / (np.sqrt(np.mean(y ** 2)) or 1)).astype(np.float32)


BABBLE = ["The parking garage is closing early tonight.", "Did anyone see my coffee mug on the counter?",
          "We need more paper for the printer at the front desk.", "The weather is supposed to clear up by Friday."]


def noise_track(n: int, level: str, rng) -> np.ndarray:
    snr, extras = NOISE[level]
    y = _pink(n, rng) * 10 ** ((-20 - snr) / 20)
    t = np.arange(n) / RATE
    if "hum" in extras:
        y += (0.5 * np.sin(2 * np.pi * 120 * t) + 0.25 * np.sin(2 * np.pi * 240 * t)).astype(np.float32) * 10 ** ((-26 - snr) / 20)
    if "beeps" in extras:
        for start in rng.uniform(0, max(1, t[-1] - 1), size=max(1, int(t[-1] // 15))):
            i, j = int(start * RATE), int((start + 0.15) * RATE)
            y[i:j] += (np.sin(2 * np.pi * 1000 * t[: j - i]) * 10 ** ((-24 - snr / 2) / 20)).astype(np.float32)
    if "babble" in extras:   # time-REVERSED synthetic chatter: speech-like noise without intelligible words
        for k, sent in enumerate(BABBLE):
            b = synth(sent, ["rp_m", "us_f2", "wmid_m", "carib_f"][k])[::-1] * 10 ** ((-snr - 3) / 20)
            for start in range(int(rng.uniform(0, 2) * RATE), n, len(b) + RATE * 3):
                seg = b[: max(0, min(len(b), n - start))]
                y[start:start + len(seg)] += seg
    if "door" in extras:
        i = int(rng.uniform(0.2, 0.8) * n)
        burst = rng.standard_normal(int(0.08 * RATE)).astype(np.float32) * np.exp(-np.linspace(0, 6, int(0.08 * RATE)))
        y[i:i + len(burst)] += burst[: max(0, n - i)] * 0.3
    return y


def render(conv: dict, plan: dict) -> tuple[np.ndarray, dict]:
    """One case -> (16 kHz float audio, timeline). Deterministic for a given eSpeak version and seed."""
    rng = np.random.default_rng(plan["seed"])
    text = {s["id"]: s["text"] for s in conv["segments"] if s["final"]}
    clips, timeline = [], []
    cursor, prev = 0.4, None
    for sp in plan["segments"]:
        x = synth(text[sp["id"]], sp["voice"])
        dur = len(x) / RATE
        start = prev["start_s"] + 0.5 * prev["dur_s"] if (sp["overlap"] and prev) else cursor + 0.35
        rec = {"id": sp["id"], "speaker": sp["speaker"], "voice": sp["voice"], "accent": PROFILES[sp["voice"]][3],
               "overlap": sp["overlap"], "start_s": round(start, 3), "dur_s": round(dur, 3), "end_s": round(start + dur, 3)}
        clips.append((start, x))
        timeline.append(rec)
        cursor = max(cursor, start + dur)
        prev = rec
    n = int((cursor + 0.6) * RATE)
    mix = np.zeros(n, dtype=np.float32)
    for start, x in clips:
        i = int(start * RATE)
        mix[i:i + len(x)] += x[: n - i]
    mix += noise_track(n, plan["noise"], rng)
    peak = float(np.max(np.abs(mix))) or 1.0
    if peak > 0.99:
        mix *= 0.99 / peak
    for rec in timeline:   # which other segments overlap this one in time (cross-talk)
        rec["crosstalk"] = [o["id"] for o in timeline if o is not rec and o["start_s"] < rec["end_s"] and o["end_s"] > rec["start_s"]]
    return mix, {"encounter_id": conv["encounter_id"], "noise": plan["noise"], "snr_db": NOISE[plan["noise"]][0],
                 "duration_s": round(n / RATE, 3), "segments": timeline}


def write_wav(path: pathlib.Path, x: np.ndarray):
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE); w.writeframes(pcm)


def read_wav16(path: pathlib.Path) -> np.ndarray:
    x, sr = _read_wav(path.read_bytes())
    assert sr == RATE
    return x


def build(rows, split: str, force: bool = False) -> dict:
    """Render every case of a split into the cache (skips files already built with the same plan + eSpeak)."""
    out = CACHE / split
    out.mkdir(parents=True, exist_ok=True)
    ver = espeak_version()
    man_path = out / "manifest.json"
    man = json.loads(man_path.read_text()) if man_path.exists() else {}
    if man.get("espeak") != ver or man.get("audio_version") != AUDIO_VERSION:
        man = {}
    files = man.get("files", {})
    for conv, _, plan in rows:
        eid = conv["encounter_id"]
        key = hashlib.sha256(json.dumps([conv["segments"], plan], sort_keys=True).encode()).hexdigest()
        wav, tl = out / f"{eid}.wav", out / f"{eid}.json"
        if not force and files.get(eid, {}).get("plan_sha256") == key and wav.exists() and tl.exists():
            continue
        mix, timeline = render(conv, plan)
        write_wav(wav, mix)
        tl.write_text(json.dumps(timeline, indent=1))
        files[eid] = {"plan_sha256": key, "wav_sha256": hashlib.sha256(wav.read_bytes()).hexdigest(),
                      "duration_s": timeline["duration_s"]}
    man = {"audio_version": AUDIO_VERSION, "espeak": ver, "rate": RATE, "split": split, "files": files,
           "note": "synthetic eSpeak NG voices + synthetic noise; not real speech"}
    man_path.write_text(json.dumps(man, indent=1))
    return man


def timeline(split: str, eid: str) -> dict:
    return json.loads((CACHE / split / f"{eid}.json").read_text())
