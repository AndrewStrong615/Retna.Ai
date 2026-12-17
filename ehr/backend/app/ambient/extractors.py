"""Extractor interface. An extractor turns utterances it has not seen into facts; the session caches the result
by utterance key, so only new or changed utterances are ever sent to it (incremental processing)."""
import os
from dataclasses import dataclass

from . import rules
from .privacy import AmbientError
from .transcript import Utterance


@dataclass
class Usage:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    dropped: int = 0          # provider facts whose quote was not in the cited words
    quarantined: int = 0      # provider facts whose structured value the quoted words do not support
    eye_removed: int = 0      # provider eye labels removed because the words did not say which eye


class RuleExtractor:
    """Simulated: deterministic patterns (rules.py). Never presented as AI output."""
    name = "simulated"
    simulated = True
    needs_deid = False
    model = "ambient rule extractor (simulated, not AI)"
    version = rules.VERSION
    prompt_version = None

    def extract_many(self, todo: list[Utterance], all_utts: list[Utterance], usage: Usage, should_stop=None) -> dict[str, rules.Extraction]:
        out = {}
        for u in todo:
            if should_stop is not None and should_stop():
                raise Cancelled()
            out[u.key] = rules.extract(u.speaker, u.text)
        return out


class Cancelled(Exception):
    """Raised by an extractor between batches when the session's consent or transcript generation changed."""


def ensure_allowed(extractor):
    """The ONE production rule, applied wherever a session is created (constructor, restore, process(), CLI, router):
    a simulated extractor is refused in production, whoever built it. There is no fallback to simulation."""
    from .. import config
    if extractor is None:
        raise AmbientError("not_configured", "no ambient extractor given (use default_extractor())")
    if getattr(extractor, "simulated", True) and config.mode() == "production":
        raise AmbientError("not_authorized", "the simulated ambient extractor is refused in production")
    return extractor


def default_extractor():
    """AMBIENT_PROVIDER=simulated (default) | anthropic. The real provider also needs AMBIENT_ALLOW_PAID_CALLS=1."""
    p = os.environ.get("AMBIENT_PROVIDER", "simulated")
    if p == "anthropic":
        from .claude import ClaudeExtractor
        return ClaudeExtractor()
    if p != "simulated":
        raise AmbientError("bad_input", "AMBIENT_PROVIDER must be simulated or anthropic")
    return ensure_allowed(RuleExtractor())
