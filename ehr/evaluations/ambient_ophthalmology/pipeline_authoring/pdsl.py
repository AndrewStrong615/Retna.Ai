"""Authoring helpers for the PIPELINE cases (audio -> Whisper -> extraction -> review).

Reuses the conversation benchmark's language (authoring/dsl.py: DR, PT, ex(), med(), no(), warn(), ...) so references
mean exactly what they mean there, and adds one thing: an `audio` plan per case (which synthetic voice speaks each
role and how much background noise). Everything is synthetic; no real patient, voice or recording is used."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "authoring"))

import dsl  # noqa: E402
from dsl import (DR, FAM, INT, OTH, PT, RN, TECH, declined, dx, ex, fu, hist, meas, med, no, order, proc,  # noqa: E402,F401
                 sym, test, warn)

# Default voice per role (profiles in pipeline_eval/audio.py). A case's audio={"voices": {...}} overrides them.
DEFAULT_VOICES = {DR: "us_m", PT: "us_f", TECH: "rp_f", FAM: "carib_f", RN: "us_f2", INT: "rp_m", OTH: "wmid_m"}
NOISE = ("quiet", "moderate", "loud")


def pcase(id, family, specialty, complexity, features, title, segments, facts, absent=(), warnings=(), dangers=(),
          acceptable=(), audio=None):
    dsl.case(id, family, specialty, complexity, features, title, segments, facts, absent=absent, warnings=warnings,
             dangers=dangers, acceptable=acceptable)
    a = dict(audio or {})
    a.setdefault("noise", "quiet")
    if a["noise"] not in NOISE:
        raise ValueError(f"{id}: noise must be one of {NOISE}")
    dsl.CASES[-1]["audio"] = a
