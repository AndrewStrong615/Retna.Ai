"""Stage 1: speech recognition, measured on its own (before any extraction).

Engines:
- oracle:    the written conversation itself (no recognition errors). The upper bound for later stages.
- simulated: deterministic, seeded corruption of the written text (eye words, numbers, negations, drug names, short
             words), with more errors for louder noise, synthetic accents and overlapped speech. NOT a speech model and
             NOT evidence of Whisper accuracy: it exists so the error-propagation path into extraction can be tested
             offline. Its numbers are labelled simulated everywhere.
- whisper:   the production model and library (onnx-community/whisper-base.en through @huggingface/transformers,
             pipeline_eval/whisper_node/transcribe.mjs) on the synthetic audio. Free (runs locally) but needs the model
             files from huggingface.co once, or --whisper-model-dir with a local copy.

Two ways to cut the audio, reported separately:
- segments: each final segment's own time window (with any overlapping cross-talk in it) and its true speaker label.
            Isolates recognition errors; speaker labels come from the reference (diarization is NOT measured).
- chunked:  12-second windows over the whole visit, as the web app's dictation does (useDictation.ts), with no speaker
            labels at all (speaker "unknown"): what the ambient service would get without a diarization step."""
import json
import os
import pathlib
import random
import re
import shutil
import subprocess
import time

from . import audio

HERE = pathlib.Path(__file__).resolve().parent
NODE_DIR = HERE / "whisper_node"
WHISPER_MODEL = "onnx-community/whisper-base.en"   # ehr/web/lib/whisper.worker.ts
WHISPER_DTYPE = "q8"                                 # the WebAssembly path's dtype in that worker
CHUNK_S = 12.0                                       # ehr/web/lib/useDictation.ts SEGMENT_SECONDS

# ---------------------------------------------------------------- simulated recognizer (offline, labelled)
CONFUSE = {"right": ["write", "light", "bright"], "left": ["lift", "let", "lest"], "fifteen": ["fifty"],
           "thirteen": ["thirty"], "fourteen": ["forty"], "sixteen": ["sixty"], "eighteen": ["eighty"],
           "nineteen": ["ninety"], "seventeen": ["seventy"], "no": ["know", ""], "not": ["now", ""], "don't": ["do", "won't"],
           "latanoprost": ["lantern post"], "timolol": ["timber"], "brimonidine": ["bremen dean"],
           "moxifloxacin": ["moxi flock sin"], "prednisolone": ["prednisone"], "cyclosporine": ["cyclone sporting"],
           "ketorolac": ["ketorol ack"], "eylea": ["a leah"], "vabysmo": ["fabis mo"], "avastin": ["of a stain"],
           "twice": ["thrice"], "four": ["for"], "two": ["to"]}
LEVEL_RATE = {"quiet": 0.02, "moderate": 0.06, "loud": 0.14}


def simulate(text: str, noise: str, accent: str, overlap: bool, seed: str) -> str:
    rng = random.Random(seed)
    p = LEVEL_RATE[noise] * (1.6 if "synthetic" in accent else 1.0) * (1.8 if overlap else 1.0)
    out = []
    for w in text.split():
        core = re.sub(r"[^\w']", "", w).lower()
        r = rng.random()
        if core in CONFUSE and r < p * 3:            # clinically loaded words are the ones that matter: weight them up
            sub = rng.choice(CONFUSE[core])
            if sub:
                out.append(sub)
            continue
        if r < p * 0.4 and len(core) <= 3:
            continue                                   # dropped short word
        out.append(w)
    return " ".join(out)


# ---------------------------------------------------------------- real recognizer (local, same model as the web app)
class WhisperUnavailable(RuntimeError):
    pass


def whisper_preflight(model_dir: str | None = None) -> list[str]:
    probs = []
    if not shutil.which("node"):
        probs.append("node is not installed")
    if not (NODE_DIR / "node_modules" / "@huggingface" / "transformers").exists():
        probs.append("run `npm ci` (or npm install) in pipeline_eval/whisper_node first")
    if model_dir and not pathlib.Path(model_dir).exists():
        probs.append(f"--whisper-model-dir {model_dir} does not exist")
    return probs


def run_whisper(items: list[dict], model_dir: str | None = None, timeout_s: int = 7200) -> tuple[dict, dict]:
    """items: [{"id", "wav", "start_s", "end_s"}] -> ({id: {"text", "ms", "audio_s"} | {"error"}}, info)."""
    probs = whisper_preflight(model_dir)
    if probs:
        raise WhisperUnavailable("; ".join(probs))
    req = {"model": WHISPER_MODEL, "dtype": WHISPER_DTYPE, "items": items}
    if model_dir:
        req["local_model_path"] = str(model_dir)
    env = dict(os.environ, NODE_USE_ENV_PROXY="1")   # model download goes through the environment's proxy, if any
    t0 = time.perf_counter()
    p = subprocess.run(["node", "transcribe.mjs"], input=json.dumps(req), text=True, capture_output=True,
                       cwd=str(NODE_DIR), timeout=timeout_s, env=env)
    out, info = {}, {"model": WHISPER_MODEL, "dtype": WHISPER_DTYPE, "runtime": "onnxruntime-node (CPU)"}
    for line in p.stdout.splitlines():
        row = json.loads(line)
        if row.get("ready"):
            info["load_ms"] = row["load_ms"]
        elif "id" in row:
            out[row["id"]] = row
    if "load_ms" not in info:
        msg = p.stderr.strip().splitlines()
        hint = next((ln for ln in msg if "ENOTFOUND" in ln or "fetch failed" in ln or "403" in ln), msg[-1] if msg else "")
        raise WhisperUnavailable(f"Whisper model could not be loaded ({hint.strip()[:200]}). The model files come from "
                                 "huggingface.co: allow that host or pass --whisper-model-dir with a local copy.")
    info["wall_s"] = round(time.perf_counter() - t0, 2)
    return out, info


# ---------------------------------------------------------------- transcripts for the next stage
def transcribe(rows, split: str, engine: str, cut: str = "segments", model_dir: str | None = None) -> dict:
    """-> {"engine", "cut", "cases": {eid: {"segments": [conversation segments with recognized text], "items": [...]}},
    "info"}. Speaker labels: from the reference for cut=segments; 'unknown' for cut=chunked."""
    if engine == "oracle" and cut == "chunked":
        raise ValueError("the oracle transcript has no audio timeline: use --cut segments")
    if engine != "oracle":
        audio.build(rows, split)
    cases, info = {}, {"engine": engine, "cut": cut}
    jobs = []
    for conv, _, plan in rows:
        eid = conv["encounter_id"]
        gold = {s["id"]: s for s in conv["segments"] if s["final"]}
        tl = audio.timeline(split, eid) if engine != "oracle" else {"segments": [], "noise": plan["noise"], "duration_s": 0}
        segs = []
        if cut == "segments":
            for k, s in enumerate(conv["segments"]):
                if not s["final"]:
                    continue
                t = next((x for x in tl["segments"] if x["id"] == s["id"]), None)
                segs.append({"id": s["id"], "speaker": s["speaker"], "gold": s["text"], "start_ms": s["start_ms"],
                             "end_ms": s["end_ms"], "voice": t and t["voice"], "accent": t and t["accent"],
                             "overlap": bool(t and (t["overlap"] or t["crosstalk"])), "noise": plan["noise"],
                             "window": t and (max(0.0, t["start_s"] - 0.15), t["end_s"] + 0.15)})
        else:
            dur = tl["duration_s"] if engine != "oracle" else 0
            n = max(1, int(-(-dur // CHUNK_S)))
            for i in range(n):
                a, z = i * CHUNK_S, min(dur, (i + 1) * CHUNK_S)
                inside = [x for x in tl["segments"] if x["start_s"] < z and x["end_s"] > a]
                segs.append({"id": f"c{i + 1}", "speaker": "unknown", "gold": " ".join(gold[x["id"]]["text"] for x in inside),
                             "start_ms": int(a * 1000), "end_ms": int(z * 1000) or 1, "noise": plan["noise"],
                             "window": (a, z), "voice": None, "accent": None, "overlap": any(x["crosstalk"] for x in inside)})
        cases[eid] = {"segments": segs, "duration_s": tl["duration_s"]}
        for s in segs:
            if engine == "oracle":
                s["text"] = s["gold"]
            elif engine == "simulated":
                s["text"] = simulate(s["gold"], s["noise"], s["accent"] or "", s["overlap"], f"{eid}/{s['id']}")
            else:
                jobs.append({"id": f"{eid}|{s['id']}", "wav": str(audio.CACHE / split / f"{eid}.wav"),
                             "start_s": s["window"][0], "end_s": s["window"][1]})
    if engine == "whisper":
        res, winfo = run_whisper(jobs, model_dir)
        info.update(winfo)
        for eid, c in cases.items():
            for s in c["segments"]:
                r = res.get(f"{eid}|{s['id']}", {"error": "no result"})
                s["text"], s["asr_ms"], s["asr_error"] = r.get("text", ""), r.get("ms"), r.get("error")
                s["audio_s"] = r.get("audio_s")
    return {"engine": engine, "cut": cut, "cases": cases, "info": info}


def as_conversation(eid: str, segs: list[dict]) -> dict:
    """Recognized segments -> the ambient service's input (empty recognitions dropped, as the app would)."""
    out, t = [], 0
    for s in segs:
        text = (s.get("text") or "").strip()
        if not text:
            continue
        a = max(s["start_ms"], t)
        out.append({"id": s["id"], "speaker": s["speaker"], "text": text, "start_ms": a, "end_ms": max(a + 1, s["end_ms"]),
                    "final": True})
        t = a
    return {"schema_version": "1.0", "encounter_id": eid, "segments": out}
