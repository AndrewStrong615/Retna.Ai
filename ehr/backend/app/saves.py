"""A save is carried out once, however often it is sent (migration 055).

On weak wireless a save can arrive while its answer gets lost. The page (web/lib/api.ts) gives each save a number of its own and sends the same
number again when it heard nothing. `begin` writes the number down in the transaction of the save itself: a second request with it waits until the
first is through, does nothing, and gets the first one's answer. A save that was refused or failed leaves no number behind and can be sent again.

`settle` is asked before the page sends something else in place of a save it heard nothing about: it was saved, or it never will be.
"""
import hashlib
import re

import psycopg
from fastapi import HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.routing import APIRoute

HEADER = "x-aetheris-save"
# These saves carry no number (the page has the same list; tests/test_saves.py compares them): answers with one-time codes or keys, and recorded
# conversations, must not be kept a second time; files are too big; and the routes under /imaging/ have transactions of their own.
NO_NUMBER = r"^/(auth|users|ambient|saves|imaging/(instances|storage))/|^/users$|/(instances|report|record-copies)$"
WAIT = "1s"       # for the first request with this number, when it is still at work; the page asks again, a waiting one would only hold a connection
GIVEN_UP = "This was given up before it arrived, so it was not saved. Press again."
ALREADY = "This was saved already. Reload the page to see it."


class Told(Exception):
    """The save with this number was carried out before: this is what the page was told then."""
    def __init__(self, status, answer):
        self.status, self.answer = status, answer


class Route(APIRoute):
    """Every route of the app: keeps the answer of a numbered save, in the save's own transaction (which ends after this handler: scope="function")."""
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def once(request):
            if HEADER in request.headers:
                if not re.fullmatch("[0-9a-f]{32}", request.headers[HEADER]) or re.search(NO_NUMBER, request.url.path):
                    raise HTTPException(400, "this request takes no save number")
                request.state.save_body = await request.body()
            response = await handle(request)
            conn = getattr(request.state, "save_conn", None)
            if conn is not None:
                await run_in_threadpool(conn.execute, "UPDATE saves SET status = %s, answer = %s WHERE number = %s",
                                        (response.status_code, bytes(response.body).decode() if hasattr(response, "body") else None, request.headers[HEADER]))
            return response
        return once


def _take(conn, number, what):
    """Write the number down. False: it was there before (also when that request was still at work a moment ago)."""
    conn.execute("SELECT set_config('lock_timeout', %s, true)", (WAIT,))
    try:
        row = conn.execute("INSERT INTO saves (number, what) VALUES (%s, %s) ON CONFLICT DO NOTHING RETURNING 1", (number, what)).fetchone()
    except psycopg.errors.LockNotAvailable:
        raise HTTPException(503, {"code": "still_saving", "message": "still being saved"}) from None
    conn.execute("SELECT set_config('lock_timeout', '0', true)")
    return row is not None


def begin(conn, request, user):
    """Before anything else of a numbered save (main._conn)."""
    number = request.headers.get(HEADER)
    if number is None:
        return
    what = hashlib.sha256("\n".join((user["role"], request.method, request.url.path, request.url.query, "")).encode() + request.state.save_body).hexdigest()
    if _take(conn, number, what):
        request.state.save_conn = conn
        return
    was = conn.execute("SELECT * FROM saves WHERE number = %s", (number,)).fetchone()
    if was is None:      # under another clinic of the same person
        raise HTTPException(409, {"code": "save_number_reused", "message": "this save number was used for something else"})
    if was["what"] == "":
        raise HTTPException(409, {"code": "save_given_up", "message": GIVEN_UP})
    if was["what"] != what:
        raise HTTPException(409, {"code": "save_number_reused", "message": "this save number was used for something else"})
    if was["answer"] is None:
        raise HTTPException(409, {"code": "already_saved", "message": ALREADY})
    raise Told(was["status"], was["answer"])


def settle(conn, number):
    """Was the save with this number carried out? If not, it never will be, however late it arrives. One that was refused was not (some refusals are stored)."""
    if not re.fullmatch("[0-9a-f]{32}", number):
        raise HTTPException(422, "not a save number")
    if _take(conn, number, ""):
        return {"saved": False}
    return {"saved": conn.execute("SELECT what <> '' AND coalesce(status, 200) < 400 AS yes FROM saves WHERE number = %s", (number,)).fetchone()["yes"]}
