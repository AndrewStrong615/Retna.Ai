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


class RuleExtractor:
    """Simulated: deterministic patterns (rules.py). Never presented as AI output."""
    name = "simulated"
    simulated = True
    needs_deid = False
    model = "ambient rule extractor (simulated, not AI)"
    version = rules.VERSION
    prompt_version = None

    def extract_many(self, todo: list[Utterance], all_utts: list[Utterance], usage: Usage) -> dict[str, rules.Extraction]:
        return {u.key: rules.extract(u.speaker, u.text) for u in todo}


def default_extractor():
    """AMBIENT_PROVIDER=simulated (default) | anthropic. The real provider also needs AMBIENT_ALLOW_PAID_CALLS=1."""
    from .. import config
    p = os.environ.get("AMBIENT_PROVIDER", "simulated")
    if p == "anthropic":
        from .claude import ClaudeExtractor
        return ClaudeExtractor()
    if p != "simulated":
        raise AmbientError("bad_input", "AMBIENT_PROVIDER must be simulated or anthropic")
    if config.mode() == "production":
        raise AmbientError("not_authorized", "the simulated ambient extractor is refused in production")
    return RuleExtractor()
