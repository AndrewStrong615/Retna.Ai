"""Keep conversation content out of logs, exceptions and telemetry.

- AmbientError messages are fixed phrases plus counts/ids; they never carry transcript words, and the original
  provider exception is not chained (its message could echo request content).
- log() accepts only numbers, booleans, ids and short enum-like strings; anything longer than 64 characters or
  containing spaces is dropped, so a transcript can't be logged by accident.
"""
import logging

logger = logging.getLogger("aetheris.ambient")


class AmbientError(Exception):
    """kind: consent | not_authorized | unavailable | timeout | rate_limited | refused | invalid_output | bad_input"""
    def __init__(self, kind: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.kind, self.retryable = kind, retryable


class ConsentError(AmbientError):
    def __init__(self, message: str):
        super().__init__("consent", message, False)


def _safe(v):
    if isinstance(v, (bool, int, float)) or v is None:
        return v
    s = str(v)
    return s if len(s) <= 64 and " " not in s and "\n" not in s else "[dropped]"


def log(_event: str, **fields):
    logger.info("ambient.%s %s", _event, " ".join(f"{k}={_safe(v)}" for k, v in sorted(fields.items())))
