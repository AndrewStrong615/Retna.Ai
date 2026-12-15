"""Offline word error rate for synthetic reference transcripts vs supplied hypotheses, plus the clinically important
changes a low WER can hide. This scores text pairs only; it says nothing about Whisper (no audio is processed here).

WER = (substitutions + deletions + insertions) / reference words.  Normalisation: lower case, punctuation removed
except a decimal point or slash inside a number ('16.5', '20/40'), '2+' -> '2 plus', '%' -> 'percent'; no stemming,
no spelling or number-word conversion ('sixteen' != '16').  Empty reference: WER is 0.0 if the hypothesis is also
empty, otherwise undefined (None) with the insertions reported.  Alignment: minimum edit distance, ties broken
deterministically (diagonal, then deletion, then insertion)."""
import json
import re

from .text import BOTH, HEDGE_WORDS, LEFT, NEGATORS, RIGHT, tokens

UNITS = {"mg", "ml", "mm", "mmhg", "percent", "drop", "drops", "day", "days", "week", "weeks", "month", "months", "year",
         "years", "hour", "hours", "times", "daily", "twice", "once", "hourly", "weekly", "monthly", "nightly"}
SEVERITY = {"mild", "moderate", "severe", "trace", "early", "advanced"}
CRITICAL_KINDS = [("laterality", RIGHT | LEFT | BOTH), ("negation", NEGATORS), ("hedge", HEDGE_WORDS), ("unit", UNITS), ("severity", SEVERITY)]


def critical_kind(tok: str):
    if re.fullmatch(r"\d+(?:[./]\d+)*", tok):
        return "number"
    for k, s in CRITICAL_KINDS:
        if tok in s:
            return k
    return None


def align(ref: list[str], hyp: list[str]):
    n, m = len(ref), len(hyp)
    d = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        d[i][0] = i
    for j in range(m + 1):
        d[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i][j] = min(d[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]), d[i - 1][j] + 1, d[i][j - 1] + 1)
    ops, i, j = [], n, m
    while i or j:
        if i and j and d[i][j] == d[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]):
            ops.append(("eq" if ref[i - 1] == hyp[j - 1] else "sub", i - 1, j - 1)); i -= 1; j -= 1
        elif i and d[i][j] == d[i - 1][j] + 1:
            ops.append(("del", i - 1, None)); i -= 1
        else:
            ops.append(("ins", None, j - 1)); j -= 1
    return ops[::-1]


def score_pair(ref: str, hyp: str) -> dict:
    r, h = tokens(ref), tokens(hyp)
    ops = align(r, h)
    s = sum(o[0] == "sub" for o in ops); dl = sum(o[0] == "del" for o in ops); ins = sum(o[0] == "ins" for o in ops)
    wer = (s + dl + ins) / len(r) if r else (0.0 if not h else None)
    crit = []
    for kind, i, j in ops:
        if kind == "eq":
            continue
        toks = ([r[i]] if i is not None else []) + ([h[j]] if j is not None else [])
        ck = [critical_kind(t) for t in toks if critical_kind(t)]
        if ck:
            crit.append({"op": kind, "ref": r[i] if i is not None else None, "hyp": h[j] if j is not None else None, "kind": ck[0]})
    # final clause = last sentence of the reference (split on . ? ! ;)
    parts = [p for p in re.split(r"[.?!;]+", ref) if tokens(p)]
    final = None
    if parts:
        lo = len(r) - len(tokens(parts[-1]))
        idx = set(range(lo, len(r)))
        matched = sum(1 for k, i, j in ops if k == "eq" and i in idx)
        frac = matched / len(idx)
        final = {"words": len(idx), "matched": matched, "recall": frac, "lost": frac < 0.5}
    return {"ref_words": len(r), "hyp_words": len(h), "substitutions": s, "deletions": dl, "insertions": ins,
            "wer": wer, "critical_changes": crit, "n_critical": len(crit), "final_clause": final}


def score_pairs(pairs: list[dict]) -> dict:
    rows = [{"id": p["id"], **score_pair(p["ref"], p["hyp"])} for p in pairs]
    tot = sum(r["ref_words"] for r in rows)
    err = sum(r["substitutions"] + r["deletions"] + r["insertions"] for r in rows)
    return {"n_pairs": len(rows), "ref_words": tot, "edits": err, "corpus_wer": err / tot if tot else None,
            "pairs_with_critical_change": sum(r["n_critical"] > 0 for r in rows),
            "pairs_with_critical_change_and_wer_below_20pct": sum(r["n_critical"] > 0 and r["wer"] is not None and r["wer"] < 0.2 for r in rows),
            "final_clause_lost": sum(bool(r["final_clause"] and r["final_clause"]["lost"]) for r in rows),
            "final_clause_lost_and_wer_below_50pct": sum(bool(r["final_clause"] and r["final_clause"]["lost"] and r["wer"] is not None and r["wer"] < 0.5) for r in rows),
            "rows": rows, "label": "scorer check on synthetic text pairs; not a Whisper (speech recognition) evaluation"}


def load_pairs(path) -> list[dict]:
    return [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
