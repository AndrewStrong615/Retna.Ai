"""Keep patient data out of the server's own log lines (the database's audit trail is the place that says who saw what).

- The access log (uvicorn.access) prints every request's address: the part after "?" is dropped, and so is the token of a
  signed image link. The app sends names only in request bodies (POST /patients/search), so this is the second lock.
- An unexpected error is logged with its whole traceback, and a database or validation error quotes the value it could not
  use. In production the log gets the error's type, its database code and where in the code it happened, not its text.
"""
import logging
import re
import traceback

import psycopg

from . import config

_TOKEN = re.compile(r"(/imaging/content/)[^/?\s]+")


def path(p: str) -> str:
    return _TOKEN.sub(r"\1...", p.split("?", 1)[0])


def error(exc: BaseException) -> str:
    """What a log line may say about an error."""
    if config.mode() != "production":
        return f"{type(exc).__name__}: {exc}"
    state = getattr(exc, "sqlstate", None)
    return type(exc).__name__ + (f" (SQLSTATE {state})" if state else "")


_E = psycopg.errors
_UNUSABLE = (_E.DatetimeFieldOverflow, _E.InvalidDatetimeFormat, _E.NumericValueOutOfRange, _E.CharacterNotInRepertoire, _E.UntranslatableCharacter)


def unusable(exc) -> bool:
    """A value PostgreSQL cannot hold. (A NUL character is refused by the driver: a bare DataError; half a character already by
    Python.) Other data errors, such as a division by zero, are bugs of ours."""
    if isinstance(exc, UnicodeEncodeError):
        return exc.reason == "surrogates not allowed"
    return type(exc) is psycopg.DataError or isinstance(exc, _UNUSABLE)


def frames(exc):
    """The traceback without any error text: chained errors first, as Python prints them."""
    out, seen = [], set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        out.insert(0, "".join(traceback.format_tb(exc.__traceback__)) + error(exc))
        exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)
    return "\n\n".join(out)


def _access(record):
    if isinstance(record.args, tuple) and len(record.args) == 5:   # (client, method, path, http version, status)
        a = list(record.args)
        a[2] = path(str(a[2]))
        record.args = tuple(a)
    return True


def _errors(record):
    if record.exc_info and record.exc_info[1] is not None and config.mode() == "production":
        record.exc_text = frames(record.exc_info[1])   # what every formatter prints
        record.exc_info = None
    return True


def install():
    logging.getLogger("uvicorn.access").addFilter(_access)
    logging.getLogger("uvicorn.error").addFilter(_errors)


class NoStore:
    """Every answer of this API may hold patient data, so no browser may keep one: without this header a browser writes
    charts into its cache folder, where they stay after sign-out."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def tagged(message):
            if message["type"] == "http.response.start" and not any(k.lower() == b"cache-control" for k, _ in message["headers"]):
                message["headers"] = [*message["headers"], (b"cache-control", b"private, no-store")]
            await send(message)
        await self.app(scope, receive, tagged if scope["type"] == "http" else send)
