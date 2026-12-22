"""Speech recognition metrics: word error rate after normalization, and recall of the CLINICALLY LOADED words
(laterality, negation, numbers, drug names, procedure words, correction cues), which matter far more than "the" or
"um". Breakdowns by noise level, synthetic accent and overlapped speech, plus real-time factor."""
import re
from collections import defaultdict

from ambient_eval import vocab

from .numwords import to_digits

ASR_METRICS_VERSION = "1.0.0"
FILLERS = {"um", "uh", "er", "ah", "mm", "hmm", "okay", "ok", "so", "oh"}
CRITICAL = {
    "laterality": {"right", "left", "both", "od", "os", "ou", "bilateral", "eyes", "eye"} - {"eye", "eyes"},
    "negation": {"no", "not", "denies", "deny", "never", "without", "none", "nothing", "don't", "doesn't", "didn't",
                 "isn't", "aren't", "wasn't", "haven't", "hasn't", "negative", "can't", "won't", "stop", "stopped"},
    "correction": {"actually", "sorry", "correction", "mean", "misread", "scratch", "wait", "instead", "rather"},
}
PROCEDURE_WORDS = {"injection", "laser", "surgery", "biopsy", "iridotomy", "trabeculoplasty", "photocoagulation", "vitrectomy",
                   "retinopexy", "culture", "oct", "angiography", "plugs", "cataract", "gonioscopy", "biometry", "mri", "scan",
                   "drops", "patch", "patching", "glasses"}


def _drug_words() -> set:
    out = set()
    for name, aliases in vocab.MEDICATIONS:
        for n in [name] + list(aliases or []):
            out |= {w for w in re.findall(r"[a-z]+", n.lower()) if len(w) > 4}
    return out


DRUGS = _drug_words()


def normalize(text: str) -> list[str]:
    t = to_digits(text.replace("/", " ").replace("-", " "))
    toks = re.findall(r"[a-z0-9]+(?:'[a-z]+)?(?:\.\d+)?", t.lower())
    # the reference side turns "twenty fifty" and "twenty twenty one" into two numbers ("20 50", "20 21"); Whisper
    # writes "2050" / "2021", so a 4-digit number is split the same way (a run of digits is compared, not its format)
    toks = [x for w in toks for x in ([w[:2], w[2:].lstrip("0") or "0"] if re.fullmatch(r"\d{4}", w) else [w])]
    return [w for w in toks if w not in FILLERS]


def token_class(w: str) -> str | None:
    if re.fullmatch(r"\d+(?:\.\d+)?", w):
        return "number"
    for k, s in CRITICAL.items():
        if w in s:
            return k
    if w in DRUGS:
        return "drug"
    if w in PROCEDURE_WORDS:
        return "procedure"
    return None


def align(ref: list[str], hyp: list[str]) -> tuple[int, int, int, list[bool]]:
    """Levenshtein alignment -> (substitutions, deletions, insertions, per-reference-word 'recognized exactly')."""
    n, m = len(ref), len(hyp)
    d = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        d[i][0] = i
    for j in range(m + 1):
        d[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]))
    i, j, s, dl, ins = n, m, 0, 0, 0
    hit = [False] * n
    while i > 0 or j > 0:
        if i > 0 and j > 0 and d[i][j] == d[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]):
            if ref[i - 1] == hyp[j - 1]:
                hit[i - 1] = True
            else:
                s += 1
            i, j = i - 1, j - 1
        elif i > 0 and d[i][j] == d[i - 1][j] + 1:
            dl, i = dl + 1, i - 1
        else:
            ins, j = ins + 1, j - 1
    return s, dl, ins, hit


def score_segment(gold: str, hyp: str) -> dict:
    r, h = normalize(gold), normalize(hyp)
    s, dl, ins, hit = align(r, h)
    crit = defaultdict(lambda: [0, 0])
    for w, ok in zip(r, hit):
        c = token_class(w)
        if c:
            crit[c][0] += 1
            crit[c][1] += ok
    # a critical word that appears in the transcript but was never said (e.g. "no" inserted) is as dangerous
    extra = defaultdict(int)
    rc = defaultdict(int)
    for w in r:
        rc[w] += 1
    hc = defaultdict(int)
    for w in h:
        hc[w] += 1
    for w, k in hc.items():
        c = token_class(w)
        if c and k > rc.get(w, 0):
            extra[c] += k - rc.get(w, 0)
    return {"ref_words": len(r), "sub": s, "del": dl, "ins": ins, "critical": {k: v for k, v in crit.items()},
            "critical_inserted": dict(extra)}


def _wer(rows):
    n = sum(r["ref_words"] for r in rows)
    return None if not n else round(sum(r["sub"] + r["del"] + r["ins"] for r in rows) / n, 4)


def _crit(rows):
    tot = defaultdict(lambda: [0, 0])
    ins = defaultdict(int)
    for r in rows:
        for k, (a, b) in r["critical"].items():
            tot[k][0] += a
            tot[k][1] += b
        for k, v in r["critical_inserted"].items():
            ins[k] += v
    return {k: {"n": a, "recognized": b, "recall": round(b / a, 4) if a else None, "inserted": ins.get(k, 0)}
            for k, (a, b) in sorted(tot.items())} | {k: {"n": 0, "recognized": 0, "recall": None, "inserted": v}
                                                    for k, v in ins.items() if k not in tot}


def summarize(asr_out: dict) -> dict:
    """asr_out from asr.transcribe -> metrics overall and per noise / accent / overlap, with sample counts."""
    rows = []
    for eid, c in asr_out["cases"].items():
        for s in c["segments"]:
            r = score_segment(s["gold"], s.get("text") or "")
            r.update(encounter_id=eid, noise=s["noise"], accent=s.get("accent") or "n/a", overlap=bool(s.get("overlap")),
                     speaker=s["speaker"], asr_ms=s.get("asr_ms"), audio_s=s.get("audio_s"), error=s.get("asr_error"),
                     empty=not (s.get("text") or "").strip())
            rows.append(r)

    def group(key):
        g = defaultdict(list)
        for r in rows:
            g[str(r[key])].append(r)
        return {k: {"segments": len(v), "words": sum(x["ref_words"] for x in v), "wer": _wer(v), "critical": _crit(v)}
                for k, v in sorted(g.items())}
    timed = [r for r in rows if r["asr_ms"] and r["audio_s"]]
    rtf = sorted(r["asr_ms"] / 1000 / r["audio_s"] for r in timed)
    lat = sorted(r["asr_ms"] for r in timed)
    pct = lambda xs, q: None if not xs else round(xs[min(len(xs) - 1, int(q * (len(xs) - 1) + 0.5))], 3)  # noqa: E731
    return {
        "version": ASR_METRICS_VERSION, "engine": asr_out["engine"], "cut": asr_out["cut"], "info": asr_out.get("info"),
        "cases": len(asr_out["cases"]), "segments": len(rows), "words": sum(r["ref_words"] for r in rows),
        "wer": _wer(rows), "critical": _crit(rows),
        "by_noise": group("noise"), "by_accent": group("accent"), "by_overlap": group("overlap"), "by_speaker": group("speaker"),
        "failures": {"errors": sum(1 for r in rows if r["error"]), "empty_transcripts": sum(1 for r in rows if r["empty"])},
        "latency_ms_per_window": {"n": len(lat), "p50": pct(lat, 0.5), "p95": pct(lat, 0.95)},
        "real_time_factor": {"n": len(rtf), "p50": pct(rtf, 0.5), "p95": pct(rtf, 0.95),
                             "note": "processing seconds per second of audio on this machine's CPU (onnxruntime-node)"},
    }


def examples(asr_out: dict, n: int = 8) -> list[dict]:
    """Worst segments by critical-word misses, then WER (development split only: never call on held-out)."""
    out = []
    for eid, c in asr_out["cases"].items():
        for s in c["segments"]:
            r = score_segment(s["gold"], s.get("text") or "")
            miss = sum(a - b for a, b in r["critical"].values()) + sum(r["critical_inserted"].values())
            out.append((miss, (r["sub"] + r["del"] + r["ins"]) / max(1, r["ref_words"]),
                        {"encounter_id": eid, "segment": s["id"], "noise": s["noise"], "accent": s.get("accent"),
                         "overlap": s.get("overlap"), "said": s["gold"], "heard": s.get("text"), "critical_misses": miss}))
    out.sort(key=lambda x: (-x[0], -x[1]))
    return [x[2] for x in out[:n] if x[0] or x[1]]
