"""Aetheris EHR API, phase 1: auth, patients, encounters, technician/provider findings.

Run: uvicorn app.main:app (see ../README.md). Every route that touches clinical data
uses db.scoped(), so Postgres RLS limits it to the caller's clinic, writes are audited
by triggers, and reads are audited by audit.read().
"""
import datetime as dt
import json
import logging
import pathlib
import time
import traceback
from contextlib import asynccontextmanager, contextmanager
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import BackgroundTasks, Cookie, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg import sql
from psycopg.types.json import Jsonb
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError

import re

from .order_details import order_due
from . import review_protocol, audit, auth, cds, clearinghouse, coding, config, coverage, db, deid, drug_check, erx, glasses as glasses_mod, insured, logsafe, med_list, own_words, paper_words, plan_lines, pressure, problem_list, refraction, said_risks, same_again, saves, scan_orders, scribe, scribe_review, signing, storage, test_results, told as told_mod, told_facts, told_meds, unchanged, urgent, worker, x12
from . import treatments as treatments_mod
from .returns import next_day_return, next_unit, recall_due, return_days, spoken_interval  # noqa: F401   (tests read them here)
from .textcheck import required_text, trim


@asynccontextmanager
async def lifespan(_app):
    bad = config.problems()
    if bad:   # refuse to serve a configuration that would mislead (e.g. mock AI in production)
        raise RuntimeError("configuration refused: " + "; ".join(bad))
    yield


app = FastAPI(title="Aetheris EHR", version="0.2.0", lifespan=lifespan)
app.router.route_class = saves.Route   # a save that is sent twice is carried out once
app.add_middleware(logsafe.NoStore)
logsafe.install()
CLINICAL = ("provider", "technician", "admin")
FRONT = ("frontdesk", "provider", "technician", "admin")   # scheduling, registration, check-in


def _conn(request: Request, user=Depends(auth.current_user)):
    # Commit (or roll back on any error, HTTPException included) BEFORE the response
    # is sent, so a 2xx always means the write and its audit rows are stored.
    # A failed request's transaction is rolled back with its READ rows, although the data was read (and may have
    # gone into the error, or to the AI service): those reads and the failure are written again, in their own
    # transaction (audit.failed).
    tracked = audit.Request(user["sid"], getattr(request.scope.get("route"), "path", ""), request.headers.get(auth.BACKGROUND_HEADER) == "1",
                            request.headers.get(audit.READ_HEADER))
    try:
        with db.scoped(user["clinic"], user["sub"]) as conn:
            audit.track(conn, tracked)
            conn._after = None   # pooled connection: never carry the last request's callback
            try:
                saves.begin(conn, request, user)   # first: a save that was carried out before a chart was joined is not done again on the other one
                join_charts.leads_on(conn, request.path_params.get("patient_id"))   # a chart joined into another one answers with that one
                yield conn
            finally:
                audit.track(conn, None)
    except saves.Told:      # nothing was read or changed now: the first request's rows stand in the access log
        raise
    except Exception as exc:
        audit.failed(user, request, exc, tracked)
        raise
    tracked.committed()
    after = getattr(conn, "_after", None)   # imaging: queued storage deletions, tried once the change is committed
    if after:
        after()


conn_for = Depends(_conn, scope="function")


@app.exception_handler(saves.Told)
def _told(_request, exc):
    return Response(exc.answer, status_code=exc.status, media_type="application/json")


@app.exception_handler(psycopg.errors.CheckViolation)
def _locked(_request, exc):
    """The database's own locks (signed visit, fixed claim codes) answer 409 with their reason, not a 500."""
    return JSONResponse({"detail": str(exc.diag.message_primary or exc)}, status_code=409)


@app.exception_handler(psycopg.DataError)
def _unusable(request, exc):
    """A value PostgreSQL cannot hold (30 February, a number out of range, a NUL character): nothing was saved. The
    database's message quotes the value, so it goes neither into the answer nor into the log.
    Any other data error is a bug of ours and stays a 500."""
    if not logsafe.unusable(exc):
        raise exc
    where = traceback.extract_tb(exc.__traceback__)
    ours = [f"{pathlib.Path(f.filename).name}:{f.lineno}" for f in where if pathlib.Path(f.filename).parent == pathlib.Path(__file__).parent]
    log.warning("value refused by the database: %s %s at %s", type(exc).__name__, getattr(request.scope.get("route"), "path", ""), " < ".join(ours[::-1][:3]))
    return JSONResponse({"detail": "a value in this request cannot be used (an impossible date, a number out of range or an "
                                   "invisible character); nothing was saved"}, status_code=422)


@app.exception_handler(UnicodeEncodeError)
def _no_text(_request, exc):
    """Half a character (a lone surrogate): neither the database nor a password hash can hold it. Any other encoding error is a bug of ours."""
    if not logsafe.unusable(exc):
        raise exc
    return JSONResponse({"detail": "a value in this request holds a character that cannot be used; nothing was saved"}, status_code=422)


@app.exception_handler(RequestValidationError)
def _invalid(request, exc):
    """As FastAPI answers, but on the sign-in routes without what was sent: that is a password or a code."""
    hide = {"input", "ctx"} if request.url.path.startswith("/auth/") else set()
    return JSONResponse({"detail": jsonable_encoder([{k: v for k, v in e.items() if k not in hide} for e in exc.errors()])}, status_code=422)


@app.post("/saves/{number}/settle")
def settle_save(number: str, conn=conn_for):
    return saves.settle(conn, number)


# ---------- auth ----------

class Login(BaseModel):
    email: str
    password: str


class Code(BaseModel):
    code: str = Field(pattern=r"^[0-9]{6}$")   # not \d: it takes the digits of every script


LOCKED = "too many sign-in attempts; try again later"
UNAVAILABLE = auth.UNAVAILABLE
log = auth.log
DB_UNAVAILABLE = auth.DB_UNAVAILABLE      # shared with the per-request session check (auth.current_user)
_db_required = auth.db_required


def _gate(stage, ip, email=None, user=None):
    """Reserve one attempt (migration 010 auth_gate), committed before the password or code is checked. Refused ->
    429 with the same words for every account, existing or not. Database unavailable -> 503: never a sign-in."""
    with _db_required(stage + " gate"), db.connect() as conn:
        g = conn.execute("SELECT * FROM auth_gate(%s, %s, %s, %s, %s)",
                         (stage, email, user and user["user_id"], user and user["clinic_id"], ip)).fetchone()
    if not g["allowed"]:
        log.warning("auth: %s refused, locked, ip=%s user=%s", stage, ip, user and user["user_id"])
        raise HTTPException(429, LOCKED, headers={"Retry-After": str(g["retry_after"])})
    return g["attempt_id"]


def _finish(attempt_id, ok, reason, step):
    """Finish a reserved attempt in its own transaction. If this fails the caller gets 503 (no token), and the attempt
    stays 'pending', which keeps counting as a failure: the outcome is never lost in the attacker's favour."""
    with _db_required(step), db.connect() as conn:
        conn.execute("SELECT auth_finish(%s, %s, %s)", (attempt_id, ok, reason))


@app.post("/auth/login")
def login(body: Login, request: Request):
    ip = auth.client_ip(request)
    with _db_required("password lookup"), db.connect() as conn:
        u = conn.execute("SELECT * FROM auth_lookup(%s)", (body.email,)).fetchone()
    attempt = _gate("password", ip, email=body.email, user=u)
    if not auth.check_password(u and u["password_hash"], body.password):
        _finish(attempt, False, "wrong_password", "password failure record")
        raise HTTPException(401, "wrong email or password")
    if u["disabled"]:   # same answer as a wrong password: a disabled account gets no pending token at all
        _finish(attempt, False, "account_disabled", "password failure record")
        raise HTTPException(401, "wrong email or password")
    _finish(attempt, True, None, "password success record")   # the pending token exists only after this committed
    return {"pending_token": auth.issue(u, "mfa_pending"), "mfa_enrolled": u["mfa_enabled"]}


@app.post("/auth/mfa/enroll")
def mfa_enroll(claims=Depends(auth.pending_user)):
    """First login only: create a TOTP secret. Refused once MFA is on, so a stolen
    password alone can never replace the authenticator."""
    with db.scoped(claims["clinic"], claims["sub"]) as conn:
        u = conn.execute("SELECT email, mfa_enabled, password_hash FROM users WHERE user_id = %s FOR NO KEY UPDATE",
                         (claims["sub"],)).fetchone()
        if not auth.same_password(claims, u):   # reset or changed since the password was typed
            raise HTTPException(401, "invalid or expired token")
        if u["mfa_enabled"]:
            raise HTTPException(409, "MFA already enrolled")
        secret = auth.new_totp_secret()
        conn.execute("UPDATE users SET mfa_secret = %s WHERE user_id = %s", (secret, claims["sub"]))
    return {"secret": secret, "otpauth_uri": auth.totp_uri(secret, u["email"])}


@app.post("/auth/mfa/verify")
def mfa_verify(body: Code, request: Request, response: Response, claims=Depends(auth.pending_user)):
    """The code is checked only after a reserved attempt (5 wrong codes in 5 minutes, then a 15-minute lock, per
    account, whatever pending token is used), and its 30-second step is claimed in the same transaction that
    creates the server-side session (migration 011): a code is accepted once, even by two requests at the same
    instant, and no session exists unless the whole check committed. The refresh token goes into an HttpOnly cookie;
    only its hash is stored."""
    ip = auth.client_ip(request)
    with _db_required("password check"), db.scoped(claims["clinic"], claims["sub"]) as conn:
        u = conn.execute("SELECT password_hash FROM users WHERE user_id = %s", (claims["sub"],)).fetchone()
    if not auth.same_password(claims, u):   # reset since the password was typed: not counted, or it could lock the owner out
        raise HTTPException(401, "invalid or expired token")
    attempt = _gate("totp", ip, user={"user_id": claims["sub"], "clinic_id": claims["clinic"]})
    reason = None
    # One transaction: read the secret, claim the step, switch MFA on, finish the attempt as 'ok'. It commits before
    # the token is issued; if any of it fails, all of it rolls back (the step stays unclaimed, the attempt 'pending').
    with _db_required("code check"), db.scoped(claims["clinic"], claims["sub"]) as conn:
        # locked: a reset of this account waits for the session it must end, or is seen here
        u = conn.execute("SELECT user_id, clinic_id, role, mfa_secret, mfa_enabled, password_hash FROM users "
                         "WHERE user_id = %s FOR NO KEY UPDATE", (claims["sub"],)).fetchone()
        step = auth.totp_step(u and auth.same_password(claims, u) and u["mfa_secret"], body.code)
        if step is None:
            reason = "wrong_code"
        elif not conn.execute("SELECT totp_claim(%s) AS ok", (step,)).fetchone()["ok"]:
            reason = "replay"
        else:
            if not u["mfa_enabled"]:
                conn.execute("UPDATE users SET mfa_enabled = true WHERE user_id = %s", (claims["sub"],))
            raw, s = _open_session(conn, request, ip)
            if s["session_id"] is None:   # disabled since the password step: roll back; the attempt stays a failure
                raise HTTPException(401, "wrong code")
            conn.execute("SELECT auth_finish(%s, true, NULL)", (attempt,))
    if reason:
        _finish(attempt, False, reason, "code failure record")
        if reason == "replay":
            log.warning("auth: replayed TOTP code refused, user=%s ip=%s", claims["sub"], ip)
        raise HTTPException(401, "wrong code")   # same words for a wrong and a reused code
    return _signed_in(request, response, u, raw, s)


def _open_session(conn, request, ip):
    """(refresh token for the cookie, the new session of this transaction's user)."""
    raw, digest = auth.new_refresh_token()
    return raw, conn.execute(
        "SELECT * FROM session_create(%s, make_interval(mins => %s), make_interval(hours => %s), %s, %s)",
        (digest, config.SESSION_IDLE_MINUTES, config.SESSION_ABSOLUTE_HOURS, _device(request), ip)).fetchone()


def _signed_in(request, response, u, raw, s):
    auth.set_refresh_cookie(response, raw, s["absolute_expires_at"], request)   # also drops older refresh cookies
    return {"access_token": auth.issue(u, "access", s["session_id"], s["absolute_expires_at"]), "token_type": "bearer",
            "session_expires_at": s["absolute_expires_at"]}


def _device(request):
    """A short browser description to recognise a session in the list ("Chrome on Windows"), nothing more."""
    ua = request.headers.get("user-agent", "")
    browser = next((b for b in ("Edg", "Firefox", "Chrome", "Safari") if b in ua), "other browser")
    system = next((o for o in ("Windows", "iPad", "iPhone", "Android", "Mac OS", "Linux") if o in ua), "")
    return (browser.replace("Edg", "Edge") + (" on " + system.replace("Mac OS", "macOS") if system else ""))[:120]


@app.post("/auth/refresh", dependencies=[Depends(auth.require_csrf_header)])
def refresh(request: Request, response: Response,
            op: str | None = Header(None, alias="X-Aetheris-Refresh-Op")):
    """Rotate the refresh token: the presented one is marked used and a new one issued, in one transaction that locks
    the token and its session (migration 011 session_refresh). A used token presented again revokes the session.
    The new access token never outlives the session's absolute expiry; refreshing does not count as activity.
    Database unavailable -> 503 and the cookies are left alone (nothing was rotated).

    Migration 013:
    * Recovery: with X-Aetheris-Refresh-Op (the web app's id for this rotation operation, kept until it got a definite
      answer) the new token is derived from the old one and the op id (auth.successor_token). If the server already
      rotated this token in this same operation but the answer never reached the browser, the retry within
      REFRESH_RECOVERY_SECONDS gets that same new token again (nothing rotated twice).
    * Several cookies: each token has its own cookie name (auth.refresh_cookie_name), so a late answer cannot overwrite
      a newer cookie; the request may then carry both. The database uses the live (unused) one and ignores older used
      tokens of the SAME session only when that live token came with them. A used token on its own is still reuse and
      ends the session."""
    jar = auth.refresh_cookies(request)
    if not jar:
        return _ended(request)
    if op is not None and not auth.REFRESH_OP.fullmatch(op):
        raise HTTPException(400, "bad refresh operation id")
    # a proposed successor for every presented token (the database decides which presented token it uses)
    olds = list(jar.values())
    news = [auth.successor_token(v, op) if op else auth.new_refresh_token()[0] for v in olds]
    with _db_required("refresh"), db.connect() as conn:
        # Bounded: a rotation either commits within 5 s or is rolled back (-> 503, nothing rotated). The web app gives
        # each refresh a 10 s answer window inside a 15 s cross-tab lease (lib/tablock.ts).
        conn.execute("SET LOCAL statement_timeout = '5s'")
        r = conn.execute("SELECT * FROM session_refresh(%s, %s, make_interval(secs => %s))",
                         ([auth.token_hash(v) for v in olds], [auth.token_hash(v) for v in news],
                          config.REFRESH_RECOVERY_SECONDS)).fetchone()
    if r["status"] != "ok":
        if r["status"] == "reuse":
            log.warning("auth: reused refresh token; session %s revoked", r["session_id"])
        return _ended(request)
    if r["recovered"]:
        log.info("auth: refresh answer re-delivered after an interrupted rotation; session %s", r["session_id"])
    raw = next(v for v in news if auth.token_hash(v) == bytes(r["new_hash"]))
    auth.set_refresh_cookie(response, raw, r["absolute_expires_at"], request)
    return {"access_token": auth.issue(r, "access", r["session_id"], r["absolute_expires_at"]),
            "token_type": "bearer", "session_expires_at": r["absolute_expires_at"]}


def _ended(request, status=401, detail=auth.SESSION_ENDED, headers=None):
    """An error answer that also deletes every refresh cookie the request carried."""
    out = JSONResponse({"detail": detail}, status_code=status, headers=headers)
    auth.clear_refresh_cookie(out, request)
    return out


@app.post("/auth/logout", dependencies=[Depends(auth.require_csrf_header)])
def logout(request: Request, response: Response):
    """End this session on the server and remove the cookies. Works with the refresh cookie(s), the access token, or
    both (an access token past its 15 minutes still names its session: its signature proves it is ours). Safe to call
    again: an ended or unknown session answers the same. Database unavailable -> 503 (the cookies are still removed)."""
    sid = sub = None
    head = request.headers.get("authorization", "")
    if head.lower().startswith("bearer "):
        try:
            c = auth.decode(head[7:], verify_exp=False)
            if c.get("scope") == "access":
                sid, sub = c.get("sid"), c.get("sub")
        except Exception:   # a bad token simply names no session
            pass
    jar = auth.refresh_cookies(request)
    if not jar and not sid:
        auth.clear_refresh_cookie(response, request)
        return {"signed_out": True}
    try:
        with _db_required("logout"), db.connect() as conn:
            for h in [*(auth.token_hash(v) for v in jar.values()), None]:   # every session these cookies name, and the access token's own:
                conn.execute("SELECT session_logout(%s, %s, %s)", (h, sid, sub))   # another tab may have signed somebody else in since
    except HTTPException as exc:   # 503: say the server could not end it, but still drop the cookies here
        return _ended(request, exc.status_code, exc.detail, exc.headers)
    auth.clear_refresh_cookie(response, request)
    return {"signed_out": True}


@app.post("/auth/logout-all")
def logout_all(request: Request, response: Response, user=Depends(auth.current_user), conn=conn_for):
    """End every session of the signed-in user (all devices), this one included."""
    n = conn.execute("SELECT session_revoke_all() AS n").fetchone()["n"]
    auth.clear_refresh_cookie(response, request)
    return {"revoked": n}


@app.get("/auth/me")
def me(user=Depends(auth.current_user), conn=conn_for):
    """Who the server says is signed in: the session is live and the role is the database's (checked by
    current_user). The web app asks this before it shows any page, rather than trusting the token it holds.
    full_name is shown at the bottom of the sidebar (the user's own name only)."""
    row = conn.execute("SELECT full_name FROM users WHERE user_id = %s", (user["sub"],)).fetchone()
    return {"user_id": user["sub"], "role": user["role"], "session_id": user["sid"], "full_name": row["full_name"] if row else None}


@app.get("/auth/sessions")
def my_sessions(user=Depends(auth.current_user), conn=conn_for):
    """The signed-in user's own open sessions (never anyone else's)."""
    rows = conn.execute("SELECT * FROM session_list()").fetchall()
    return [{**r, "current": str(r["session_id"]) == user["sid"]} for r in rows]


@app.post("/auth/sessions/{session_id}/revoke")
def revoke_session(session_id: UUID, request: Request, response: Response, user=Depends(auth.current_user),
                   conn=conn_for):
    """End one of the user's own sessions. Another user's (or clinic's) session answers 404, like an unknown one."""
    if not conn.execute("SELECT session_revoke(%s) AS ok", (session_id,)).fetchone()["ok"]:
        raise HTTPException(404, "no such session")
    if str(session_id) == user["sid"]:
        auth.clear_refresh_cookie(response, request)
    return {"revoked": str(session_id)}


@app.get("/status")
def status(user=Depends(auth.current_user)):
    """What is real and what is simulated in this deployment; the UI shows it so nothing is mistaken for live."""
    r = coding.resource()
    return {"mode": config.mode(), "problems": config.problems(),
            "scribe": {"provider": scribe.provider(), "model": scribe.label(), "simulated": scribe.simulated(),
                       "prompt_version": scribe.PROMPT_VERSION},
            "clearinghouse": {"name": clearinghouse.name(), "environment": clearinghouse.environment()},
            "erx": {"live": False, "detail": "not configured: prescriptions are printed or called in"},
            "coding": {"version": r["version"], "authoritative": r["authoritative"]},
            "cds_rules": cds.RULES_VERSION, "imaging_storage": storage.describe()}


@app.get("/providers", dependencies=[Depends(auth.require_role(*FRONT))])
def providers(conn=conn_for):
    """Who a technician can queue a visit for (names only, no PHI)."""
    return conn.execute("SELECT user_id, full_name FROM users WHERE role = 'provider' AND disabled_at IS NULL "
                        "ORDER BY full_name").fetchall()


# ---------- patients ----------

Trimmed = Annotated[str, AfterValidator(trim)]


class Demographics(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sex: Literal["M", "F", "U"] | None = None
    phone: str | None = Field(None, max_length=40)
    email: str | None = Field(None, max_length=120)
    address_line: str | None = Field(None, max_length=200)
    city: str | None = Field(None, max_length=80)
    state: str | None = Field(None, max_length=2)
    zip: str | None = Field(None, max_length=10)
    emergency_contact: str | None = Field(None, max_length=200)
    language: required_text(1, 60) | None = None   # preferred language; None = not asked
    needs_interpreter: bool | None = None
    insurance_payer_id: Trimmed | None = None
    insurance_member_id: Trimmed | None = None
    insurance_holder: insured.Holder | None = None              # None: the plan is the patient's own
    second_payer_id: Trimmed | None = Field(None, max_length=80)
    second_member_id: Trimmed | None = Field(None, max_length=80)
    second_holder: insured.Holder | None = None
    primary_care_name: required_text(2, 200) | None = None       # who letters go to (letters.py); contact = a mailing address or fax number
    primary_care_contact: required_text(2, 300) | None = None
    referring_name: required_text(2, 200) | None = None
    referring_contact: required_text(2, 300) | None = None


def _insurance(data: dict, chart: dict, today: dt.date) -> dict:
    """data as it can be stored; 422 if the two plans on the chart would not make sense together."""
    data |= {f"{k}_holder": None for k in ("insurance", "second") if f"{k}_payer_id" in data and not insured.key(data[f"{k}_payer_id"]) and not data.get(f"{k}_holder")}      # who held a plan goes with the plan
    data = {k: Jsonb(v, lambda x: json.dumps(x, ensure_ascii=False)) if k in ("insurance_holder", "second_holder") and v else v for k, v in data.items()}      # as it is, so that what cannot be stored is a 422 (_unusable)
    if data.keys() & set(insured.FIELDS) and (wrong := insured.problem({k: v.obj if isinstance(v := data.get(k, chart.get(k)), Jsonb) else v for k in insured.FIELDS}, today)):
        raise HTTPException(422, wrong)
    return data


class DetailsIn(Demographics):
    insurance_was: dict | None = None      # the insurance (insured.FIELDS) the change was typed over: first and second may have been swapped since


class PatientIn(Demographics):
    first_name: required_text(1, 100)
    last_name: required_text(1, 100)
    dob: dt.date
    seen: list[UUID] | None = Field(None, max_length=50)       # with confirm_new: the charts the front desk was shown and said no to


@app.post("/patients", status_code=201, dependencies=[Depends(auth.require_role(*FRONT))])
def create_patient(body: PatientIn, confirm_new: bool = False, conn=conn_for):
    """Register. Charts that can already be this person (patients.near) -> 409 with them and why, so the front desk uses
    the chart on file, with its allergies, instead of making a second one (confirm_new=true: a different person)."""
    patients_mod.one_at_a_time(conn)
    patients_mod.born(conn, body.dob)
    same = patients_mod.questions(conn, body.model_dump(), confirm_new, body.seen)
    if same:
        raise HTTPException(409, {"possible_duplicates": patients_mod.as_json(same)})
    data = _insurance({**body.model_dump(exclude_none=True, exclude={"seen"}), **body.model_dump(mode="json", exclude_none=True, include={"insurance_holder", "second_holder"})}, {}, db.today(conn))
    cols = [sql.Identifier(k) for k in data]
    return patients_mod.shown(conn.execute(sql.SQL("INSERT INTO patients (clinic_id, {c}) VALUES (current_clinic(), {v}) RETURNING *").format(
        c=sql.SQL(", ").join(cols), v=sql.SQL(", ").join(sql.Placeholder(k) for k in data)), data).fetchone())


@app.patch("/patients/{patient_id}", dependencies=[Depends(auth.require_role(*FRONT))])
def update_patient(patient_id: UUID, body: DetailsIn, conn=conn_for):
    data = body.model_dump(exclude_unset=True, exclude={"insurance_was"})
    if not data:
        raise HTTPException(422, "no fields")
    if data.keys() & {"insurance_payer_id", "second_payer_id"}:      # second.entered() may write claims: those are locked before the patient, as everywhere
        conn.execute("SELECT 1 FROM billing_claims b JOIN encounters e USING (encounter_id, clinic_id) WHERE e.patient_id = %s ORDER BY b.created_at FOR UPDATE OF b", (patient_id,))
    chart = conn.execute("SELECT * FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (patient_id,)).fetchone()
    if not chart:
        raise HTTPException(404, "patient not found")
    same = lambda a, b: (trim(a) if isinstance(a, str) else a or "") == (trim(b) if isinstance(b, str) else b or "")      # noqa: E731   (old charts have spaces at the end of a number)
    if body.insurance_was is not None and any(not same(body.insurance_was.get(k), chart[k]) for k in insured.FIELDS):
        raise HTTPException(409, "somebody has changed this patient's insurance meanwhile: look at what is on file now, then enter your change again")
    data = _insurance({**data, **body.model_dump(mode="json", exclude_unset=True, include={"insurance_holder", "second_holder"})}, chart, db.today(conn))
    p = conn.execute(sql.SQL("UPDATE patients SET {s} WHERE patient_id = %(pid)s RETURNING *").format(
        s=sql.SQL(", ").join(sql.SQL("{} = {}").format(sql.Identifier(k), sql.Placeholder(k)) for k in data)),
        {**data, "pid": patient_id}).fetchone()
    second.entered(conn, patient_id, chart)
    return patients_mod.shown(p)


class Search(BaseModel):
    model_config = ConfigDict(extra="forbid")
    q: str = Field("", max_length=200)


@app.post("/patients/search", dependencies=[Depends(auth.require_role(*FRONT, "biller"))])
def search_patients(body: Search, conn=conn_for):
    """Any part of a name in any order, a birthday (01/22/1960) or a phone number (patients.search). A POST: the name
    travels in the body, because every server on the way writes the address of a request into its log."""
    return audit.read(conn, "patients", patients_mod.search(conn, body.q), "patient_id")


# What each role may see of a chart (minimum necessary). Clinical roles: everything.
CHART_SECTIONS = {
    "frontdesk": {"encounters", "appointments", "eligibility", "prior_auths", "prescriptions", "recalls", "allergies",
                  "medications", "asked", "tasks", "calls"},
    "biller": {"encounters", "eligibility", "prior_auths", "claims", "tasks"},
}


@app.get("/patients/{patient_id}")
def get_patient(patient_id: UUID, user=Depends(auth.require_role(*FRONT, "biller")), conn=conn_for):
    allowed = CHART_SECTIONS.get(user["role"])
    p = conn.execute("SELECT * FROM patients WHERE patient_id = %s", (patient_id,)).fetchone()
    if not p:
        raise HTTPException(404, "patient not found")   # also what another clinic's id gives
    audit.read(conn, "patients", [p], "patient_id")
    patients_mod.shown(p)["corrections"] = patients_mod.corrections(conn, patient_id)
    p |= {"joins": join_charts.joins(conn, patient_id), "said_apart": join_charts.said_apart(conn, patient_id)}
    if user["role"] != "biller":
        p |= {"other_charts": join_charts.others(conn, p, user["role"]), "mixed_up": join_charts.mixed_up(conn, patient_id, user["role"])}
    p["today"] = db.today(conn)   # the clinic's day: what the chart counts "weeks ago" and "overdue" from
    if allowed is not None:   # non-clinical role: only its sections are queried (so only those reads are logged)
        full = _chart(conn, patient_id, user["role"])
        out = {**p, **{k: full[k]() for k in full if k in allowed}, "sections": sorted(allowed)}
        for e in out.get("encounters", []):
            e.pop("chief_complaint", None)   # clinical text; the desk and billing need dates and status only
        return out
    return {**p, **{k: v() for k, v in _chart(conn, patient_id).items()}}


def _prescriptions(conn, rows):
    """Every contact lens prescription, and of the glasses the one per visit that counts (a corrected one replaces the one before), with whether it stands."""
    seen, out, today = set(), [], db.today(conn)
    for r in rows:
        if r["kind"] == "glasses":
            if r["encounter_id"] in seen:
                continue
            seen.add(r["encounter_id"])
            r["standing"] = glasses_mod.standing(conn, r, r, today) if r["signed_at"] else {"state": "unsigned", "on": None, "visit": None}
        out.append({k: v for k, v in r.items() if k not in ("patient_id", "date_of_service", "signed_at")})
    return audit.read(conn, "prescriptions", out, "rx_id")


def _chart(conn, patient_id, queue_role=None):
    """Each chart section as a lazy query, so a role only reads (and audits) what it may see."""
    q = lambda s: conn.execute(s, (patient_id,)).fetchall()
    return {"encounters": lambda: audit.read(conn, "encounters", q(
                "SELECT encounter_id, patient_id, provider_id, date_of_service, status, chief_complaint, created_at, "
                "signed_at FROM encounters WHERE patient_id = %s ORDER BY date_of_service DESC"), "encounter_id"),
            **{n: (lambda n=n: chart_list(conn, patient_id, n)) for n in LISTS},
            "asked": lambda: asked(conn, patient_id),
            "calls": lambda: calls.of_patient(conn, patient_id),   # what the patient said on the phone, and the answers
            "next_time": lambda: next_time.of_patient(conn, patient_id),   # what a physician wants to be told at the next visit
            "pressure": lambda: pressure.goals(conn, patient_id),   # target and highest per eye (glaucoma only)
            "treatments": lambda: treatments_mod.history(conn, patient_id, removed=True),
            "appointments": lambda: audit.read(conn, "appointments", q(
                "SELECT * FROM appointments WHERE patient_id = %s ORDER BY starts_at DESC"), "appointment_id"),
            "eligibility": lambda: audit.read(conn, "eligibility_checks", q(
                "SELECT * FROM eligibility_checks WHERE patient_id = %s ORDER BY checked_at DESC LIMIT 5"), "check_id"),
            "prior_auths": lambda: audit.read(conn, "prior_auths", q(
                "SELECT * FROM prior_auths WHERE patient_id = %s ORDER BY created_at DESC"), "auth_id"),
            "prescriptions": lambda: _prescriptions(conn, q(
                "SELECT r.*, e.patient_id, e.date_of_service, e.signed_at FROM prescriptions r JOIN encounters e USING (encounter_id, clinic_id) "
                "WHERE e.patient_id = %s AND e.status <> 'cancelled' ORDER BY r.created_at DESC, r.rx_id")),   # those are void
            "imaging": lambda: audit.read(conn, "imaging_studies", q(
                "SELECT s.*, coalesce(s.reviewed_at > e.signed_at, false) AS read_after_signing, "
                "(SELECT bool_or(i.status IN ('deleted', 'withdrawn')) AND bool_and(i.status IN ('deleted', 'withdrawn', 'replaced')) "
                "FROM imaging_instances i WHERE i.study_id = s.study_id) IS TRUE AS no_images_left, "
                "EXISTS (SELECT 1 FROM imaging_instances i WHERE i.study_id = s.study_id AND i.status = 'stored') AS has_images FROM imaging_studies s "
                "LEFT JOIN encounters e USING (encounter_id, clinic_id) WHERE s.patient_id = %s "
                "ORDER BY coalesce(s.study_at, s.study_local AT TIME ZONE 'UTC', s.created_at) DESC"), "study_id"),
            "recalls": lambda: audit.read(conn, "recalls", q(
                "SELECT * FROM recalls WHERE patient_id = %s ORDER BY due_on"), "recall_id"),
            "notes": lambda: audit.read(conn, "notes", q(
                "SELECT n.note_id, n.encounter_id, n.version, n.kind, n.content, n.model, n.created_at, n.created_by "
                "FROM notes n JOIN encounters e USING (encounter_id, clinic_id) WHERE e.patient_id = %s "
                "AND n.kind IN ('signed', 'amendment') ORDER BY n.created_at DESC"), "note_id"),
            "tasks": lambda: audit.read(conn, "tasks", conn.execute(   # non-clinical roles: their own queue's tasks only
                "SELECT * FROM tasks WHERE patient_id = %s AND (%s::text IS NULL OR role = %s) "
                "ORDER BY status, due_on NULLS LAST, created_at DESC", (patient_id, queue_role, queue_role)).fetchall(),
                "task_id"),
            "claims": lambda: audit.read(conn, "billing_claims", q(
                "SELECT b.claim_id, b.encounter_id, b.cpt_codes, b.total_charges, b.clearinghouse_status, b.paid_amount, "
                "b.denial_code, b.environment, b.created_at, b.superseded_at, b.closed_at, b.self_pay_amount, b.replaces_claim_id FROM billing_claims b JOIN encounters e "
                "USING (encounter_id, clinic_id) WHERE e.patient_id = %s ORDER BY b.created_at DESC"), "claim_id")}


# ---------- chart lists: allergies, medications, problems ----------

LISTS = {"allergies": ("allergy_id", "ORDER BY recorded_at", None),
         "medications": ("med_id", "ORDER BY status, recorded_at DESC", "status"),
         "problems": ("problem_id", "ORDER BY status, recorded_at DESC", "status")}


def chart_list(conn, patient_id, name, active_only=False):
    key, order, status_col = LISTS[name]
    where = f" AND {status_col} = 'active'" if active_only and status_col else " AND removed_at IS NULL" if name == "allergies" else ""
    rows = conn.execute(f"SELECT * FROM {name} WHERE patient_id = %s{where} {order}", (patient_id,)).fetchall()
    return audit.read(conn, name, rows, key)


def chart_lists(conn, patient_id, active_only=False):
    """`next_time`: the words of the notes for the next visit, which every drug check reads beside the lists (said_risks.not_on_chart).
    `unchecked`: what was said about his medicines at an earlier visit and nobody has checked yet, (day, words): they count in the check of drugs with each other (drug_check.visit)."""
    return {n: chart_list(conn, patient_id, n, active_only) for n in LISTS} | ({"next_time": next_time.spoken(conn, patient_id), "unchecked": told_meds_routes.unchecked(conn, patient_id)} if active_only else {})


def asked(conn, patient_id) -> dict:
    """Per list, the last time someone went through it with the patient: {"allergies": {none, holds, known_none, asked_on, today, by}}.
    holds: nothing was added or stopped since. mentioned: a note written since speaks of an allergy to something (a physician
    can dictate one that nobody put on the list). An empty list means "none" only if known_none: the patient said so and neither happened."""
    rows = conn.execute(
        "SELECT DISTINCT ON (r.list) r.review_id, r.list, r.none, u.full_name AS by, r.reviewed_at::date AS asked_on, "
        "r.reviewed_at::date = current_date AS today, NOT CASE r.list "
        "WHEN 'allergies' THEN EXISTS (SELECT 1 FROM allergies a WHERE a.patient_id = r.patient_id AND greatest(a.recorded_at, a.removed_at) > r.reviewed_at) "
        "ELSE EXISTS (SELECT 1 FROM medications m WHERE m.patient_id = r.patient_id "
        "AND greatest(m.recorded_at, m.stopped_at) > r.reviewed_at) END "
        # a list that changed because two charts were joined was not the one gone through; nor was any before they were separated again: of whom was it asked?
        "AND NOT EXISTS (SELECT 1 FROM chart_joins j WHERE r.patient_id IN (j.kept, j.other) AND (r.reviewed_at < j.undone_at "
        "OR r.reviewed_at < j.joined_at AND (j.moved ? r.list OR j.moved -> 'chart_reviews' ? r.review_id::text))) AS holds, r.list = 'allergies' AND EXISTS (SELECT 1 FROM notes n JOIN encounters e USING (encounter_id, clinic_id) "
        "WHERE e.patient_id = r.patient_id AND n.kind <> 'moved' AND n.created_at > r.reviewed_at AND "   # any allergy word but a plain "no known allergies." (nothing after it: "... except sulfa") or a JSON key; one too many only means asking again
        "(regexp_replace(concat_ws(' ', n.transcript, n.content), '\"[a-z_]*allerg[a-z_]*\":|\\m(no|not|denies|without)( any| known| current| drug| food| medication| history of)* allerg\\w*( to (any )?(drugs?|medications?|meds|foods?|anything))?(?=[.;\"\\\\]|\\s*$)', '', 'gi') ~* 'allerg' OR concat_ws(' ', n.transcript, n.content) ~* 'allerg[^.;]*[.;]\\s*(except|but|other than|apart from|besides|only|just)\\M|\\m(hives|rash|anaphyla\\w*|reacts? to|reactions? to)\\M')) AS mentioned, "
        "r.none AND NOT CASE r.list "
        "WHEN 'allergies' THEN EXISTS (SELECT 1 FROM allergies a WHERE a.patient_id = r.patient_id AND a.removed_at IS NULL) "
        "ELSE EXISTS (SELECT 1 FROM medications m WHERE m.patient_id = r.patient_id AND m.status = 'active') END AS known_none "
        "FROM chart_reviews r JOIN users u ON u.user_id = r.reviewed_by WHERE r.patient_id = %s "
        "ORDER BY r.list, r.reviewed_at DESC", (patient_id,)).fetchall()
    return {r["list"]: {**r, "known_none": r["known_none"] and r["holds"] and not r["mentioned"]}
            for r in audit.read(conn, "chart_reviews", rows, "review_id")}


NONE = {"no", "none", "nil", "na", "nka", "nkda", "nkfa", "nkma", "denies"}
NONE_OF = {"any", "known", "current", "currently", "reported", "food", "drug", "drugs", "environmental", "other", "and", "or", "to", "med", "meds",
           "medication", "medications", "medicine", "medicines", "allergy", "allergies", "patient", "pt", "patient's"}


def _a_real_entry(v: str) -> str:
    """"NKDA" typed as a substance would stand in red as an allergy to NKDA."""
    words = set(re.sub(r"[,;:]", " ", re.sub(r"[./]", "", v.lower())).split())
    if words <= NONE | NONE_OF and (not words or words & NONE):
        raise ValueError("if the patient has none, use the button that says so")
    return v


Entry = Annotated[str, Field(min_length=1, max_length=120), AfterValidator(_a_real_entry)]


class AllergyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    substance: Entry
    reaction: str | None = Field(None, max_length=200)
    severity: Literal["mild", "moderate", "severe"] | None = None


class MedIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    unless_listed: bool = False      # pressed beside the dictation (told_meds.py), where a second window may have done it already
    name: Entry
    eye: Literal["OD", "OS", "OU", "NA"] = "NA"
    sig: str | None = Field(None, max_length=200)


class AskedIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    list: Literal["allergies", "medications"]
    shown: set[UUID]   # the entries on the screen that was read to the patient; empty = the patient says none


class ProblemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: str = Field(min_length=1, max_length=200)
    code: str | None = Field(None, pattern=r"^[A-Z]\d{2}(\.\w{1,4})?$")
    eye: Literal["OD", "OS", "OU", "NA"] = "NA"


def _patient_exists(conn, patient_id):
    join_charts.leads_on(conn, patient_id)      # a number in the body, from a page that was open while the chart was joined
    if not conn.execute("SELECT 1 FROM patients WHERE patient_id = %s", (patient_id,)).fetchone():
        raise HTTPException(404, "patient not found")


@app.post("/patients/{patient_id}/allergies", status_code=201, dependencies=[Depends(auth.require_role(*FRONT))])
def add_allergy(patient_id: UUID, body: AllergyIn, user=Depends(auth.current_user), conn=conn_for):
    _patient_exists(conn, patient_id)
    a = conn.execute("INSERT INTO allergies (clinic_id, patient_id, substance, reaction, severity, source) "
                     "VALUES (current_clinic(), %s, %s, %s, %s, %s) RETURNING *",
                     (patient_id, body.substance, body.reaction, body.severity, user["role"])).fetchone()
    _reminders_met(conn, user, patient_id)
    return a


def _reminders_met(conn, user, pid):
    """An allergy or asthma said at a visit is on the chart now: the reminder to record it (said_risks) is done."""
    # read for the comparison only, shown to nobody: no READ rows in the name of whoever typed the entry
    lists = {"allergies": conn.execute("SELECT substance FROM allergies WHERE patient_id = %s AND removed_at IS NULL", (pid,)).fetchall(),
             "problems": conn.execute("SELECT code, description, status FROM problems WHERE patient_id = %s AND status = 'active'", (pid,)).fetchall()}
    met = [t["task_id"] for t in conn.execute("SELECT task_id, title FROM tasks WHERE patient_id = %s AND status = 'open' AND role = 'technician' AND kind = 'clinical'", (pid,)).fetchall()
           if said_risks.recorded(t["title"], lists)]
    conn.execute("UPDATE tasks SET status = 'done', done_at = now(), done_by = %s, resolution = 'recorded on the chart' WHERE task_id = ANY(%s) AND status = 'open'", (user["sub"], met))


class RemoveAllergy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: required_text(3, 300)


@app.post("/allergies/{allergy_id}/remove")
def remove_allergy(allergy_id: UUID, body: RemoveAllergy, user=Depends(auth.require_role("provider", "technician", "admin")), conn=conn_for):
    """Entered by mistake: off the list and out of the prescription checks, for good; row, person and reason stay on file.
    Taken off by a technician, the physicians are told."""
    a = conn.execute("UPDATE allergies SET removed_at = now(), removed_by = %s, removed_reason = %s WHERE allergy_id = %s AND removed_at IS NULL "
                     "RETURNING *", (user["sub"], body.reason, allergy_id)).fetchone()
    if not a:
        raise HTTPException(409, "allergy not found or already taken off the list")
    if user["role"] != "provider":
        _task(conn, a["patient_id"], None, "clinical", f"Allergy taken off the list: {a['substance']}", None, "provider",
              detail=f"Reason: {body.reason}. If that is wrong, record the allergy again.")
    return a


@app.post("/patients/{patient_id}/medications", status_code=201, dependencies=[Depends(auth.require_role(*FRONT))])
def add_medication(patient_id: UUID, body: MedIn, background: BackgroundTasks, user=Depends(auth.current_user), conn=conn_for):
    """A medication the patient already takes (reconciliation); new prescriptions come from a signed visit."""
    _patient_exists(conn, patient_id)
    if body.unless_listed:
        conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (patient_id,))
        same = told_meds.one_name(body.name) or None
        if any(r["name"].strip().lower() == body.name.lower() or told_meds.one_name(r["name"]) == same for r in conn.execute("SELECT name FROM medications WHERE patient_id = %s AND status = 'active' AND eye = %s", (patient_id, body.eye)).fetchall()):
            raise HTTPException(409, "it is on the list already: somebody has put it there meanwhile")
    m = conn.execute("INSERT INTO medications (clinic_id, patient_id, name, eye, sig, erx_status, source) "
                     "VALUES (current_clinic(), %s, %s, %s, %s, 'n/a', %s) RETURNING *",
                     (patient_id, body.name, body.eye, body.sig, user["role"])).fetchone()
    told_meds_routes.checked(conn, user, patient_id)
    background.add_task(summary.look, user["clinic"], user["sub"], patient_id)
    return m


@app.post("/patients/{patient_id}/asked", status_code=201, dependencies=[Depends(auth.require_role(*FRONT))])
def ask(patient_id: UUID, body: AskedIn, user=Depends(auth.current_user), conn=conn_for):
    """The patient went through this list with us and it is right as shown (empty: "no known allergies")."""
    _patient_exists(conn, patient_id)
    key = LISTS[body.list][0]
    if body.shown != {r[key] for r in chart_list(conn, patient_id, body.list, active_only=True)}:
        raise HTTPException(409, "This list has changed since it was opened. Reload it and ask again.")
    conn.execute("INSERT INTO chart_reviews (clinic_id, patient_id, list, none, reviewed_by) "
                 "VALUES (current_clinic(), %s, %s, %s, %s)", (patient_id, body.list, not body.shown, user["sub"]))
    return asked(conn, patient_id)


class StopMedication(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: required_text(3, 300)
    mistake: bool = False      # typed into the wrong chart, never this patient's: a copy of the record leaves it out


@app.post("/medications/{med_id}/stop", dependencies=[Depends(auth.require_role("provider", "technician", "admin"))])
def stop_medication(med_id: UUID, background: BackgroundTasks, body: StopMedication | None = None, user=Depends(auth.current_user), conn=conn_for):
    """Off the list, with who, when and why. The physician sees it at the next visit (context "stopped_medications")."""
    conn.execute("SELECT 1 FROM patients WHERE patient_id = (SELECT patient_id FROM medications WHERE med_id = %s) FOR NO KEY UPDATE", (med_id,))   # not while a visit is being signed (/sign)
    if body and body.mistake and conn.execute("SELECT 1 FROM medications m WHERE med_id = %s AND (encounter_id IS NOT NULL OR EXISTS (SELECT 1 FROM tasks t WHERE t.refill_of = m.med_id) OR EXISTS (SELECT 1 FROM notes n JOIN encounters v USING "
                                              "(encounter_id, clinic_id), jsonb_path_query(n.content, '$.medications[*].name') x WHERE v.patient_id = m.patient_id AND n.kind = 'signed' AND lower(x #>> '{}') = lower(m.name)))", (med_id,)).fetchone():      # also a typed line that was prescribed again word for word
        raise HTTPException(409, "This medicine was prescribed or refilled here, so it was this patient's: press Stop instead.")
    m = med_list.stop(conn, user, med_id, body.reason if body else None, mistake=bool(body and body.mistake))
    if not m:
        raise HTTPException(409, "medication not found or already stopped")
    med_list.tell_pharmacy(m, lambda kind, title, eye, role, detail: _task(conn, m["patient_id"], m["encounter_id"], kind, title, eye, role, detail=detail))
    told_meds_routes.checked(conn, user, m["patient_id"])
    background.add_task(summary.look, user["clinic"], user["sub"], m["patient_id"])
    return m


@app.post("/patients/{patient_id}/problems", status_code=201, dependencies=[Depends(auth.require_role(*CLINICAL))])
def add_problem(patient_id: UUID, body: ProblemIn, user=Depends(auth.current_user), conn=conn_for):
    _patient_exists(conn, patient_id)
    p = conn.execute("INSERT INTO problems (clinic_id, patient_id, code, description, eye, source) "
                     "VALUES (current_clinic(), %s, %s, %s, %s, %s) RETURNING *",
                     (patient_id, body.code, body.description, body.eye, user["role"])).fetchone()
    _reminders_met(conn, user, patient_id)
    return p


class EndProblem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: Literal["resolved", "mistake"]
    reason: required_text(3, 300)


@app.post("/problems/{problem_id}/end")
def end_problem(problem_id: UUID, body: EndProblem, background: BackgroundTasks, user=Depends(auth.require_role("provider", "technician", "admin")), conn=conn_for):
    """Off the active list and out of the prescription checks, for good; row, person and reason stay on file. A physician's own diagnosis (signed
    visit) is ended by a physician only; when someone else ends another entry, the physicians are told."""
    conn.execute("SELECT 1 FROM patients WHERE patient_id = (SELECT patient_id FROM problems WHERE problem_id = %s) FOR NO KEY UPDATE", (problem_id,))   # not while a visit is being signed (/sign)
    p = conn.execute("UPDATE problems SET status = %s, ended_at = now(), ended_by = %s, ended_reason = %s WHERE problem_id = %s AND status = 'active' RETURNING *",
                     (body.outcome, user["sub"], body.reason, problem_id)).fetchone()
    if not p:
        raise HTTPException(409, "problem not found or already ended")
    if user["role"] != "provider":
        if p["encounter_id"]:   # signed at a visit, whoever typed it first
            raise HTTPException(403, "this diagnosis was signed by a physician: only a physician can end it")
        _task(conn, p["patient_id"], None, "clinical", f"Problem taken off the list: {p['description']}", p["eye"], "provider",
              detail=f"{'Resolved' if body.outcome == 'resolved' else 'Entered by mistake'}: {body.reason}. If that is wrong, record the problem again.")
    back = conn.execute("UPDATE problems SET status = 'active', ended_at = NULL, ended_by = NULL, ended_reason = NULL, replaced_by = NULL WHERE replaced_by = %s "
                        "AND status = 'replaced' AND patient_id = %s RETURNING *", (problem_id, p["patient_id"])).fetchall() if body.outcome == "mistake" else []   # the disease does not go with the wrong stage
    if body.outcome == "mistake" and p["code"]:      # every visit that signed it
        background.add_task(summary.look, user["clinic"], user["sub"], p["patient_id"], [r["encounter_id"] for r in conn.execute(
            "SELECT encounter_id FROM notes JOIN encounters e USING (encounter_id, clinic_id) WHERE e.patient_id = %s AND kind = 'signed' AND content->'billing'->'icd10_codes' @> %s",
            (p["patient_id"], Jsonb([{"code": p["code"]}]))).fetchall()])
    return {**p, "back_on_list": back}


# ---------- encounters + findings ----------

class EncounterIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patient_id: UUID
    provider_id: UUID | None = None   # defaults to the caller if they are a provider
    date_of_service: dt.date | None = None
    chief_complaint: str | None = None


def _va(v: str) -> str:
    """Vision as a technician writes it, in one form: "20/25-2" -> "20/25 -2" (letters missed or read beyond the line; the
    line stays its own word, which is what the review compares with the dictation), "cf @ 3 ft" -> "CF 3 FT"."""
    m = re.fullmatch(r"(20/[1-9]\d{1,2})\s*([+-]\s*\d)?|(CF|HM)(?:\s*(?:@|AT)?\s*(\d{1,2})\s*('|FT|FEET|IN|CM|M))?|(LP|NLP)",
                     v.strip().upper().translate({0x2212: "-", 0x2013: "-", 0x2019: "'"}), re.ASCII)   # an iPad's minus and quote
    if not m:
        raise ValueError("write it like 20/25, 20/25-2, CF, CF 3 ft, HM, LP or NLP")
    line, letters, low, dist, unit, light = m.groups()
    return light or " ".join([line or low] + ([letters.replace(" ", "")] if letters else [])
                             + ([dist, "FT" if unit in ("'", "FEET") else unit] if dist else []))


VA = Annotated[str, AfterValidator(_va)]
GLASSES = Annotated[str, AfterValidator(refraction.tidy)]
VITALS = {"va_sc_od", "va_sc_os", "va_cc_od", "va_cc_os", "iop_od", "iop_os", "dilation_time",
          "pupils_od", "pupils_os", "eom", "visual_fields_od", "visual_fields_os", "refraction_od", "refraction_os"}


class FindingsIn(BaseModel):
    """Partial update: only the fields sent are written. null clears a field."""
    model_config = ConfigDict(extra="forbid")
    va_sc_od: VA | None = None
    va_sc_os: VA | None = None
    va_cc_od: VA | None = None
    va_cc_os: VA | None = None
    pupils_od: str | None = None
    pupils_os: str | None = None
    eom: str | None = None
    visual_fields_od: str | None = None
    visual_fields_os: str | None = None
    refraction_od: GLASSES | None = None
    refraction_os: GLASSES | None = None
    iris_od: str | None = None
    iris_os: str | None = None
    vitreous_od: str | None = None
    vitreous_os: str | None = None
    vessels_od: str | None = None
    vessels_os: str | None = None
    iop_od: int | None = Field(None, ge=0, le=99)
    iop_os: int | None = Field(None, ge=0, le=99)
    dilation_time: dt.datetime | None = None
    lids_od: str | None = None
    lids_os: str | None = None
    conjunctiva_od: str | None = None
    conjunctiva_os: str | None = None
    cornea_od: str | None = None
    cornea_os: str | None = None
    anterior_chamber_od: str | None = None
    anterior_chamber_os: str | None = None
    lens_od: str | None = None
    lens_os: str | None = None
    macula_od: str | None = None
    macula_os: str | None = None
    optic_nerve_od: str | None = None
    optic_nerve_os: str | None = None
    periphery_od: str | None = None
    periphery_os: str | None = None
    test_results: str | None = Field(None, max_length=test_results.MOST)
    assessment_text: str | None = None
    plan_text: str | None = None


class FindingsPut(FindingsIn):
    chief_complaint: required_text(1, 1000) | None = None   # the visit's reason: kept on the encounter, saved from the same page; two of them after check_in() joined a booking
    replaces: dict[str, str] = {}   # field -> the value on file the person saw and chose to replace


@app.post("/encounters", status_code=201)
def create_encounter(body: EncounterIn, user=Depends(auth.require_role(*CLINICAL)),
                     conn=conn_for):
    provider = body.provider_id or (user["sub"] if user["role"] == "provider" else None)
    ok = provider and conn.execute("SELECT 1 FROM users WHERE user_id = %s AND role = 'provider' "
                                   "AND disabled_at IS NULL", (provider,)).fetchone()
    if not ok:
        raise HTTPException(422, "provider_id must be a provider of this clinic")
    _patient_exists(conn, body.patient_id)
    return conn.execute(
        "INSERT INTO encounters (clinic_id, patient_id, provider_id, date_of_service, chief_complaint) "
        "VALUES (current_clinic(), %s, %s, coalesce(%s, current_date), %s) RETURNING *",
        (body.patient_id, provider, body.date_of_service, body.chief_complaint)).fetchone()


@app.post("/encounters/{encounter_id}/intake-done", dependencies=[Depends(auth.require_role("technician", "provider"))])
def intake_done(encounter_id: UUID, conn=conn_for):
    """Technician hands the visit to the physician (the worklist shows it as ready)."""
    _open_encounter(conn, encounter_id)
    f = conn.execute("SELECT va_sc_od, va_sc_os, va_cc_od, va_cc_os, iop_od, iop_os FROM clinical_findings "
                     "WHERE encounter_id = %s", (encounter_id,)).fetchone()
    if not f or all(v is None for v in f.values()):
        raise HTTPException(422, "enter at least vision or pressure before marking intake complete")
    e = conn.execute("UPDATE encounters SET intake_done_at = now() WHERE encounter_id = %s "
                     "AND status IN ('queued', 'in-progress') RETURNING *", (encounter_id,)).fetchone()
    if not e:
        raise HTTPException(409, "encounter not found, already signed or cancelled")
    return e


# The front desk marked the patient as having left, and the doctor has started no note since: nobody waits for them.
LEFT_UNSEEN = ("(EXISTS (SELECT 1 FROM appointments a WHERE a.encounter_id = e.encounter_id AND a.status = 'left') "
               "AND NOT EXISTS (SELECT 1 FROM notes n WHERE n.encounter_id = e.encounter_id AND n.kind <> 'moved')) ")
# Off the lists only if the visit is also empty: measured or photographed, a physician still has to look (and finish or cancel it).
PATIENT_LEFT = (f"({LEFT_UNSEEN} AND e.intake_done_at IS NULL AND NOT EXISTS (SELECT 1 FROM clinical_findings f WHERE f.encounter_id = e.encounter_id) "
        "AND NOT EXISTS (SELECT 1 FROM imaging_studies s WHERE s.encounter_id = e.encounter_id) "
        "AND NOT EXISTS (SELECT 1 FROM prescriptions r WHERE r.encounter_id = e.encounter_id) "
        "AND NOT EXISTS (SELECT 1 FROM ambient_sessions m WHERE m.encounter_id = e.encounter_id) "
        "AND NOT EXISTS (SELECT 1 FROM spoken_words w WHERE w.encounter_id = e.encounter_id AND w.words IS NOT NULL) "   # dictated already: the physician still needs it
        "AND NOT EXISTS (SELECT 1 FROM assistant_kept k WHERE k.encounter_id = e.encounter_id AND k.words IS NOT NULL AND k.saved_at > clock_timestamp() - interval '24 hours')) ")   # they asked to be reminded of something

# %s = the reader: what the doctor asked the assistant to remind them of, on their own visits
REMINDERS = "(SELECT count(*) FROM assistant_kept k WHERE k.encounter_id = e.encounter_id AND e.provider_id = %s AND k.words IS NOT NULL AND k.saved_at > clock_timestamp() - interval '24 hours')::int AS reminders"


@app.get("/encounters", dependencies=[Depends(auth.require_role(*CLINICAL))])
def list_encounters(day: dt.date | None = None, user=Depends(auth.current_user), conn=conn_for):
    """Worklist: one day's encounters (default today) with patient names. Cancelled ones, and empty ones of
    patients who left unseen, are in the chart only. `reminders`: how many the reader's own visits still hold (assistant_kept.py); of others' visits always 0."""
    rows = conn.execute(f"SELECT e.*, p.first_name, p.last_name, p.dob, p.language, p.needs_interpreter, u.full_name AS provider, {LEFT_UNSEEN} AS left_unseen, {REMINDERS}, "
                        "(SELECT f.dilation_time FROM clinical_findings f WHERE f.encounter_id = e.encounter_id) AS dilation_time, "
                        "EXISTS (SELECT 1 FROM notes n WHERE n.encounter_id = e.encounter_id AND n.kind <> 'moved') AS note_started FROM encounters e "
                        "JOIN patients p USING (patient_id, clinic_id) JOIN users u ON u.user_id = e.provider_id "
                        "WHERE e.date_of_service = coalesce(%s, current_date) AND e.status <> 'cancelled' "
                        f"AND NOT {PATIENT_LEFT} ORDER BY e.created_at",
                        (user["sub"], day)).fetchall()
    rows = urgent.mark(conn, rows)
    audit.read(conn, "patients", rows, "patient_id")
    return audit.read(conn, "encounters", rows, "encounter_id")


GONE = "(u.disabled_at IS NOT NULL OR u.role <> 'provider')"   # u = the visit's physician, who cannot sign it any more


@app.get("/encounters/unsigned")
def unsigned_encounters(user=Depends(auth.require_role("provider")), conn=conn_for):
    """The physician's own visits from earlier days that were never signed, oldest first. The worklist above is one day
    only, so without this a visit left open overnight is on nobody's screen. Visits of a physician who can no longer sign
    (account closed, or another role now) are shown to every physician, with that name (`physician_gone`)."""
    rows = conn.execute(f"SELECT e.*, p.first_name, p.last_name, p.dob, p.language, p.needs_interpreter, {LEFT_UNSEEN} AS left_unseen, "
                        "EXISTS (SELECT 1 FROM notes n WHERE n.encounter_id = e.encounter_id AND n.kind <> 'moved') AS note_started, "
                        f"CASE WHEN {GONE} THEN u.full_name END AS physician_gone, {REMINDERS} "
                        "FROM encounters e JOIN patients p USING (patient_id, clinic_id) JOIN users u ON u.user_id = e.provider_id "
                        f"WHERE (e.provider_id = %s OR {GONE}) AND e.status IN ('queued', 'in-progress') AND e.date_of_service < current_date "
                        f"AND NOT {PATIENT_LEFT}"
                        "ORDER BY e.date_of_service, e.created_at", (user["sub"], user["sub"])).fetchall()
    rows = urgent.mark(conn, rows)
    audit.read(conn, "patients", rows, "patient_id")
    return audit.read(conn, "encounters", rows, "encounter_id")


@app.get("/encounters/{encounter_id}", dependencies=[Depends(auth.require_role(*CLINICAL))])
def get_encounter(encounter_id: UUID, user=Depends(auth.current_user), conn=conn_for):
    e = conn.execute("SELECT e.*, p.first_name, p.last_name, p.dob, p.language, p.needs_interpreter, u.full_name AS cancelled_by_name, "
                     "coalesce((SELECT w.revision FROM spoken_words w WHERE w.encounter_id = e.encounter_id), 0) AS words_revision FROM encounters e "      # how old the text on this screen is (wrong_chart.py)
                     "JOIN patients p USING (patient_id, clinic_id) LEFT JOIN users u ON u.user_id = e.cancelled_by "
                     "WHERE encounter_id = %s",
                     (encounter_id,)).fetchone()
    if not e:
        raise HTTPException(404, "encounter not found")
    e = urgent.mark(conn, [e], own=False)[0]
    if e["urgent"]:
        e["urgent"]["for"] = _their_patient(conn, encounter_id, user)   # another physician's patient: only they can note it
    audit.read(conn, "patients", [e], "patient_id")
    f = conn.execute("SELECT * FROM clinical_findings WHERE encounter_id = %s",
                     (encounter_id,)).fetchone()
    audit.read(conn, "encounters", [e], "encounter_id")
    audit.read(conn, "clinical_findings", [f] if f else [], "encounter_id")
    rx = conn.execute("SELECT * FROM prescriptions WHERE encounter_id = %s ORDER BY created_at", (encounter_id,)).fetchall()
    im = conn.execute("SELECT * FROM imaging_studies WHERE encounter_id = %s ORDER BY created_at", (encounter_id,)).fetchall()
    notes = conn.execute("SELECT * FROM notes WHERE encounter_id = %s AND kind <> 'moved' ORDER BY version", (encounter_id,)).fetchall()
    return {**e, "findings": f, "prescriptions": audit.read(conn, "prescriptions", rx, "rx_id"),
            "imaging": audit.read(conn, "imaging_studies", im, "study_id"),
            "notes": audit.read(conn, "notes", notes, "note_id"), "letters": letters.of_visit(conn, encounter_id), "papers": papers.of_visit(conn, encounter_id),
            "glasses": e["signed_at"] and {**(glasses_mod.standing(conn, e, rx_now, db.today(conn)) if (rx_now := glasses_mod.of_visit(conn, encounter_id)) else {"state": "none", "on": None, "visit": None}),
                                           "mine": str(e["provider_id"]) == user["sub"]}, "context": context(conn, e)}


MEASURED = ("iop_od", "iop_os", "va_sc_od", "va_sc_os", "va_cc_od", "va_cc_os")


def context(conn, e) -> dict:
    """The prepared encounter: what the physician needs, assembled from the chart with source and date.
    Deterministic (no AI), so it cannot invent anything; the original records stay as they are."""
    pid = e["patient_id"]
    lists = chart_lists(conn, pid, active_only=True)
    prev = conn.execute(
        "SELECT e.encounter_id, e.date_of_service, u.full_name AS provider, f.assessment_text, f.plan_text, "
        "f.iop_od, f.iop_os, f.va_sc_od, f.va_sc_os, f.va_cc_od, f.va_cc_os FROM encounters e JOIN users u ON u.user_id = e.provider_id "
        "LEFT JOIN clinical_findings f ON f.encounter_id = e.encounter_id WHERE e.patient_id = %s "
        "AND e.encounter_id <> %s AND e.status IN ('signed', 'billed') "
        # only visits BEFORE this one: a visit left unsigned for days, or opened again later, is never compared with a newer one
        "AND (e.date_of_service < %s OR (e.date_of_service = %s AND e.signed_at < coalesce(%s, now()))) ORDER BY e.date_of_service DESC, "
        "e.signed_at DESC NULLS LAST LIMIT 8", (pid, e["encounter_id"], e["date_of_service"], e["date_of_service"], e["signed_at"])).fetchall()
    # ... but the physician must know that a newer one exists (its date only; the chart lists above are today's)
    newer = audit.read(conn, "encounters", conn.execute("SELECT encounter_id, date_of_service FROM encounters WHERE patient_id = %s AND status IN ('signed', 'billed') "
                                                        "AND date_of_service > %s ORDER BY date_of_service DESC LIMIT 1", (pid, e["date_of_service"])).fetchall(), "encounter_id")
    # what a physician corrected after signing belongs to that visit's note: without it the next visit repeats the error
    amended = audit.read(conn, "notes", conn.execute("SELECT note_id, encounter_id, content, created_at FROM notes WHERE kind = 'amendment' AND encounter_id = ANY(%s) ORDER BY version",
                                                     ([p["encounter_id"] for p in prev],)).fetchall(), "note_id")
    prev = [{**p, "amendments": [{"text": n["content"].get("text"), "at": n["created_at"], "glasses": "glasses" in n["content"], "billing": "billing_codes" in n["content"]} for n in amended if n["encounter_id"] == p["encounter_id"]]} for p in prev]
    # the numbers alone of all these visits, for the small lines in the eye cards (web/lib/encounter/trend.ts); the notes of the last three
    trend = [{k: p[k] for k in ("encounter_id", "date_of_service", *MEASURED)} | {"amended": any(not a["glasses"] for a in p["amendments"])} for p in prev]
    audit.read(conn, "encounters", prev, "encounter_id")
    goals = pressure.goals(conn, pid, e, shown={p["encounter_id"] for p in prev})
    exam = unchanged.last_exam(conn, prev)
    prev = prev[:3]
    # Open follow-ups (due, or booked). The one this visit was booked from is marked, so the screen can suggest it (also when
    # the doctor started before the front desk checked the booking in: check_in joins the two; with two bookings today, neither);
    # only the physician's choice at /sign closes any of them.
    # taken off since the last signed visit by someone else than a signed note, or at that visit: a patient who quit the drops is news
    stopped = conn.execute("SELECT m.*, u.full_name AS stopped_by_name FROM medications m LEFT JOIN users u ON u.user_id = m.stopped_by "
                           "WHERE m.patient_id = %s AND m.status = 'stopped' AND m.replaced_by IS NULL AND m.stopped_at::date >= coalesce(%s, '-infinity'::date) ORDER BY m.stopped_at DESC",
                           (pid, prev[0]["date_of_service"] if prev else None)).fetchall()
    audit.read(conn, "medications", stopped, "med_id")
    recalls = conn.execute("WITH b AS (SELECT recall_id, encounter_id FROM appointments WHERE patient_id = %(p)s AND (encounter_id = %(e)s "
                           "  OR (status = 'scheduled' AND provider_id = %(doc)s AND starts_at::date = %(day)s))) "
                           "SELECT r.*, EXISTS (SELECT 1 FROM b WHERE b.recall_id = r.recall_id AND (b.encounter_id = %(e)s "
                           "  OR (SELECT count(*) FROM b) = 1)) AS booked_for_this_visit FROM recalls r WHERE r.patient_id = %(p)s AND r.status IN ('due', 'scheduled') ORDER BY r.due_on",
                           {"e": e["encounter_id"], "p": pid, "doc": e["provider_id"], "day": e["date_of_service"]}).fetchall()
    tasks = conn.execute("SELECT * FROM tasks WHERE patient_id = %s AND status = 'open' ORDER BY created_at",
                         (pid,)).fetchall()
    elig = conn.execute("SELECT * FROM eligibility_checks WHERE patient_id = %s ORDER BY checked_at DESC LIMIT 1",
                        (pid,)).fetchone()
    audit.read(conn, "recalls", recalls, "recall_id")
    audit.read(conn, "tasks", tasks, "task_id")
    alerts = cds.alerts(lists["allergies"], lists["problems"], [], recalls, today=db.today(conn))
    alerts += drug_check.on_the_list(lists, e["dob"], e["date_of_service"])
    if elig and not elig["active"]:
        alerts.append({"id": "elig", "severity": "warn", "message": "insurance not active at last check",
                       "source": f"eligibility {str(elig['checked_at'])[:10]}"})
    return {**lists, "other_charts": join_charts.others(conn, {**e, "patient_id": pid}, "provider"), "mixed_up": join_charts.mixed_up(conn, pid, "provider"), "asked": asked(conn, pid), "treatments": treatments_mod.history(conn, pid), "previous": prev, "last_exam": exam, "trend": trend, "last_refraction": glasses_mod.last(conn, e), "newer_visit": newer[0]["date_of_service"] if newer else None, "stopped_medications": stopped, "recalls": recalls, "open_tasks": tasks, "eligibility": elig, "before_drops": urgent.before_drops(lists["allergies"], lists["problems"]) + urgent.noted(lists["next_time"]), "pressure": goals,
            "next_time": next_time.shown(conn, e), "alerts": alerts, "rules_version": cds.RULES_VERSION}


@app.put("/encounters/{encounter_id}/findings")
def put_findings(encounter_id: UUID, body: FindingsPut, confirm: bool = False,
                 user=Depends(auth.require_role("provider", "technician")), conn=conn_for):
    """Partial save. A measurement already on file is never silently replaced by a different value, or emptied:
    the call returns 409 with both values, and goes through only if `replaces` names the value on file, as the person was shown it, or with
    confirm=true (the audit log keeps both)."""
    data = body.model_dump(exclude_unset=True)
    replaces = data.pop("replaces", {})
    if not data:
        raise HTTPException(422, "no fields")
    if user["role"] == "technician" and set(data) - VITALS - {"chief_complaint"}:
        raise HTTPException(403, "technicians enter vitals only: " + ", ".join(sorted(VITALS)))
    # first, because it also locks the visit: two saves at once are compared one after the other
    e = conn.execute("UPDATE encounters SET status = 'in-progress' WHERE encounter_id = %s "
                     "AND status IN ('queued', 'in-progress') RETURNING chief_complaint",
                     (encounter_id,)).fetchone()
    if not e:
        raise HTTPException(409, "encounter not found, already signed or cancelled")
    old = {**(conn.execute("SELECT * FROM clinical_findings WHERE encounter_id = %s", (encounter_id,)).fetchone() or {}), **e}
    clash = {k: {"on_file": old[k], "new": v} for k, v in data.items()
             if k in VITALS | {"chief_complaint"} and old.get(k) is not None and old[k] != v and str(old[k]) != str(v)   # != first: one moment in two time zones is the same
             and replaces.get(k) != str(old[k])}
    if clash and not confirm:
        raise HTTPException(409, {"conflicts": {k: {kk: "" if vv is None else str(vv) for kk, vv in c.items()} for k, c in clash.items()}})
    if "chief_complaint" in data:
        reason = conn.execute("UPDATE encounters SET chief_complaint = %s WHERE encounter_id = %s RETURNING chief_complaint",
                              (data.pop("chief_complaint"), encounter_id)).fetchone()
        if not data:   # no findings row for a reason alone: an empty one would count as "measured"
            return reason
    cols = [sql.Identifier(k) for k in data]
    q = sql.SQL("INSERT INTO clinical_findings (encounter_id, clinic_id, {cols}) "
                "VALUES (%(eid)s, current_clinic(), {vals}) ON CONFLICT (encounter_id) "
                "DO UPDATE SET {sets}, updated_at = now() RETURNING *").format(
        cols=sql.SQL(", ").join(cols),
        vals=sql.SQL(", ").join(sql.Placeholder(k) for k in data),
        sets=sql.SQL(", ").join(sql.SQL("{c} = EXCLUDED.{c}").format(c=c) for c in cols))
    return {**conn.execute(q, {**data, "eid": encounter_id}).fetchone(), "urgent": urgent.saved(conn, encounter_id)}


class Measured(BaseModel):   # as typed
    model_config = ConfigDict(extra="forbid")
    iop_od: str | int | None = None
    iop_os: str | int | None = None
    va_sc_od: str | None = None
    va_sc_os: str | None = None
    va_cc_od: str | None = None
    va_cc_os: str | None = None


@app.post("/encounters/{encounter_id}/urgent-check", dependencies=[Depends(auth.require_role("provider", "technician"))])
def urgent_check(encounter_id: UUID, body: Measured, conn=conn_for):
    """Is what was just typed urgent? Saves nothing: the technician hears it while the patient still sits at the machine. A box that cannot be
    read counts as empty (saving names it), so that it never silences the others."""
    _open_encounter(conn, encounter_id)
    values = {}
    for k, v in body.model_dump(exclude_unset=True).items():
        try:
            values[k] = getattr(FindingsIn.model_validate({k: v}), k)
        except ValidationError:
            values[k] = None
    return {"urgent": urgent.typed(conn, encounter_id, values)}


def _their_patient(conn, encounter_id, user) -> str | None:
    """The name of the visit's physician if that is somebody else who still works here."""
    u = conn.execute("SELECT u.user_id, u.full_name, u.role = 'provider' AND u.disabled_at IS NULL AS here FROM encounters e JOIN users u ON u.user_id = e.provider_id "
                     "WHERE e.encounter_id = %s", (encounter_id,)).fetchone()
    return u["full_name"] if u["here"] and str(u["user_id"]) != user["sub"] else None


class UrgentNoted(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seen: list[str] = Field(min_length=1, max_length=20)   # the reasons as the physician read them


@app.post("/encounters/{encounter_id}/urgent-noted", dependencies=[Depends(auth.require_role("provider"))])
def urgent_noted(encounter_id: UUID, body: UrgentNoted, user=Depends(auth.current_user), conn=conn_for):
    """The visit's physician knows: the patient goes back to the usual order, the reason stays visible. A worse value measured later is urgent again.
    Nobody else can take the patient off that physician's list, unless their account can no longer sign."""
    _open_encounter(conn, encounter_id)
    doctor = _their_patient(conn, encounter_id, user)
    if doctor:
        raise HTTPException(403, f"This is {doctor}'s patient: only they can note it. Tell them.")
    if not urgent.note(conn, user, encounter_id, body.seen):
        raise HTTPException(409, "this has changed meanwhile: look at the visit once more")
    return {"ok": True}


# ---------- the 45-second visit: process dictation, review, sign ----------

class Dictation(BaseModel):
    transcript: str = Field(min_length=1, max_length=20000)
    told: list[told_mod.Sentence] = Field([], max_length=told_mod.MOST)     # sentences in it that were pressed at the visit assistant: their rows are filed as they were shown
    chart_ok: list[str] | None = Field(None, max_length=100)     # what the words say about somebody else and the physician was asked about (wrong_chart.py). None = a screen that cannot ask
    known: int | None = Field(None, ge=0)     # spoken_words.Words.known: how old the text on that screen is
    working_revision: int | None = Field(None, ge=1)     # the saved note this one replaces, as the page shows it: its corrections are kept (additions.keep). None = there is none


def _own_open_encounter(conn, encounter_id, user, lock=True, or_gone=False):
    # lock: the encounter row is taken FOR UPDATE first, the same order as physician_drafts.py, so process, sign and
    # working-draft saves of one visit are serialized (a second signer, or a late save, then sees 'signed').
    e = conn.execute(f"SELECT e.*, {deid.NAMES}, p.dob FROM encounters e "
                     "JOIN patients p USING (patient_id, clinic_id) WHERE encounter_id = %s"
                     + (" FOR UPDATE OF e" if lock else ""), (encounter_id,)).fetchone()
    if not e:
        raise HTTPException(404, "encounter not found")
    if str(e["provider_id"]) != user["sub"] and not (or_gone and conn.execute(
            f"SELECT 1 FROM users u WHERE u.user_id = %s AND {GONE}", (e["provider_id"],)).fetchone()):
        raise HTTPException(403, "only the encounter's provider can process or sign it")
    _not_closed(e)
    return e


def _not_closed(e):
    if e["status"] == "cancelled":
        raise HTTPException(409, "this visit was cancelled")
    if e["status"] not in ("queued", "in-progress"):
        raise HTTPException(409, "encounter already signed")


# The four steps /process and /add-words (additions.py) share.
def all_written(transcript: str) -> None:
    """The page's mark for speech without words (web/lib/speech/open.ts): a note made of such a text would hide the gap."""
    if re.search(r"words missing \d\d:\d\d:\d\d", transcript, re.I):
        raise HTTPException(422, "some dictated words were not written down: type them in, or say that nothing is missing, then make the note")


def scribe_input(conn, e) -> dict:
    """What the technician recorded, for the scribe and the review."""
    audit.read(conn, "patients", [e], "patient_id")   # name/DOB read to mask them
    f = conn.execute("SELECT va_sc_od, va_sc_os, va_cc_od, va_cc_os, iop_od, iop_os FROM clinical_findings "
                     "WHERE encounter_id = %s", (e["encounter_id"],)).fetchone() or {}
    baseline = {k: v for k, v in f.items() if v is not None}
    if e["chief_complaint"]:
        baseline["chief_complaint"] = deid.mask(e["chief_complaint"], e["first_name"], e["last_name"], e["dob"])
    return baseline


def run_scribe(masked: str, baseline: dict) -> scribe.ScribeResult:
    try:
        return scribe.structure(masked, baseline)
    except scribe.ScribeError as exc:   # no fallback to simulated output: say what failed, keep the dictation
        raise HTTPException(503 if exc.retryable else 502, {"scribe_error": exc.kind, "message": f"{exc} Your dictation is kept on screen; nothing was saved.",
                                                            "retryable": exc.retryable})


def draft_out(conn, e, result: scribe.ScribeResult, masked: str, ms: int, told=()) -> dict:
    """The stored content of an AI draft: the reviewed result with its coding problems, alerts and origin. told: sentences pressed at the visit assistant."""
    problems = scribe.check(result.billing, e["date_of_service"]) + treatments_mod.billed_twice(result.billing.procedures)
    lists = chart_lists(conn, e["patient_id"], active_only=True)
    return {**result.model_dump(), "problems": problems, "alerts": drug_check.visit(lists, told_mod.said(masked, told), result.medications, result.billing.procedures, None, result.billing.icd10_codes, _plan_words(result.findings), e["dob"], e["date_of_service"]),
            "total_charges": scribe.total_charges(result.billing, charges.prices(conn, e["date_of_service"])),
            "drugs_heard": treatments_mod.heard(masked), "drug_quotes": treatments_mod.drug_quotes(masked),
            "model": scribe.label(), "served_by": result._served_by, "simulated": scribe.simulated(),
            "prompt_version": scribe.PROMPT_VERSION, "structuring_ms": ms}


@app.post("/encounters/{encounter_id}/process")
def process(encounter_id: UUID, body: Dictation, provisional: bool = False, user=Depends(auth.require_role("provider")),
            conn=conn_for):
    """Edge transcript + tech baseline -> de-identify -> scribe -> structured draft, checked in code.
    provisional=true (while the physician is still talking): the draft is returned for display only, marked
    provisional, and nothing is stored, so it can never be signed. Otherwise it is stored as a note version with the
    original dictation; no clinical field changes until /sign."""
    all_written(body.transcript)
    e = _own_open_encounter(conn, encounter_id, user, lock=False)   # no lock across the (slow) AI call: see below
    wrong_chart.before_a_note(conn, e, user, body.transcript, body.chart_ok, body.known)
    baseline = scribe_input(conn, e)
    said, told = body.transcript, body.told
    if old := physician_drafts._latest_ai(conn, encounter_id):
        wd = physician_drafts._latest_rev(conn, encounter_id)
        if body.working_revision and not provisional:
            from . import additions      # it needs this module
            if kept := additions.keep(conn, e, user, body.transcript, body.working_revision, baseline, body.chart_ok, body.known):
                return {"baseline": baseline, "provisional": False, **kept.pop("draft"), "kept": kept}
        said, told = told_mod.again(said, told, old["transcript"], old["content"], wd["content"] if wd and wd["source_draft_version"] == old["version"] else None)
    t0 = time.perf_counter()
    while True:      # a pressed sentence whose row does not go with the rest of the note is read like any other sentence after all
        text, told = told_mod.take(said, told)
        masked = deid.mask(text, e["first_name"], e["last_name"], e["dob"])
        result = run_scribe(masked, baseline)
        if not (back := told_mod.unsure(result, told)):
            break
        told = [s for s in told if s not in back]
    ms = round((time.perf_counter() - t0) * 1000)
    result.review = scribe.review(result, masked, baseline)
    result = told_mod.file(result, told)
    out = {**draft_out(conn, e, result, masked, ms, told), **({"told": told} if told else {})}
    now_reads = {"transcript": text} if text != body.transcript else {}      # what the page shows as dictated from now on
    if provisional:
        return {"sent_to_llm": masked, "baseline": baseline, "provisional": True, "draft_version": None, **out, **now_reads}
    # Only now, for the short write, take the encounter lock (same order as sign and physician-draft saves) and look
    # again: the visit may have been signed while the model was working; the version is numbered under the lock.
    now = conn.execute("SELECT status FROM encounters WHERE encounter_id = %s FOR UPDATE", (encounter_id,)).fetchone()
    _not_closed(now)
    wrong_chart.before_a_note(conn, e, user, body.transcript, body.chart_ok, body.known, again=True)
    if body.working_revision and (wd := physician_drafts._latest_rev(conn, encounter_id)) and wd["revision"] != body.working_revision:      # corrected in another window meanwhile
        raise physician_drafts._err(409, "revision_conflict", "the note changed since you opened it: no new one was made", current_revision=wd["revision"], working=physician_drafts._public(wd))
    version = conn.execute("SELECT coalesce(max(version), 0) + 1 AS v FROM notes WHERE encounter_id = %s",
                           (encounter_id,)).fetchone()["v"]
    row = conn.execute("INSERT INTO notes (clinic_id, encounter_id, version, kind, transcript, content, model, created_by) "
                       "VALUES (current_clinic(), %s, %s, 'ai_draft', %s, %s, %s, %s) RETURNING version, transcript, content, created_at",
                       (encounter_id, version, text, Jsonb(out), scribe.label(), user["sub"])).fetchone()
    spoken_words.in_a_note(conn, encounter_id, body.transcript)
    return {"sent_to_llm": masked, "baseline": baseline, "provisional": False, "draft_version": version, **out, **now_reads}


class MedCheck(BaseModel):
    medications: list[scribe.MedDraft]
    procedures: list[scribe.Code] = []                          # with treatments: the drugs given today
    treatments: list[treatments_mod.Detail] = []
    diagnoses: list[scribe.Diagnosis] = []
    told: list[told_mod.Sentence] = Field([], max_length=told_mod.MOST)


@app.post("/encounters/{encounter_id}/check-meds")
def check_meds(encounter_id: UUID, body: MedCheck, user=Depends(auth.require_role("provider")), conn=conn_for):
    """Decision support for the prescriptions and the drugs given today, as the physician edits them (same rules as /sign)."""
    e = _own_open_encounter(conn, encounter_id, user, lock=False)
    lists = chart_lists(conn, e["patient_id"], active_only=True)
    draft = _latest_draft(conn, e)
    masked = told_mod.said(draft["transcript"], draft["content"].get("told"), body.told)      # the same words /sign reads
    return [a for a in drug_check.visit(lists, masked, body.medications, body.procedures, body.treatments, body.diagnoses, None, e["dob"], e["date_of_service"])
            if a["severity"] == "stop"]


@app.post("/encounters/{encounter_id}/told")
def told_the_assistant(encounter_id: UUID, body: told_mod.Told, user=Depends(auth.require_role("provider")), conn=conn_for):
    """What a press on an instruction to the visit assistant files, worked out from its words (told.py). Stores nothing."""
    _own_open_encounter(conn, encounter_id, user, lock=False)
    return told_mod.look(body)


@app.post("/encounters/{encounter_id}/fact")
def told_a_fact(encounter_id: UUID, body: told_facts.Said, user=Depends(auth.require_role("provider")), conn=conn_for):
    """A fact about the patient told to the visit assistant: does it count in the drug checks, and what would a press put on a list (told_facts.py). Stores nothing."""
    e = _own_open_encounter(conn, encounter_id, user, lock=False)
    lists = chart_lists(conn, e["patient_id"], active_only=True)
    return {**told_facts.look(body.words, lists), "meds": told_meds_routes.told_one(conn, e, lists["medications"], body.words)}


MED_LIST_CHANGED = "The patient's medication list was changed by someone else meanwhile. Nothing was saved: open Review & sign again to see the list as it is now."


def _plan_words(f) -> str:
    return f"{f.assessment_text or ''}\n{f.plan_text or ''}"


def _send_rx(user, line) -> str:
    try:
        erx.get().send(line, {"user_id": user["sub"]}, None)
        return "sent"
    except erx.NotConfigured:
        return "not-sent"
    except Exception:
        return "failed"


def _latest_draft(conn, e):
    """The newest AI draft, its dictation with the patient's name and date of birth masked, as the draft was made from it."""
    d = conn.execute("SELECT transcript, content, created_at FROM notes WHERE encounter_id = %s AND kind = 'ai_draft' ORDER BY version DESC LIMIT 1", (e["encounter_id"],)).fetchone()
    return {**d, "transcript": deid.mask(d["transcript"] or "", *deid.names_then(conn, e["patient_id"], d["created_at"], e["encounter_id"]))} if d else {"transcript": "", "content": {}}



def said_today(conn, e, words: str, told: list[str]) -> str:
    """Everything of this visit that a drug check reads, masked: what the note was made from, the words in the box now, and what the visit assistant was told."""
    draft = _latest_draft(conn, e)
    box = deid.mask(words, e["first_name"], e["last_name"], e["dob"]) if words.strip() else ""
    return told_mod.said("\n".join(dict.fromkeys(x for x in (draft["transcript"], box) if x)), draft["content"].get("told"), told)


class MedListIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    medications: list[scribe.MedDraft]
    assessment_text: str | None = Field(None, max_length=20000)
    plan_text: str | None = Field(None, max_length=20000)
    follow_up: str | None = Field(None, max_length=20000)
    orders: list[scribe.Order] = []
    refraction_od: str | None = Field(None, max_length=200)      # the glasses numbers of the note
    refraction_os: str | None = Field(None, max_length=200)
    told: list[told_mod.Sentence] = Field([], max_length=told_mod.MOST)


def _glasses(conn, encounter_id, note) -> dict | None:
    """The glasses numbers signing this note can make a prescription of (glasses.offer), as they stand in the note on the screen."""
    tech = conn.execute("SELECT refraction_od, refraction_os FROM clinical_findings WHERE encounter_id = %s", (encounter_id,)).fetchone() or {}
    return glasses_mod.offer({f: getattr(note, f) or tech.get(f) for f in refraction.FIELDS.values()}, tech)


@app.post("/encounters/{encounter_id}/medication-list")
def medication_list(encounter_id: UUID, body: MedListIn, user=Depends(auth.require_role("provider")), conn=conn_for):
    """What signing this note will do to the patient's medication list, what only the physician can answer, and which letters it writes, and the glasses prescription.
    `returns`: the return visits it puts on the front desk's list, each with the last day it can wait (LATE_AFTER). Saves nothing."""
    e = _own_open_encounter(conn, encounter_id, user, lock=False)
    active = chart_list(conn, e["patient_id"], "medications", active_only=True)
    plan = med_list.changes(active, body.medications, _plan_words(body))
    asked_meds = med_list.questions(active, plan, _plan_words(body), body.medications)
    settled = {q["row"]["med_id"] for q in asked_meds} | {c["old"]["med_id"] for c in plan if c["old"]}
    draft = _latest_draft(conn, e)
    day = lambda n: e["date_of_service"] + dt.timedelta(days=n)
    return {"returns": [{"due_on": day(n), "late_after": day(n + min(30, n // 4))} for n in return_days(body.follow_up, body.plan_text)],
            "shown": [m["med_id"] for m in active],
            "changes": [{"from": med_list.label(c["old"]) if c["old"] else None, "to": med_list.label(c["line"])} for c in plan],
            "questions": [{"med_id": q["row"]["med_id"], "label": med_list.label(q["row"]), "eye": q["row"]["eye"], "why": q.get("ask", q["why"])}
                          for q in asked_meds],
            "refills": [med_list.label(r) for r in med_list.refill_lines(active, body.medications)[0]],
            "same": [med_list.label(r) for r in med_list.same(active, [m for m in body.medications if not m.refill])],   # prescribed again word for word: nothing is sent. Also when it is asked about: the note prescribes it, so the window says so
            "unclear": med_list.unclear(active, _plan_words(body)),
            "check": told_meds_routes.open_lines(conn, e, active, told_mod.said(draft["transcript"], draft["content"].get("told"), body.told), _plan_words(body), [m.name for m in body.medications], asked=asked_at_signing(asked_meds)),      # what he takes was said and the list was not changed: a technician asks
            "others": [{"med_id": m["med_id"], "label": med_list.label(m), "eye": m["eye"]} for m in active if m["med_id"] not in settled],
            "not_prescribed": own_words.not_prescribed(body.plan_text, body.medications, active),      # drugs that stand in the plan only: one line, holds nothing up
            "glasses": _glasses(conn, encounter_id, body),
            "letters": letters.wanted(conn, e, body.plan_text, body.follow_up, body.orders, draft),
            "papers": papers.wanted(conn, e, body.plan_text, body.follow_up, body.orders, draft)}


class Telemetry(BaseModel):
    """Measured in the browser, no PHI. Seconds are split so the target is about software time, not patient care:
    active = the physician touching/typing on this screen while it is visible; dictation = microphone on (that is
    talking to/about the patient, not software work); review = from the draft appearing to Sign; idle = visible but
    untouched; background = tab hidden. Latencies in ms."""
    model_config = ConfigDict(extra="forbid")
    active_seconds: int = Field(ge=0, le=36000)
    dictation_seconds: int = Field(0, ge=0, le=36000)
    review_seconds: int = Field(0, ge=0, le=36000)
    idle_seconds: int = Field(0, ge=0, le=36000)
    background_seconds: int = Field(0, ge=0, le=36000)   # tab hidden (another window, another patient)
    open_to_context_ms: int | None = Field(None, ge=0, le=600000)
    dictation_start_ms: int | None = Field(None, ge=0, le=600000)
    partial_latency_ms: int | None = Field(None, ge=0, le=600000)
    final_transcript_ms: int | None = Field(None, ge=0, le=600000)
    structuring_ms: int | None = Field(None, ge=0, le=600000)
    edits: int = Field(0, ge=0, le=10000)
    manual_entries: int = Field(0, ge=0, le=10000)


class Ack(BaseModel):
    """A confirmation of ONE review item as it looked: `fingerprint` is copied from the item the server sent."""
    model_config = ConfigDict(extra="forbid")
    item_id: str = Field(max_length=120)
    fingerprint: str = Field(max_length=32)


class MedAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    med_id: UUID
    stop: bool                                   # False = it stays on the list
    eye: Literal["OD", "OS"] | None = None       # only this eye is stopped (the line is for both)


class MedListSeen(BaseModel):
    """What the signing dialog showed of the medication list and what the physician answered there (POST .../medication-list)."""
    model_config = ConfigDict(extra="forbid")
    shown: set[UUID]
    answers: list[MedAnswer] = Field([], max_length=100)
    unclear_settled: bool = False                # the physician has said which lines the words without a line ("stop the antibiotic drop") mean, or none


class LettersSeen(BaseModel):
    """The letters the signing dialog showed (their `key`), and which of them the physician left on."""
    model_config = ConfigDict(extra="forbid")
    shown: set[str]
    on: set[str]


class SignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    draft_version: int                # the AI draft the physician reviewed; must be the latest one
    findings: scribe.Exam
    billing: scribe.Billing
    orders: list[scribe.Order] = []
    medications: list[scribe.MedDraft] = []
    follow_up: str | None = Field(None, max_length=500)
    treatments: list[treatments_mod.Detail] | None = Field(None, max_length=40)   # the drug of each procedure done; None: this client did not show it
    working_revision: int | None = Field(None, ge=1)   # the saved working draft (physician-draft) this signature is based on
    acknowledgements: list[Ack] = Field([], max_length=200)   # value-bound confirmations (see review_protocol.py)
    acknowledged: list[str] = Field([], max_length=200)   # OLD protocol: bare ids; refused unless EHR_LEGACY_UNBOUND_ACK=1 (and then only without a working draft)
    medication_list: MedListSeen | None = None   # None: this client did not show it; nothing is replaced, every open question becomes a task
    papers: paper_words.Seen | None = None            # None: this client did not show them; what was asked for is written
    letters: LettersSeen | None = None           # None: this client did not show them; what was asked for is written, a letter nobody asked for waits for the next visit
    glasses: glasses_mod.Seen | None = None          # None: this client did not ask about a glasses prescription; none is written, and the front desk is told
    fulfilled_recalls: list[UUID] = Field([], max_length=20)   # open recalls of this patient that this visit completes
    told: list[told_mod.Sentence] = Field([], max_length=told_mod.MOST)     # sentences pressed at the visit assistant (told.py)
    meds_left: list[Annotated[str, Field(max_length=20)]] = Field([], max_length=100)     # "Not needed" on a line of what he takes (told_meds.py)
    telemetry: Telemetry | None = None


def gone_at_signing(stopped, med_plan) -> set[str]:
    """Lines of the medication list that the signature itself stops or replaces."""
    return {str(m["med_id"]) for m, _ in stopped} | {str(c["old"]["med_id"]) for c in med_plan if c["old"]}


def asked_at_signing(asked_meds) -> set[str]:
    """Lines whose stop the plan names: the signing window asks about them, so "he stopped it" is not asked about a second time."""
    return {str(q["row"]["med_id"]) for q in asked_meds if q["why"].startswith("The plan:")}


def used_as_written(active, medications, refills) -> list:
    """Lines that are prescribed again or refilled now: what the patient had said about using them is over."""
    return [m["med_id"] for m in [*med_list.same(active, [m for m in medications if not m.refill]), *(r for r in refills if r["use_kind"] == "not using")] if m["use_kind"]]


@app.post("/encounters/{encounter_id}/sign")
def sign(encounter_id: UUID, body: SignIn, background: BackgroundTasks,
         user=Depends(auth.require_role("provider")), conn=conn_for):
    """Provider signs the reviewed note. The server re-reviews the final note against the stored draft, the original
    dictation and the technician's values (signing.py); nothing the browser says about review state is trusted.
    Then, in one transaction: findings saved, signed note version (with provenance), problems, medications, tasks and
    recall created, the recalls the physician named marked fulfilled (no others), claim created and either queued or sent
    to the biller. The claim is queued after the commit."""
    e = _own_open_encounter(conn, encounter_id, user)
    audit.read(conn, "patients", [e], "patient_id")   # name/DOB read to mask the stored dictation again
    pid, dos = e["patient_id"], e["date_of_service"]
    # A visit is signed with exactly the images stored at that moment: not while one is still uploading (the database
    # enforces this too, race-free: trigger encounter_sign_waits_for_images, migration 014). Stale uploads fail first.
    from . import imaging
    imaging.sweep(conn)
    if conn.execute("SELECT 1 FROM imaging_instances i JOIN imaging_studies s USING (study_id) "
                    "WHERE s.encounter_id = %s AND i.status = 'uploading'", (encounter_id,)).fetchone():
        raise HTTPException(409, "an image is still uploading to this visit: wait until it is stored (or has failed), "
                                 "then sign")
    if conn.execute("SELECT 1 FROM imaging_studies WHERE encounter_id = %s AND read_outdated_at IS NOT NULL",
                    (encounter_id,)).fetchone():
        raise HTTPException(409, "an imaging read of this visit is out of date (its images changed after it was read): "
                                 "re-review the images and read the study again, then sign")
    draft = conn.execute("SELECT version, transcript, content, created_at FROM notes WHERE encounter_id = %s AND kind = 'ai_draft' "
                         "ORDER BY version DESC LIMIT 1", (encounter_id,)).fetchone()
    if not draft:
        raise HTTPException(422, {"problems": ["structure the dictation first: there is no draft to sign"]})
    if body.draft_version != draft["version"]:
        raise HTTPException(409, {"problems": [f"draft {body.draft_version} is not the latest (version "
                                               f"{draft['version']}); review the latest draft"]})
    # A saved working draft of THIS AI draft must be named: a client that never saw it (legacy, or an old tab) cannot
    # sign over the physician's saved edits. No working draft (or one made on an older AI draft) -> as before.
    wd = physician_drafts._latest_rev(conn, encounter_id)
    if wd and wd["source_draft_version"] == draft["version"] and body.working_revision != wd["revision"]:
        raise HTTPException(409, {"code": "working_revision_stale", "message": "this visit has a saved working draft "
                                  "you did not review: reload it, then sign", "current_revision": wd["revision"],
                                  "your_revision": body.working_revision})
    spoken_words.before_signing(conn, encounter_id, draft["transcript"])
    problems = scribe.check(body.billing, dos) + treatments_mod.billed_twice(body.billing.procedures)
    if problems:
        raise HTTPException(422, {"problems": problems})
    ai = scribe.ScribeResult(**{k: draft["content"][k] for k in scribe.ScribeResult.model_fields if k in draft["content"]})
    masked = deid.mask(draft["transcript"], *deid.names_then(conn, pid, draft["created_at"], encounter_id))
    on_file = conn.execute("SELECT * FROM clinical_findings WHERE encounter_id = %s", (encounter_id,)).fetchone() or {}
    conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (pid,))   # two visits of one patient signed at once: one list after the other
    lists = chart_lists(conn, pid, active_only=True)
    active = lists["medications"]
    if body.medication_list and body.medication_list.shown != {m["med_id"] for m in active}:
        raise HTTPException(409, {"code": "medication_list_changed", "message": MED_LIST_CHANGED})
    alerts = drug_check.visit(lists, told_mod.said(masked, draft["content"].get("told"), body.told), body.medications, body.billing.procedures, body.treatments, body.billing.icd10_codes, _plan_words(body.findings), e["dob"], e["date_of_service"])
    stops = [a for a in alerts if a["severity"] == "stop"]
    # Review of the EXACT submitted note (review_protocol.py): a confirmation counts only for the value it was made
    # about. Saved confirmations of the current working draft count too, but only where their fingerprint still equals
    # the server's fingerprint for the submitted content. Bare `acknowledged` ids are the old protocol: ignored once a
    # working draft of this AI draft exists (they cannot say WHICH value was confirmed), else accepted if allowed.
    live_wd = wd and wd["source_draft_version"] == draft["version"]
    acks = [(a.item_id, a.fingerprint) for a in body.acknowledgements]
    if live_wd:
        acks += [(d["item_id"], d["fingerprint"]) for d in wd["review_decisions"] if d["decision"] in ("confirm", "correct")]
    legacy = [] if live_wd or not config.LEGACY_UNBOUND_ACK else body.acknowledged
    rv = review_protocol.evaluate(
        encounter_id=encounter_id, source_version=draft["version"], working_revision=wd["revision"] if live_wd else None,
        ai=ai, masked=masked, on_file=on_file, findings=body.findings, billing=body.billing, orders=body.orders,
        medications=body.medications, follow_up=body.follow_up, stops=alerts, acks=acks, legacy_ids=legacy,
        carried=review_protocol.carried(draft["content"]), on_list=active, last=unchanged.on_file(conn, e, masked), again=same_again.on_file(conn, e, masked, body.findings), told=(pressed := told_mod.of(draft["content"].get("told"), body)))
    r = rv["r"]
    if rv["open"]:
        raise HTTPException(422, {"code": "review_required", "problems": review_protocol.problems(rv["open"]),
                                  "review": {"source_draft_version": draft["version"],
                                             "working_revision": wd["revision"] if live_wd else None,
                                             "items": rv["open"], "rejected_acknowledgements": rv["rejected"],
                                             "legacy_acknowledged_ignored": bool(body.acknowledged) and not legacy}})
    # Follow-ups this visit completes. One the front desk closed meanwhile (a saved draft can still name it) has ended with
    # its own reason: it is left out rather than blocking the signature.
    closed = {r["recall_id"] for r in conn.execute("SELECT recall_id FROM recalls WHERE patient_id = %s AND status = "
                                                   "'closed' AND recall_id = ANY(%s)", (pid, body.fulfilled_recalls))}
    fulfilled = [x for x in dict.fromkeys(body.fulfilled_recalls) if x not in closed]
    stop_acked = {i["item_id"]: i["message"] for i in rv["items"] if i["kind"] == "alert" and i["item_id"] in rv["accepted"]}

    med_plan = med_list.changes(active, body.medications, _plan_words(body.findings))
    if not body.medication_list:   # the physician never saw what would be replaced: add, and ask
        med_plan = [{"line": c["line"], "old": None} for c in med_plan]
    asked_meds = med_list.questions(active, med_plan, _plan_words(body.findings), body.medications)
    answers = {a.med_id: a for a in body.medication_list.answers} if body.medication_list else {}
    rows = {m["med_id"]: m for m in active}
    if set(answers) - set(rows):
        raise HTTPException(422, {"problems": ["an answer names a medication that is not on this patient's list"]})
    if any(a.stop and a.eye and rows[k]["eye"] not in ("OU", a.eye) for k, a in answers.items()):
        raise HTTPException(422, {"problems": ["an answer names an eye that medication is not for"]})
    stopped = [(rows[k], a.eye if rows[k]["eye"] == "OU" else None) for k, a in answers.items() if a.stop]
    # "Refill all drops.": lines of the list, word for word. One that is not there as it was shown is never made into a prescription, and what is stopped or changed is not refilled as well.
    refills, unknown = med_list.refill_lines(active, body.medications)
    ends = {str(k) for k, a in answers.items() if a.stop} | {str(c["old"]["med_id"]) for c in med_plan if c["old"]}
    if unknown:
        raise HTTPException(409, {"code": "medication_list_changed", "message": f"Not on the medication list any more as it stood here, so nothing was signed: refill of {'; '.join(unknown)}. Take it off the note, or prescribe it."})
    if both := [med_list.label(r) for r in refills if str(r["med_id"]) in ends]:
        raise HTTPException(422, {"problems": [f"{'; '.join(both)}: refilled in the note, and stopped or changed as well. Take one of the two off."]})
    despite = {r["med_id"]: calls.gone_past(lists, r, e["dob"], e["date_of_service"], masked, stop_acked.values()) for r in refills}
    unanswered = [q for q in asked_meds if q["row"]["med_id"] not in answers]
    unclear = [] if body.medication_list and body.medication_list.unclear_settled else med_list.unclear(active, _plan_words(body.findings))

    # Only values that are documented are written; an empty field never erases a technician's measurement.
    data = {k: v for k, v in body.findings.model_dump().items() if v not in (None, "")}
    if data:
        cols = [sql.Identifier(k) for k in data]
        conn.execute(sql.SQL("INSERT INTO clinical_findings (encounter_id, clinic_id, {cols}) "
                             "VALUES (%(eid)s, current_clinic(), {vals}) ON CONFLICT (encounter_id) "
                             "DO UPDATE SET {sets}, updated_at = now()").format(
            cols=sql.SQL(", ").join(cols), vals=sql.SQL(", ").join(sql.Placeholder(k) for k in data),
            sets=sql.SQL(", ").join(sql.SQL("{c} = EXCLUDED.{c}").format(c=c) for c in cols)), {**data, "eid": encounter_id})
    signed = conn.execute("SELECT * FROM clinical_findings WHERE encounter_id = %s", (encounter_id,)).fetchone() or {}
    version = draft["version"] + 1 if not conn.execute(
        "SELECT 1 FROM notes WHERE encounter_id = %s AND version > %s", (encounter_id, draft["version"])).fetchone() \
        else conn.execute("SELECT max(version) + 1 AS v FROM notes WHERE encounter_id = %s", (encounter_id,)).fetchone()["v"]
    res = coding.resource(dos)
    ai_billing = ai.billing
    given = treatments_mod.record(conn, user, pid, encounter_id, dos, body.billing.procedures, body.treatments,
                                  lambda kind, title, eye, role, detail: _task(conn, pid, encounter_id, kind, title, eye, role, detail=detail))
    wanted = letters.wanted(conn, e, body.findings.plan_text, body.follow_up, body.orders, {**draft, "transcript": masked})
    if body.letters and body.letters.shown != {a["key"] for a in wanted}:
        raise HTTPException(409, {"code": "medication_list_changed", "message": "The letters for this note changed while the signing window was open, so nothing was signed. Press Review & sign again."})
    sheets = papers.wanted(conn, e, body.findings.plan_text, body.follow_up, body.orders, {**draft, "transcript": masked})
    printing = papers.going(sheets, body.papers, dos)
    spectacles = _glasses(conn, encounter_id, body.findings)
    if body.glasses and body.glasses.on and (not spectacles or (spectacles["od"], spectacles["os"]) != (body.glasses.od, body.glasses.os)):
        raise HTTPException(409, {"code": "medication_list_changed", "message": "The glasses numbers changed while the signing window was open, so nothing was signed. Press Review & sign again."})
    going = [a for a in wanted if a["key"] != "other letter" and (a["key"] in body.letters.on if body.letters else not a["off"] and a["why"] != "new")]
    refused = [a["name"] for a in wanted if body.letters and a["why"] == "new" and a not in going]      # not offered again
    content = {"findings": {k: (str(v) if isinstance(v, (dt.datetime, dt.date)) else v) for k, v in signed.items()
                            if k not in ("encounter_id", "clinic_id", "updated_at") and v is not None},
               "provenance": r["provenance"], "corrections": r["corrections"],
               "unchanged": rv["unchanged"],                        # findings taken over from the last exam, with the day they were described
               "acknowledged": [{"id": i["item_id"], "message": i["message"], "binding": rv["accepted"][i["item_id"]]}
                                for i in rv["items"] if i["item_id"] in rv["accepted"]],
               "billing": body.billing.model_dump(), "orders": [o.model_dump() for o in body.orders],
               "medications": [m.model_dump() for m in body.medications], "follow_up": body.follow_up,
               **({"told": pressed} if pressed else {}),       # pressed at the visit assistant, in the words that were pressed
               "medication_list": {"changed": [{"from": med_list.label(c["old"]), "to": med_list.label(c["line"])} for c in med_plan if c["old"]],
                                   "stopped": [{"was": med_list.label(m), "eye": eye} for m, eye in stopped],
                                   "kept": [med_list.label(rows[k]) for k, a in answers.items() if not a.stop], "unanswered": [med_list.label(q["row"]) for q in unanswered], "unclear": unclear},
               "glasses": spectacles and {"od": spectacles["od"], "os": spectacles["os"], "prescribed": body.glasses.on if body.glasses else None},
               "letters": going, "letters_off": refused, "papers": [papers.label(p) for p in printing], "treatments": given, "recalls_fulfilled": [str(x) for x in fulfilled],
               "changed_from_draft": {
                   "codes": signing.list_diff([ai_billing.visit_code] + ai_billing.procedures + ai_billing.diagnostics
                                              + ai_billing.icd10_codes, [body.billing.visit_code] + body.billing.procedures
                                              + body.billing.diagnostics + body.billing.icd10_codes, lambda c: c.code),
                   "medications": signing.list_diff(ai.medications, body.medications, lambda m: f"{m.name} {m.eye}"),
                   "orders": signing.list_diff(ai.orders, body.orders, lambda o: o.title)},
               "working_revision": body.working_revision if wd and wd["source_draft_version"] == draft["version"] else None,
               "working_matches_signed": bool(wd and wd["content"] == {
                   k: v for k, v in body.model_dump(mode="json").items() if k in wd["content"]}),
               "draft_version": draft["version"], "draft_model": draft["content"].get("model"),
               "draft_simulated": draft["content"].get("simulated"),
               "prompt_version": draft["content"].get("prompt_version"), "coding_version": coding.label(res),
               "cds_rules": cds.RULES_VERSION, "imaging_storage": storage.describe()}
    conn.execute("INSERT INTO notes (clinic_id, encounter_id, version, kind, transcript, content, created_by) "
                 "VALUES (current_clinic(), %s, %s, 'signed', %s, %s, %s)",
                 (encounter_id, version, draft["transcript"], Jsonb(content), user["sub"]))

    if body.glasses and body.glasses.on:
        glasses_mod.write(conn, user, encounter_id, dos, body.glasses.od, body.glasses.os)
    # Downstream work, from what the physician just approved (nothing here comes from the AI unreviewed).
    on_list = lists["problems"]
    for d in body.billing.icd10_codes:
        add, old = problem_list.step(on_list, d.code, d.eye)
        if not add:
            if (known := problem_list.confirms(on_list, d.code, d.eye)) and not known["encounter_id"]:   # typed by the staff, now the physician's own
                conn.execute("UPDATE problems SET encounter_id = %s WHERE problem_id = %s AND status = 'active'", (encounter_id, known["problem_id"]))
            continue
        old = [p for p in old if p in lists["problems"]]   # two lines of one note never replace each other
        new = conn.execute("INSERT INTO problems (clinic_id, patient_id, encounter_id, code, description, eye, source) "
                           "VALUES (current_clinic(), %s, %s, %s, %s, %s, 'signed visit') RETURNING *", (pid, encounter_id, d.code, d.description, d.eye)).fetchone()
        conn.execute("UPDATE problems SET status = 'replaced', ended_at = now(), ended_by = %s, ended_reason = %s, replaced_by = %s WHERE problem_id = ANY(%s) AND status = 'active'",
                     (user["sub"], f"signed as {d.code} on {dos}", new["problem_id"], [p["problem_id"] for p in old]))
        on_list = [p for p in on_list if p not in old] + [new]
    # Only the recalls the physician names are completed by this visit (with the visit, who and when); every other
    # recall of the patient stays as it is. Not this patient's, another clinic's (RLS) or not open -> nothing is signed.
    for rid in fulfilled:
        if not conn.execute("UPDATE recalls SET status = 'done', fulfilled_by_encounter = %s, done_at = now(), done_by = %s "
                            "WHERE recall_id = %s AND patient_id = %s AND status IN ('due', 'scheduled') RETURNING recall_id",
                            (encounter_id, user["sub"], rid, pid)).fetchone():
            raise HTTPException(422, {"problems": [f"recall {rid} is not an open recall of this patient"]})
    # The recall this visit was booked from, if the physician left it open: it needs a new appointment.
    left_open = conn.execute("UPDATE recalls SET status = 'due' WHERE status = 'scheduled' AND recall_id IN (SELECT recall_id FROM "
                             "appointments WHERE encounter_id = %s AND status = 'checked-in') RETURNING recall_id", (encounter_id,)).fetchall()
    _late_booking_over(conn, user, *fulfilled, *(r["recall_id"] for r in left_open))
    _reminders_met(conn, user, pid)                                           # a diagnosis signed just now may be what one asks for
    new_allergies, new_problems = said_risks.not_on_chart({**lists, "problems": on_list, "next_time": next_time.spoken(conn, pid, encounter_id)}, told_mod.said(masked, pressed))      # the next visit's drug check reads only the chart
    for title, said, ask in said_risks.reminders(new_allergies, new_problems):
        # said again while the first reminder is open: that one stays, with its age
        if not conn.execute("UPDATE tasks SET detail = concat_ws(E'\n', detail, 'Said again on ' || current_date || ': \u201c' || %s || '\u201d') WHERE patient_id = %s AND kind = 'clinical' "
                            "AND role = 'technician' AND title = %s AND status = 'open' RETURNING 1", (said, pid, title)).fetchone():
            _task(conn, pid, encounter_id, "clinical", title, None, "technician", detail=f"Said at the visit: \u201c{said}\u201d Ask the patient and {ask}; close with what was found.")
    for a_id, msg in stop_acked.items():   # an overridden allergy/drug alert: clinical staff confirm before dispensing
        if ":given:" in a_id:              # it is in the eye already: nothing to hold back, and the confirmation is kept with the signed note
            continue
        _task(conn, pid, encounter_id, "clinical", "Alert overridden at signing: " + msg, None, "technician",
              detail="The physician acknowledged this decision-support alert and kept the medication. Confirm with "
                     "the patient (reaction history) before the prescription leaves the clinic; close with what was found.")
    med_list.apply(conn, user, pid, encounter_id, med_plan, stopped, lambda line: _send_rx(user, line),
                   lambda kind, title, eye, role, detail: _task(conn, pid, encounter_id, kind, title, eye, role, detail=detail))
    med_list.refill(conn, user, e, conn.execute("SELECT full_name FROM users WHERE user_id = %s", (user["sub"],)).fetchone()["full_name"], refills, same_again.words_for_refills(masked, body.findings),
                    despite, lambda line: _send_rx(user, line), lambda kind, title, eye, role, detail: _task(conn, pid, encounter_id, kind, title, eye, role, detail=detail))
    told_meds_routes.at_signing(conn, e, active, told_mod.said(masked, pressed), _plan_words(body.findings), [m.name for m in body.medications],
                                gone_at_signing(stopped, med_plan), asked_at_signing(unanswered), body.meds_left, {str(m["med_id"]) for m, eye in stopped if eye})
    # prescribed or refilled now: what he said about the old line is over
    conn.execute("UPDATE medications SET use_kind = NULL, use_words = NULL, use_on = NULL, use_by = NULL, use_encounter = NULL WHERE med_id = ANY(%s) AND status = 'active' AND use_kind IS NOT NULL",
                 (used_as_written(active, body.medications, refills),))
    told_meds_routes.checked(conn, user, pid)
    for q in unanswered:   # it may be stopped or replaced and nobody said whether it is: visible, never silent
        _task(conn, pid, encounter_id, "clinical", f"Medication list: is it stopped? {med_list.label(q['row'])}", q["row"]["eye"], "technician",
              detail=f"{q['why']} It is still on the patient's list, and nobody said at signing.{told_meds_routes.words_about(told_mod.said(masked, pressed), q['row'])} Ask the physician; if it is stopped, press Stop on the chart. Close with the answer.")
    if unclear:
        _task(conn, pid, encounter_id, "clinical", "Medication list: which medication does the plan stop?", None, "technician",
              detail="The plan: " + " ".join(f"\u201c{q}\u201d" for q in unclear) + " No line of the patient's list was recognised in it, and nobody said at signing. Ask the physician; "
                     "if one is stopped, press Stop on the chart. Close with the answer.")
    for o in sorted(body.orders, key=lambda o: scan_orders.lock_key(o.title, o.eye)):   # sorted: two signings (or an upload) at once lock the same tasks in the same order
        if wanted and o.kind != "referral" and letters.only_a_letter(o.title):   # the letter has its own task, or the physician took it off
            continue
        if sheets and paper_words.only_a_paper(o.title):      # so has a note for work, or the insurer's sheet
            continue
        soon = order_due(o.title, body.findings.plan_text, dos)
        kind = "order" if o.kind != "referral" else "clinical" if plan_lines.errand(o.title) else "referral"      # "Call her primary doctor": no report comes back
        # Ordered again while the first one is still open: that task stays, with its age (overlooked) and what the staff wrote, and a hold on it ends. A title
        # that names a time ("in 6 months") can be a second, later order, and one with a report filed is about to end: a new task.
        if not _NAMES_A_TIME.search(o.title) and conn.execute(
                "UPDATE tasks SET detail = concat_ws(E'\n', detail, 'Ordered again on ' || current_date || '.'), urgent = urgent OR %s, "
                "due_on = CASE WHEN %s THEN least(due_on, %s) WHEN due_on IS NOT NULL THEN least(due_on, current_date) END WHERE patient_id = %s AND kind = %s "
                "AND eye IS NOT DISTINCT FROM %s AND rtrim(lower(title), ' .') = rtrim(lower(%s), ' .') "
                "AND status = 'open' AND report_study_id IS NULL AND encounter_id IS DISTINCT FROM %s RETURNING 1",
                (soon is not None, soon is not None, soon, pid, kind, o.eye, o.title[:300], encounter_id)).fetchall():
            continue
        _task(conn, pid, encounter_id, kind, o.title, o.eye, "frontdesk" if o.kind == "referral" else "technician", due=soon, urgent=soon is not None)
    for a in going:
        letters.write(conn, pid, encounter_id, a)
    for a in printing:
        papers.write(conn, pid, encounter_id, a)
    reason = (body.findings.assessment_text or "follow-up")[:200]
    days = [dos + dt.timedelta(days=n) for n in return_days(body.follow_up, body.findings.plan_text)]   # from the visit, not a late signature
    for day in days:   # "back tomorrow, then in 4 weeks", "1 week for pressure, 6 months for a dilated exam": each is a visit of its own
        # the recall itself is the front desk's work item (GET /recalls) until it is booked, completed or closed
        conn.execute("INSERT INTO recalls (clinic_id, patient_id, encounter_id, due_on, reason) "
                     "VALUES (current_clinic(), %s, %s, %s, %s)", (pid, encounter_id, day, reason))
    due = days[0] if days else None
    if not due:
        _task(conn, pid, encounter_id, "follow-up", "No return interval in the signed plan", None, "frontdesk",
              detail="The signed note names no follow-up interval. Check the plan text; if a return visit is expected, "
                     "book it, otherwise close with 'none needed per plan'.")

    b = body.billing
    lines = [b.visit_code] + b.procedures + b.diagnostics
    auto = conn.execute("SELECT auto_submit_clean_claims FROM clinics WHERE clinic_id = current_clinic()").fetchone()
    cover = conn.execute("SELECT active, checked_at::date AS day FROM eligibility_checks WHERE patient_id = %s "
                         "ORDER BY checked_at DESC LIMIT 1", (pid,)).fetchone()
    insured = conn.execute("SELECT payer_key(insurance_payer_id) AS x FROM patients WHERE patient_id = %s", (pid,)).fetchone()["x"]
    # a diagnosis the physician picked or took off is theirs to say, and claim_warnings has checked that it exists: only services are asked about
    changed = {k: [x for x in v if not scribe.ICD.fullmatch(x)] for k, v in content["changed_from_draft"]["codes"].items() if k in ("added", "removed")}
    reasons = list(b.ncci_flags) + scribe.claim_warnings(b, dos) + scribe.postop_warning(b, body.findings.assessment_text) + \
        ([f"codes changed at signing from the reviewed draft (added {', '.join(changed['added']) or 'none'}; removed "
          f"{', '.join(changed['removed']) or 'none'}): ask the physician if they look wrong"]
         if changed["added"] or changed["removed"] else []) + \
        ([claims_mod.NO_INSURER] if not insured else
         [f"insurance was not active when checked on {cover['day']}: update it before sending, or the payer may refuse"]
         if cover and cover["active"] is False else []) + \
        ([] if auto["auto_submit_clean_claims"] else ["clinic policy: every claim reviewed"])
    # the clinic's prices, the injected drug as its own line, and what the biller must answer first (charges.py)
    charges.steady(conn)
    bill = charges.settle(conn, {"encounter_id": encounter_id, "frequency_code": "1", "cpt_codes": [c.model_dump() for c in lines], "drugs_unbilled": []}, dos)
    ask = charges.open_questions(bill)
    claim = conn.execute(
        "INSERT INTO billing_claims (clinic_id, encounter_id, cpt_codes, icd10_codes, modifiers, total_charges, to_do, "
        "clearinghouse_status, review_reasons, environment, coding_version, prior_auth_number) VALUES (current_clinic(), %s, %s, %s, "
        "%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (encounter_id) WHERE superseded_at IS NULL DO NOTHING RETURNING *",
        (encounter_id, Jsonb(bill["cpt_codes"]), Jsonb([d.model_dump() for d in b.icd10_codes]),
         Jsonb(bill["modifiers"]), bill["total_charges"], Jsonb(bill["to_do"]),
         "review" if reasons or ask else "pending", Jsonb(reasons), clearinghouse.environment(), coding.label(res),
         claims_mod.auth_on_file(conn, pid, dos, [c.model_dump() for c in lines]))).fetchone()
    if not claim:
        raise HTTPException(409, "this visit already has a claim")
    charges.ask_admin(conn, bill["to_do"])
    if reasons or ask:
        _task(conn, pid, encounter_id, "claim-review", "Review claim: " + "; ".join([*reasons, *([ask] if ask else [])]), None, "biller",
              detail="Approve on the Claims page if the codes look right, or correct them there: the physician is asked about any "
                     "code they did not sign.")
    t = body.telemetry
    conn.execute("UPDATE encounters SET status = 'signed', signed_at = now(), signed_by = %s, physician_seconds = %s, "
                 "edits = %s, uncertain_count = %s, telemetry = %s WHERE encounter_id = %s",
                 (user["sub"], t and t.active_seconds, t and t.edits, len(rv["accepted"]),
                  Jsonb({**(t.model_dump() if t else {}), "server_structuring_ms": draft["content"].get("structuring_ms"),
                         "corrections": len(r["corrections"])}), encounter_id))
    background.add_task(summary.look, user["clinic"], user["sub"], pid, signed=encounter_id)
    audit.event(conn, "SIGN", "encounters", encounter_id, {"note_version": version, "acknowledged": len(content["acknowledged"]),
                                                          "corrections": len(r["corrections"])})
    if not (reasons or ask):
        background.add_task(worker.enqueue, user["clinic"], claim["claim_id"])
    return {"status": "signed", "note_version": version, "claim": claim, "ncci_flags": b.ncci_flags,
            "claim_review": [*reasons, *([ask] if ask else [])], "recall_due": due, "recalls_due": days, "recalls_fulfilled": [str(x) for x in fulfilled],
            "corrections": r["corrections"]}


def _task(conn, pid, eid, kind, title, eye, role, due=None, detail=None, urgent=False):
    """Every outstanding item: an owner role, a status, a timestamp, an explanation and a way to close it."""
    return conn.execute("INSERT INTO tasks (clinic_id, patient_id, encounter_id, kind, title, eye, role, due_on, detail, urgent) "
                        "VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING task_id",
                        (pid, eid, kind, title[:300], eye, role, due, detail, urgent)).fetchone()["task_id"]


class AmendIn(BaseModel):
    text: str = Field(min_length=1, max_length=5000)


class CancelIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: required_text(3, 300)
    seen: list[str] = Field([], max_length=20)   # what the screen told the physician the visit already holds


@app.post("/encounters/{encounter_id}/cancel")
def cancel_encounter(encounter_id: UUID, body: CancelIn, background: BackgroundTasks, user=Depends(auth.require_role("provider")), conn=conn_for):
    """A visit opened by mistake (wrong patient, duplicate, nobody seen): off every list, kept in the chart with the reason.
    Final. If it already holds anything, 409 `has_content` names it and nothing changes until the physician has seen that
    list (`seen`), so what someone else entered meanwhile is never cancelled unseen. Images stay with the patient, filed
    without a visit; a running recording must be stopped first (both in migration 019). Another physician may do it only
    for one who can no longer sign; signing in their place is never possible."""
    e = _own_open_encounter(conn, encounter_id, user, or_gone=True)   # locks the row: nothing can be added from here
    audit.read(conn, "patients", [e], "patient_id")
    has = [r["what"] for r in conn.execute(
        "SELECT 'measurements' AS what WHERE EXISTS (SELECT 1 FROM clinical_findings WHERE encounter_id = %(e)s) "
        "UNION ALL SELECT 'a draft note' WHERE EXISTS (SELECT 1 FROM notes WHERE encounter_id = %(e)s AND kind <> 'moved') "
        "UNION ALL SELECT 'a glasses or contact lens prescription' WHERE EXISTS (SELECT 1 FROM prescriptions WHERE encounter_id = %(e)s) "
        "UNION ALL SELECT 'an imaging order' WHERE EXISTS (SELECT 1 FROM imaging_studies WHERE encounter_id = %(e)s) "
        "UNION ALL SELECT 'images' WHERE EXISTS (SELECT 1 FROM imaging_instances JOIN imaging_studies USING (study_id) "
        "  WHERE encounter_id = %(e)s AND status IN ('uploading', 'stored')) "
        "UNION ALL SELECT 'a recorded conversation' WHERE EXISTS (SELECT 1 FROM ambient_sessions WHERE encounter_id = %(e)s "
        "  AND state = 'stopped')", {"e": encounter_id}).fetchall()]
    if spoken_words.stored(conn, encounter_id)["words"]:
        has.append("dictated words")
    if kept := len(assistant_kept.reminders(conn, encounter_id)):
        has.append("a reminder" if kept == 1 else f"{kept} reminders")
    if set(has) - set(body.seen):
        raise HTTPException(409, {"code": "has_content", "has": has, "message": f"This visit already has {', '.join(has)}."})
    conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (e["patient_id"],))      # a doctor may be answering this patient's call at this moment
    conn.execute("UPDATE encounters SET status = 'cancelled', cancelled_at = now(), cancelled_by = %s, cancel_reason = %s "
                 "WHERE encounter_id = %s", (user["sub"], body.reason, encounter_id))
    next_time.visit_cancelled(conn, encounter_id)
    # The booking it came from is open again: the front desk checks the patient in anew, or says what became of it.
    back = conn.execute("UPDATE appointments SET status = 'scheduled', encounter_id = NULL WHERE encounter_id = %s "
                        "AND status = 'checked-in' RETURNING appointment_id", (encounter_id,)).fetchall()
    calls.booking_over(conn, user, {"patient_id": e["patient_id"], "appointment_id": None, "starts_at": e["date_of_service"]}, f"The visit of {e['date_of_service']:%b} {e['date_of_service'].day} was cancelled: {body.reason}")
    background.add_task(summary.look, user["clinic"], user["sub"], e["patient_id"])
    return {"status": "cancelled", "appointment_reopened": bool(back)}


@app.post("/encounters/{encounter_id}/amend", status_code=201)
def amend(encounter_id: UUID, body: AmendIn, background: BackgroundTasks, user=Depends(auth.require_role("provider")), conn=conn_for):
    """A signed note is never edited: a correction is added as a new, dated version by its provider."""
    e = conn.execute("SELECT provider_id, status FROM encounters WHERE encounter_id = %s FOR NO KEY UPDATE", (encounter_id,)).fetchone()      # one correction after the other (glasses_routes.py too)
    if not e:
        raise HTTPException(404, "encounter not found")
    if e["status"] not in ("signed", "billed") or str(e["provider_id"]) != user["sub"]:
        raise HTTPException(409, "only the signing provider can amend a signed note")
    n = _amendment(conn, user, encounter_id, {"text": body.text})
    letters.note_corrected(conn, encounter_id, body.text)
    papers.note_corrected(conn, encounter_id, body.text)
    pid = conn.execute("SELECT patient_id FROM encounters WHERE encounter_id = %s", (encounter_id,)).fetchone()["patient_id"]
    background.add_task(summary.look, user["clinic"], user["sub"], pid, [encounter_id], corrected=True)
    if charges.amended(conn, encounter_id, body.text):
        _task(conn, pid, encounter_id, "claim-review", "The physician added to a note whose claim bills a drug", None, "biller",
              detail=f"Added to the signed note: \u201c{body.text[:300]}\u201d. If the clinic did not pay for the drug, or less was given, correct the claim or take it back.")
    return n


def _amendment(conn, user, encounter_id, content):
    return conn.execute(
        "INSERT INTO notes (clinic_id, encounter_id, version, kind, content, created_by) SELECT current_clinic(), %s, "
        "coalesce(max(version), 0) + 1, 'amendment', %s, %s FROM notes WHERE encounter_id = %s RETURNING *",
        (encounter_id, Jsonb(content), user["sub"], encounter_id)).fetchone()


# ---------- work queues ----------

@app.get("/tasks")
def list_tasks(role: str | None = None, status: Literal["open", "done", "cancelled"] = "open",
               user=Depends(auth.current_user), conn=conn_for):
    """The caller's own queue. The role comes from the signed-in identity; only an admin may look at
    another role's queue (e.g. to rebalance work)."""
    if role and role != user["role"] and user["role"] != "admin":
        raise HTTPException(403, "you can only see your own role's queue")
    rows = conn.execute("SELECT t.*, p.first_name, p.last_name, p.language, p.needs_interpreter, (SELECT letter_id FROM letters l WHERE l.task_id = t.task_id) AS letter_id, (SELECT paper_id FROM papers x WHERE x.task_id = t.task_id) AS paper_id FROM tasks t LEFT JOIN patients p USING (patient_id, clinic_id) "
                        "WHERE t.role = %s AND t.status = %s ORDER BY t.urgent DESC, coalesce(t.due_on, t.created_at::date), t.created_at",
                        (role or user["role"], status)).fetchall()
    audit.read(conn, "patients", [r for r in rows if r["patient_id"]], "patient_id")
    calls.wait(conn, rows)
    return audit.read(conn, "tasks", rows, "task_id")


_N = r"(\d{1,2}|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
_WITHIN = re.compile(rf"\bwithin (?:the next )?{_N}(?: ?(?:-|to|or) ?{_N})?[ -]?(day|week)s?\b|\bthis (week)\b|\bby (?:mon|tues|wednes|thurs|fri|satur|sun)(day)\b", re.IGNORECASE)
# The whole title is one order for one later time: no comma, no return visit, nothing after the time. Anything else could be a symptom or a history.
_LATER_ORDER = re.compile(rf"^(?!.*\b(?:return|rtc|see me|back|follow|last|past|none|not?|since|worse)\b)[^,;:.]* in {_N}(?: ?(?:-|to|or) ?{_N})?[ -]?(day|week|wk|month|mo|year|yr)s?\.?$", re.IGNORECASE)
_NAMES_A_TIME = re.compile(r"\b(?:in|after|before|at|next|every|each|within|by|on|until|when|if|then|again|repeat|days?|weeks?|months?|years?|today|tomorrow|q ?\d+ ?\w*|\d+ ?(?:d|w|m|y)|(?:\d+ ?)?(?:mo|wk|yr)s?|annual(?:ly)?|yearly|monthly|weekly|daily|pre|post|preop|postop|prior|following|later)\b", re.IGNORECASE)
_UNIT_DAYS = {"day": 1, "week": 7, "wk": 7, "month": 30, "mo": 30, "year": 365, "yr": 365}


def overlooked_after(t: dict) -> int:
    """Days after the due date (without one: after signing) from which silence about a task is news. 14 unless the task says otherwise,
    so an unclear title is asked about early, never late. Guesses to be tuned with a clinic. lib/demo.ts has the same rules."""
    if t["urgent"] or t["kind"] == "call":   # the doctor answered a call: the patient hears it the same day
        return 0
    if t["kind"] in ("rx", "clinical"):   # drops not called in; an allergy to confirm before dispensing
        return 2
    if t["due_on"]:
        return 14
    num = lambda x: int(x) if x.isdigit() else 1 if x.lower() in ("a", "an") else int(scribe_review.WORDNUM[x.lower()])
    if m := _WITHIN.search(t["title"]):
        return min(14, num(m[2] or m[1]) * _UNIT_DAYS[m[3].lower()] if m[1] else 7)
    if m := _LATER_ORDER.match(t["title"]):   # "Repeat OCT in 6 months": then, and up to 2 weeks more; a referral has to be sent before that
        days = num(m[2] or m[1]) * _UNIT_DAYS[m[3].lower()]
        return min(days + min(14, days), 14 if t["kind"] == "referral" else 9999)
    return 14


# The last day an ordered return visit (recall r, ordered in visit e) can wait: a quarter of its interval past the due date, at most 30 days.
LATE_AFTER = "r.due_on + least(30, greatest(0, r.due_on - e.date_of_service) / 4)"
# Both days for the return visit that appointment a was booked for; NULL for any other appointment.
RETURN_OF = ", ".join(f"(SELECT {x} FROM recalls r JOIN encounters e USING (encounter_id, clinic_id) WHERE r.recall_id = a.recall_id AND r.status = 'scheduled') AS {name}"
                      for x, name in (("r.due_on", "due_on"), (LATE_AFTER, "late_after")))
# The visit that ordered recall r gave an injection into the eye. For the doctors' question "who missed their injection"; the front desk's chart has no treatments, so neither have its lists.
INJECTED = "EXISTS (SELECT 1 FROM treatments t WHERE t.encounter_id = r.encounter_id AND t.code = '67028' AND t.removed_at IS NULL)"


# The visit e that the doctor began on the day of booking a without the front desk's check-in, which would join the two (check_in).
SEEN_WITHOUT_DESK = ("e.patient_id = a.patient_id AND e.provider_id = a.provider_id AND e.date_of_service = a.starts_at::date AND "
                     "(e.status IN ('queued', 'in-progress') OR (e.status IN ('signed', 'billed') AND e.signed_at > a.created_at)) "
                     "AND NOT EXISTS (SELECT 1 FROM appointments x WHERE x.encounter_id = e.encounter_id)")


def _not_for_the_desk(user, rows: list[dict]) -> None:
    if user["role"] not in CLINICAL:
        for r in rows:
            r.pop("injected")


# An appointment of recall r still to come, or a visit that began and is not signed (that one is on GET /encounters/unsigned).
BOOKED = ("EXISTS (SELECT 1 FROM appointments a LEFT JOIN encounters v ON v.encounter_id = a.encounter_id WHERE a.recall_id = r.recall_id AND "
          "(a.status = 'checked-in' AND v.status IN ('queued', 'in-progress') OR a.status = 'scheduled' AND a.starts_at::date >= current_date))")
# The visit after the one that ordered task t is still to come: the patient has not been back, and the nearest return that visit ordered is booked or
# can still be booked in time. Without such a return, or once it was closed without a visit, nothing says when the next visit is: asked about like any other.
VISIT_AHEAD = (f"(NOT EXISTS (SELECT 1 FROM encounters e JOIN encounters o ON o.encounter_id = t.encounter_id WHERE e.patient_id = t.patient_id AND e.date_of_service > o.date_of_service "
               f"AND e.date_of_service < current_date AND e.status <> 'cancelled' AND NOT {PATIENT_LEFT}) AND coalesce((SELECT r.status <> 'closed' AND (r.status = 'scheduled' AND {BOOKED} OR {LATE_AFTER} >= current_date) "
               "FROM recalls r JOIN encounters e USING (encounter_id, clinic_id) WHERE r.encounter_id = t.encounter_id AND r.status <> 'done' ORDER BY r.due_on LIMIT 1), false))")


@app.get("/tasks/overlooked", dependencies=[Depends(auth.require_role("provider"))])
def overlooked(conn=conn_for):
    """What the staff still have open past its time. Physicians hear of an order, referral or prescription that is put on hold or not
    done (task_done), but nothing would tell them that nobody touched it. Derived, no task rows: an item leaves the list as soon as the
    staff close it or choose a new date. The return visits a signed plan ordered are on it too (kind 'recall') once nobody booked them for
    a quarter of the interval past the due date (at most 30 days); one wanted within 3 days counts as urgent, like an order. An order "at next
    visit" is late once that visit has passed, or once nobody can be sure that it will come (VISIT_AHEAD)."""
    today = db.today(conn)
    rows = [t for t in conn.execute(
        "SELECT t.task_id, t.patient_id, t.kind, t.title, t.eye, t.role, t.urgent, t.due_on, t.created_at, t.detail, p.first_name, p.last_name, p.language, p.needs_interpreter, "
        f"coalesce(t.due_on, t.created_at::date) AS since, CASE WHEN t.kind = 'order' AND NOT t.urgent AND t.due_on IS NULL THEN {VISIT_AHEAD} END AS visit_ahead FROM tasks t JOIN patients p USING (patient_id, clinic_id) "
        "WHERE t.status = 'open' AND t.role <> 'provider' AND t.kind IN ('order', 'referral', 'rx', 'clinical', 'letter', 'call') AND coalesce(t.due_on, t.created_at::date) < current_date "
        "ORDER BY t.urgent DESC, since, t.created_at").fetchall() if (today - t["since"]).days > overlooked_after(t)
        and not (t.pop("visit_ahead") and scan_orders.at_next_visit(t["title"]))]
    # An appointment the patient has for something else does not count, but the physician sees its date.
    recalls = conn.execute(
        "SELECT r.recall_id, r.patient_id, 'recall' AS kind, 'Return visit not booked: ' || coalesce(r.reason, 'follow-up') AS title, NULL AS eye, "
        "'frontdesk' AS role, r.due_on - e.date_of_service <= 3 AS urgent, r.due_on, r.created_at, concat_ws(' · ', p.phone, "
        "(SELECT 'has an appointment on ' || min(a.starts_at)::date || ', not booked for this' FROM appointments a WHERE a.patient_id = r.patient_id "
        "AND a.status = 'scheduled' AND a.starts_at::date >= current_date HAVING count(*) > 0)) AS detail, p.first_name, p.last_name, p.language, p.needs_interpreter, "
        "r.due_on AS since FROM recalls r JOIN encounters e USING (encounter_id, clinic_id) JOIN patients p ON p.patient_id = r.patient_id "
        f"WHERE {LATE_AFTER} < current_date "
        f"AND (r.status = 'due' OR r.status = 'scheduled' AND NOT {BOOKED})").fetchall()
    audit.read(conn, "patients", rows + recalls, "patient_id")
    audit.read(conn, "recalls", recalls, "recall_id")
    audit.read(conn, "tasks", rows, "task_id")
    return sorted(rows + recalls, key=lambda t: (not t["urgent"], t["since"], t["created_at"]))


WAIT_DAYS, URGENT_WAIT_DAYS = 180, 7   # tasks/page.tsx and demo.ts have the same limits
LONG_WAIT_DAYS = 90   # open this long and put off again: a physician hears of it


class TaskDone(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resolution: required_text(2, 500)
    outcome: Literal["done", "waiting", "not-done"] = "done"
    check_on: dt.date | None = None     # waiting only: when somebody must look again
    result_to_read: bool = True         # an order that is done: False = nothing a physician still has to read


@app.post("/tasks/{task_id}/done")
def task_done(task_id: UUID, body: TaskDone, background: BackgroundTasks, user=Depends(auth.current_user), conn=conn_for):
    """Say what happened to a task. done / not-done close it (who, when and what stay on file); waiting (sent, booked, no
    answer yet) keeps it open with the note and a date to look again. An order, referral or prescription that was not
    done goes back to the physicians, and so does a clinical question (an overridden alert): nobody else would tell them.
    A referral is done when its report is back, not when it was sent: a physician then gets the task to read it, unless the
    report itself was filed (/tasks/{id}/report), which is on their unread list until it is read.
    An order that is done has a result (blood test, MRI, scan), so a physician gets the task to read it too, urgent if the order was,
    unless its report was filed or the person closing it says there is nothing left to read (`result_to_read`; kept on file).
    They are also told when something urgent is put on hold, or something is put off again after LONG_WAIT_DAYS."""
    if (body.outcome == "waiting") != (body.check_on is not None):
        raise HTTPException(422, "check_on goes with outcome 'waiting', and only with it")
    # a day of slack: the clinic's today can be the server's yesterday; the limit stops a mistyped year hiding it for good
    if body.check_on and not -1 <= (body.check_on - db.today(conn)).days <= WAIT_DAYS:
        raise HTTPException(422, f"check_on must be from today to {WAIT_DAYS} days ahead")
    said = " ".join(body.resolution.split())   # one line, so a note cannot look like somebody else's dated entry
    if not body.result_to_read:
        if body.outcome != "done":
            raise HTTPException(422, "result_to_read goes with outcome 'done'")
        said += " (closed as: no result left to read)"
    mine = "WHERE task_id = %s AND status = 'open' AND (role = %s OR %s = 'admin') RETURNING *"
    key = (task_id, user["role"], user["role"])
    # the study before the task, as removing a page does: a report cannot disappear while its referral is being closed
    conn.execute("SELECT 1 FROM imaging_studies WHERE study_id = (SELECT report_study_id FROM tasks WHERE task_id = %s) FOR SHARE", (task_id,))
    # a call or a refill: the chart first, as a doctor's answer, a cancelled booking and /sign do
    conn.execute("SELECT 1 FROM patients WHERE patient_id = (SELECT patient_id FROM tasks WHERE task_id = %s AND (call_id IS NOT NULL OR refill_of IS NOT NULL)) FOR NO KEY UPDATE", (task_id,))
    if body.outcome == "waiting":
        t = conn.execute("UPDATE tasks SET due_on = %s, detail = concat_ws(E'\n', detail, concat(current_date, ' ', (SELECT "
                         "full_name FROM users WHERE user_id = %s), ': ', %s::text)) " + mine,
                         (body.check_on, user["sub"], said, *key)).fetchone()
    else:
        t = conn.execute("UPDATE tasks SET status = %s, done_at = now(), done_by = %s, resolution = %s " + mine,
                         ("done" if body.outcome == "done" else "cancelled", user["sub"], said, *key)).fetchone()
    if not t and body.outcome == "done" and (late := calls.sent_after_all(conn, user, task_id, said)):
        return late
    if not t:
        raise HTTPException(409, calls.changed(conn, task_id) or "task not found, not yours, or already done")
    if body.outcome == "done" and treatments_mod.drug_unknown(conn, t):
        raise HTTPException(409, "add the drug on the patient's chart, under Treatments: that closes this task")
    if body.outcome == "done" and t["kind"] == "letter":
        raise HTTPException(409, "open the letter or note, print it and say how it went: that closes this task")
    if body.outcome == "done":
        calls.told(conn, user, t)
        t = calls.called_in(conn, t)
    if body.outcome != "waiting":
        med_list.pharmacy_heard(conn, t)
    if body.outcome == "not-done":
        calls.not_reached(conn, user, t, said)      # the doctors see the call again
    if not body.result_to_read and t["kind"] != "order":
        raise HTTPException(422, "result_to_read is for orders")   # rolls the closing back
    waiting = body.outcome == "waiting"
    if waiting and t["urgent"] and (body.check_on - db.today(conn)).days > URGENT_WAIT_DAYS:
        raise HTTPException(422, f"this is urgent: look again within {URGENT_WAIT_DAYS} days")   # rolls the update back
    if waiting:
        calls.held(conn, t, body.check_on)
    # an earlier "Still waiting" is out of date now: only the latest news stays in the physicians' queue
    conn.execute("UPDATE tasks SET status = 'done', done_at = now(), done_by = %s, resolution = %s WHERE status = 'open' AND role = 'provider' "
                 "AND kind = 'clinical' AND title = %s AND patient_id = %s AND encounter_id IS NOT DISTINCT FROM %s AND eye IS NOT DISTINCT FROM %s",
                 (user["sub"], f"out of date: {'put on hold again' if waiting else 'the task was closed'}", f"Still waiting: {t['title']}"[:300],   # as _task cuts it
                  t["patient_id"], t["encounter_id"], t["eye"]))
    long = waiting and dt.datetime.now(dt.timezone.utc) - t["created_at"] > dt.timedelta(days=LONG_WAIT_DAYS)
    held = (waiting and t["urgent"] or long) and t["kind"] in ("referral", "order", "rx", "clinical", "letter")
    title = "Still waiting" if held else ({"done": "Read the report", "not-done": "No report"} if t["kind"] == "referral" else
             {"done": "Read the result" if body.result_to_read else None, "not-done": "Not done"} if t["kind"] == "order" else
             {"not-done": "Not done"} if t["kind"] in ("rx", "clinical", "letter") or t["kind"] == "call" and not t["call_id"] else {}).get(body.outcome)
    if not waiting and t["kind"] == "clinical" and "Medication list:" in t["title"]:
        background.add_task(summary.look, user["clinic"], user["sub"], t["patient_id"], [t["encounter_id"]] if t["encounter_id"] else ())   # a printed page says "ask us"
    if body.outcome == "not-done" and t["kind"] == "letter":
        background.add_task(papers.look, user["clinic"], user["sub"], t["patient_id"], True)      # no new paper for what the physician corrected; is the name on the old one still right?
    if t["report_study_id"]:
        imaging.sweep(conn)   # an upload cut off long ago must not hold the referral open for good
    pages = {r["status"] for r in conn.execute("SELECT status FROM imaging_instances WHERE study_id = %s", (t["report_study_id"],)).fetchall()}
    if body.outcome == "done" and "uploading" in pages:
        raise HTTPException(409, imaging.STILL_STORING)   # rolls the closing back
    filed = body.outcome == "done" and "stored" in pages
    if filed and not body.result_to_read:
        raise HTTPException(409, "a report is filed with this order, and a physician still has to read it")
    if title and t["role"] != "provider" and not filed:
        who = conn.execute("SELECT (SELECT full_name FROM users WHERE user_id = %s) AS closer, (SELECT u.full_name FROM encounters "
                           "e JOIN users u ON u.user_id = e.provider_id WHERE e.encounter_id = %s) AS physician",
                           (user["sub"], t["encounter_id"])).fetchone()
        _task(conn, t["patient_id"], t["encounter_id"], "clinical", f"{title}: {plan_lines.RESULT.sub('', t['title']) if title == 'Read the result' else t['title']}", t["eye"], "provider",
              detail=f"{said} ({f'put on hold until {body.check_on}' if waiting else 'closed'} by {who['closer']}" + (f"; visit of {who['physician']}" if who["physician"] else "") +
                     ")\nDecide whether the patient needs something else." + (f"\nThe patient does not know yet: {t['detail'].split(chr(10) + 'Number:')[0]}" if t["news"] else "") + (f"\n{t['detail']}" if t["title"] == told_meds.TASK else ""), urgent=t["urgent"])
    return t


class ApproveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    state: str | None = Field(None, max_length=40)       # the claim as it was shown (charges.state)


@app.post("/claims/{claim_id}/approve", dependencies=[Depends(auth.require_role("biller", "admin"))])
def approve_claim(claim_id: UUID, background: BackgroundTasks, body: ApproveIn = ApproveIn(), user=Depends(auth.current_user), conn=conn_for):
    """Biller clears a claim from the review queue; it then goes to the clearinghouse like a clean one. A corrected
    claim with codes the physician never signed waits until they confirm them in an amendment (claims.py)."""
    seen = conn.execute("SELECT * FROM billing_claims WHERE claim_id = %s", (claim_id,)).fetchone()
    if body.state and body.state != charges.state(seen):
        raise HTTPException(409, charges.CHANGED)
    fresh = charges.refresh(conn, claim_id)
    if fresh and any(fresh[k] != seen[k] for k in ("cpt_codes", "to_do", "drugs_unbilled", "total_charges")):
        # returned, not raised: the claim keeps what it was just brought up to date with, so that the next look shows it
        return JSONResponse({"detail": charges.open_questions(fresh) or f"{charges.CHANGED}. It is ${fresh['total_charges']:.2f} now"}, status_code=409)
    c = conn.execute("SELECT * FROM billing_claims WHERE claim_id = %s FOR UPDATE", (claim_id,)).fetchone()
    if c and conn.execute("SELECT claim_outdated(b) AS x FROM billing_claims b WHERE claim_id = %s", (claim_id,)).fetchone()["x"]:
        raise HTTPException(409, "the payer has meanwhile decided the claim this one replaces: correct this claim, so that it "
                                 "goes out as a replacement with the payer's number and not as a second claim, or close it if nothing more is due")
    now = c and claims_mod.insurer_unasked(conn, c)
    if now:
        raise HTTPException(409, f"this claim is addressed to {c['payer_id']}, but the patient's insurer is now {now}: correct it again and choose which one it goes to")
    if c and claims_mod.no_insurer(conn, c):
        raise HTTPException(409, claims_mod.NO_INSURER_VOID if c["frequency_code"] == "8" else claims_mod.NO_INSURER)
    if c and (wrong := claims_mod.anothers_authorization(conn, c)):
        raise HTTPException(409, wrong)
    waiting = claims_mod.unsigned_codes(conn, c) if c else []
    if waiting:
        raise HTTPException(409, f"waiting for the physician: {', '.join(waiting)} goes beyond what they signed or "
                                 "confirmed; the claim can go once they confirm it, or correct the claim again without it")
    if fresh and (ask := charges.open_questions(fresh)):
        raise HTTPException(409, ask)
    c = conn.execute("UPDATE billing_claims SET clearinghouse_status = 'pending', approved_by = %s, "
                     "next_attempt_at = now() WHERE claim_id = %s AND clearinghouse_status = 'review' AND superseded_at IS NULL "
                     "AND closed_at IS NULL RETURNING *", (user["sub"], claim_id)).fetchone()
    if not c:
        raise HTTPException(409, "claim not found or not waiting for review")
    # sending a void settles nothing about a second payment
    claims_mod.close_tasks(conn, user, c["encounter_id"], "claim approved by biller", keep=claims_mod.LATE_ANSWER if c["frequency_code"] == "8" else ())
    audit.event(conn, "APPROVE", "billing_claims", claim_id, {"reasons": len(c["review_reasons"] or [])})
    background.add_task(worker.enqueue, user["clinic"], claim_id)
    return c


TELEMETRY_KEYS = ("active_seconds", "dictation_seconds", "review_seconds", "idle_seconds", "background_seconds", "open_to_context_ms",
                  "dictation_start_ms", "partial_latency_ms", "final_transcript_ms", "structuring_ms", "edits",
                  "manual_entries")


@app.get("/reports/metrics")
def metrics(days: int = Query(30, ge=1, le=3660), user=Depends(auth.require_role("admin")), conn=conn_for):
    """What the product promises, measured: physician time per signed visit, automation, claims. Counts only.
    Times come from the browser (active input time, not wall clock) and the server; visits signed without
    telemetry are counted but not timed."""
    audit.event(conn, "ADMIN", "reports", "metrics", {"days": days})
    v = conn.execute(
        "SELECT count(*) AS signed, percentile_cont(0.5) WITHIN GROUP (ORDER BY physician_seconds) AS median_seconds, "
        "avg((physician_seconds < 60)::int) AS share_under_60s, avg(edits) AS mean_edits, "
        "avg((uncertain_count > 0)::int) AS share_with_review_items, count(physician_seconds) AS timed "
        "FROM encounters WHERE signed_at > now() - make_interval(days => %s)", (days,)).fetchone()
    med = sql.SQL(", ").join(sql.SQL("percentile_cont(0.5) WITHIN GROUP (ORDER BY (telemetry->>{k})::float) AS {n}")
                             .format(k=sql.Literal(k), n=sql.Identifier(k)) for k in TELEMETRY_KEYS)
    tele = conn.execute(sql.SQL("SELECT {} FROM encounters WHERE telemetry IS NOT NULL AND signed_at > now() - "
                                "make_interval(days => %s)").format(med), (days,)).fetchone()
    c = conn.execute("SELECT CASE WHEN closed_at IS NOT NULL AND clearinghouse_status <> 'paid' THEN 'closed' WHEN clearinghouse_status = 'paid' AND frequency_code = '8' THEN 'taken back' ELSE clearinghouse_status END AS status, count(*) AS n FROM billing_claims "
                     "WHERE superseded_at IS NULL AND created_at > now() - make_interval(days => %s) GROUP BY 1 ORDER BY 1", (days,)).fetchall()
    auto = conn.execute("SELECT avg((approved_by IS NULL AND review_reasons = '[]' AND clearinghouse_status <> 'review')::int) AS share FROM billing_claims "
                        "WHERE superseded_at IS NULL AND created_at > now() - make_interval(days => %s)", (days,)).fetchone()
    reuse = conn.execute("SELECT avg((iop_od IS NOT NULL OR va_sc_od IS NOT NULL)::int) AS share FROM clinical_findings f "
                         "JOIN encounters e USING (encounter_id, clinic_id) WHERE e.signed_at > now() - make_interval(days => %s)",
                         (days,)).fetchone()
    return {"days": days, "visits": v, "telemetry_medians": tele, "source": "browser-measured per visit",
            "claims_by_status": c, "claims_without_manual_touch": auto["share"],
            "visits_with_technician_data": reuse["share"]}


# ---------- audit ----------

@app.get("/audit", dependencies=[Depends(auth.require_role("admin"))])
def audit_log(limit: int = Query(200, ge=1, le=1000), conn=conn_for):
    audit.event(conn, "ADMIN", "audit_logs", "list", {"limit": limit})   # who looked at the audit trail
    return conn.execute("SELECT * FROM audit_logs ORDER BY log_id DESC LIMIT %s",
                        (min(limit, 1000),)).fetchall()


@app.get("/patients/{patient_id}/access", dependencies=[Depends(auth.require_role("admin"))])
def chart_access(patient_id: UUID, days: int = Query(90, ge=1, le=3650), conn=conn_for):
    """Who opened or changed this patient's chart (a patient asks, or something looks wrong). Looking is logged too."""
    if not conn.execute("SELECT 1 FROM patients WHERE patient_id = %s", (patient_id,)).fetchone():
        raise HTTPException(404, "patient not found")
    rows = audit.chart_access(conn, patient_id, days)
    audit.event(conn, "ADMIN", "audit_logs", patient_id, {"report": "chart access", "days": days})
    return rows


# A claim a person must act on: decide, fix, ask the payer, or find out why it was not sent for a day (worker down?).
CLAIM_STUCK = "(b.clearinghouse_status IN ('pending', 'queued', 'submitting') AND b.next_attempt_at < now() - interval '1 day')"
CLAIM_ATTENTION = f"(b.closed_at IS NULL AND (b.clearinghouse_status IN ('review', 'rejected', 'error', 'denied') OR claim_overdue(b) OR {CLAIM_STUCK}))"


@app.get("/claims/count", dependencies=[Depends(auth.require_role("biller", "admin"))])
def claims_count(conn=conn_for):
    """The sidebar's number, asked for every 20 s: no patient data, so not one audited read per claim."""
    return conn.execute(f"SELECT (SELECT count(*) FROM billing_claims b WHERE superseded_at IS NULL AND {CLAIM_ATTENTION}) + (SELECT count(*) FROM second_claims s WHERE {second.ATTENTION}) AS attention").fetchone()


@app.get("/claims", dependencies=[Depends(auth.require_role("biller", "admin", "provider"))])
def claims(user=Depends(auth.current_user), conn=conn_for):
    """Billing worklist: EVERY live claim that is not paid, however old (a closed one can be reopened only from here), and the 200 paid last (a replaced one is in its
    successor's history, GET /claims/{id})."""
    for r in conn.execute("SELECT claim_id FROM billing_claims WHERE clearinghouse_status = 'review' AND superseded_at IS NULL AND closed_at IS NULL "
                          "AND frequency_code <> '8' AND last_attempt_at IS NULL AND NOT cpt_codes->0 ? 'charge'").fetchall():
        charges.refresh(conn, r["claim_id"])                                   # one from before migration 041: priced once
    rows = conn.execute("SELECT b.claim_id, b.encounter_id, b.cpt_codes, b.total_charges, b.clearinghouse_status, "
                        "b.clearinghouse_ref, b.status_detail, b.submitted_at, b.paid_amount, "
                        "b.patient_responsibility, b.adjustment, b.denial_code, b.posted_at, b.review_reasons, b.ack_999, b.ack_277ca, "
                        "b.environment, b.coding_version, b.approved_by, "
                        "b.attempts, b.last_attempt_at, b.next_attempt_at, b.last_error, b.icd10_codes, b.to_do, b.drugs_unbilled, "
                        "b.replaces_claim_id, b.correction_reason, b.frequency_code, b.check_on, b.closed_at, b.closed_reason, (SELECT s.status FROM second_claims s WHERE s.claim_id = b.claim_id AND s.superseded_at IS NULL) AS second_status, CASE WHEN b.self_pay_amount IS NOT NULL AND self_pay_stands(b) THEN b.self_pay_amount END AS self_pay_amount, "
                        f"claim_overdue(b) AND b.closed_at IS NULL AS overdue, claim_late(b) AS late, {CLAIM_STUCK} AS stuck, {CLAIM_ATTENTION} AS attention, "
                        "e.date_of_service, e.provider_id, coalesce(u.full_name, 'the physician') AS provider_name, "
                        "p.first_name, p.last_name, payer_key(p.insurance_payer_id) IS NULL AS no_insurer FROM billing_claims b "
                        "JOIN encounters e USING (encounter_id, clinic_id) JOIN patients p USING (patient_id, clinic_id) "
                        "LEFT JOIN users u ON u.user_id = e.provider_id WHERE b.superseded_at IS NULL AND "
                        "(b.clearinghouse_status <> 'paid' OR b.claim_id IN (SELECT claim_id FROM billing_claims WHERE "
                        "clearinghouse_status = 'paid' AND superseded_at IS NULL ORDER BY posted_at DESC NULLS LAST LIMIT 200)) "
                        "ORDER BY b.created_at DESC").fetchall()
    for r in rows:
        r["waiting_for_confirmation"] = claims_mod.unsigned_codes(conn, r) if r["clearinghouse_status"] == "review" and not r["closed_at"] else []
        r["state"] = charges.state(r)
        r["can_answer"] = user["role"] == "provider" and bool(r["waiting_for_confirmation"]) and str(r["provider_id"]) == user["sub"]
    return audit.read(conn, "billing_claims", rows, "claim_id")



# ---------- phase 4: the rest of the patient's trip ----------
# schedule -> check-in (eligibility) -> visit (+ Rx, imaging) -> prior auth -> claim -> 835 payment/denial -> recall

def check_eligibility(conn, patient_id) -> dict:
    """270 out, 271 back (stub), stored so the front desk sees copay and coverage at check-in."""
    p = conn.execute("SELECT p.*, c.name AS clinic_name, c.npi AS clinic_npi FROM patients p "
                     "JOIN clinics c USING (clinic_id) WHERE patient_id = %s", (patient_id,)).fetchone()
    if not p:
        raise HTTPException(404, "patient not found")
    control = conn.execute("SELECT nextval('x12_control_seq')").fetchone()["nextval"]
    try:
        r = clearinghouse.get().eligibility(str(patient_id), x12.build_270(p, control), p["insurance_member_id"])
    except NotImplementedError as exc:
        raise HTTPException(501, str(exc))
    return conn.execute(
        "INSERT INTO eligibility_checks (clinic_id, patient_id, payer_id, member_id, active, plan_name, copay, "
        "deductible_remaining, detail) VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *",
        (patient_id, p["insurance_payer_id"], p["insurance_member_id"], r.active, r.plan_name, r.copay,
         r.deductible_remaining, r.detail)).fetchone()


@app.post("/patients/{patient_id}/eligibility", dependencies=[Depends(auth.require_role(*FRONT, "biller"))])
def eligibility(patient_id: UUID, conn=conn_for):
    return check_eligibility(conn, patient_id)


class AppointmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patient_id: UUID
    starts_at: dt.datetime
    provider_id: UUID | None = None
    reason: str | None = Field(None, max_length=200)
    eye_problem: bool = False         # the desk pressed "Eye problem: put it first" beside a reason without a known word
    call_task: UUID | None = None     # booked from this task ("Call the patient: come today"): the booking ends it


def _provider(conn, user, provider_id):
    pid = provider_id or (user["sub"] if user["role"] == "provider" else None)
    if not pid or not conn.execute("SELECT 1 FROM users WHERE user_id = %s AND role = 'provider' AND disabled_at IS NULL",
                                   (pid,)).fetchone():
        raise HTTPException(422, "provider_id must be a provider of this clinic")
    return pid


@app.post("/appointments", status_code=201)
def create_appointment(body: AppointmentIn, confirm_second: bool = False, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """Book. The patient already has a booking that day -> 409 naming it (confirm_second=true books another one)."""
    _patient_exists(conn, body.patient_id)   # another clinic's patient: 404 (was a foreign-key error, 500)
    if body.call_task:   # the chart first, as a doctor's answer does
        conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (body.patient_id,))
    if not confirm_second:
        same = conn.execute("SELECT a.appointment_id, a.starts_at, a.reason, u.full_name AS provider FROM appointments a "
                            "JOIN users u ON u.user_id = a.provider_id WHERE a.patient_id = %s AND a.status IN ('scheduled', 'checked-in') "
                            "AND a.starts_at::date = %s::timestamptz::date ORDER BY a.starts_at",
                            (body.patient_id, body.starts_at)).fetchall()
        if same:
            audit.read(conn, "appointments", same, "appointment_id")
            raise HTTPException(409, {"message": "This patient already has an appointment that day.", "already_booked": [
                {**r, "appointment_id": str(r["appointment_id"]), "starts_at": r["starts_at"].isoformat()} for r in same]})
    provider = _provider(conn, user, body.provider_id)
    said = hours.told(conn, body.starts_at, provider)
    a = conn.execute(
        "INSERT INTO appointments (clinic_id, patient_id, provider_id, starts_at, reason, closed_ok) "
        "VALUES (current_clinic(), %s, %s, %s, %s, %s) RETURNING *",
        (body.patient_id, provider, body.starts_at, body.reason, said["closed_ok"])).fetchone()
    late = bool(body.call_task) and calls.booked(conn, user, body.call_task, a)
    called = calls.from_booking(conn, user, a, body.eye_problem, body.call_task)   # "sudden loss of vision, Thursday 3 PM": a doctor sees it now
    return {**a, **said, "late": late, "called": called, "also_then": patients_mod.also_then(conn, a)}


class MoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    starts_at: dt.datetime
    provider_id: UUID | None = None   # None: stays with the same doctor


@app.post("/appointments/{appointment_id}/move")
def move_appointment(appointment_id: UUID, body: MoveIn, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """Another time for the same booking: its reason and the follow-up it was booked from stay with it. (Cancelling and
    booking again typed both a second time and left the follow-up on the to-book list.)"""
    conn.execute("SELECT 1 FROM patients WHERE patient_id = (SELECT patient_id FROM appointments WHERE appointment_id = %s) FOR NO KEY UPDATE", (appointment_id,))   # a doctor may be answering "the booking is fine"
    a = conn.execute("SELECT status, patient_id, appointment_id, starts_at, provider_id, starts_at::date < current_date AS past, %s::timestamptz::date < current_date AS to_past, "
                     "%s::timestamptz::date <> starts_at::date AS other_day FROM appointments WHERE appointment_id = %s FOR UPDATE",
                     (body.starts_at, body.starts_at, appointment_id)).fetchone()
    if not a:
        raise HTTPException(404, "appointment not found")
    if a["status"] != "scheduled":
        raise HTTPException(409, f"appointment is {a['status']}")
    if a["past"]:
        raise HTTPException(409, "that day is over: first say what became of the appointment (no-show or cancelled), then book the follow-up")
    if a["to_past"]:
        raise HTTPException(422, "choose today or a later day")
    provider = _provider(conn, user, body.provider_id or a["provider_id"])
    said = hours.told(conn, body.starts_at, provider)
    m = conn.execute("UPDATE appointments SET starts_at = %s, provider_id = %s, closed_ok = %s WHERE appointment_id = %s RETURNING *",
                     (body.starts_at, provider, said["closed_ok"], appointment_id)).fetchone()
    if a["other_day"] and m["recall_id"]:   # what the doctors were asked about the old day is over; is the new one too late?
        _late_booking_over(conn, user, m["recall_id"])
    if a["other_day"] and m["starts_at"] > a["starts_at"]:
        calls.booking_over(conn, user, a, f"The booking was moved from {calls._day(conn, a['starts_at'])} to {calls._day(conn, m['starts_at'])}. Is that soon enough?")
    return {**m, **said, "late": bool(a["other_day"]) and _booked_late(conn, user, m), "also_then": patients_mod.also_then(conn, m)}


@app.get("/appointments", dependencies=[Depends(auth.require_role(*FRONT))])
def list_appointments(day: dt.date | None = None, unresolved: bool = False, user=Depends(auth.current_user), conn=conn_for):
    """The day's schedule with each patient's latest insurance check (today's, if any). unresolved=true: instead, past
    appointments with no outcome: never checked in, or checked in but the visit never signed (`note_started`: the
    doctor has to finish it). 12 hours old, so no time zone calls today past."""
    rows = conn.execute(
        f"SELECT a.*, {RETURN_OF}, a.starts_at::date - current_date AS days_away, "   # the clinic's day, not the browser's
        "p.first_name, p.last_name, p.dob, p.language, p.needs_interpreter, (SELECT full_name FROM users u WHERE u.user_id = a.provider_id) AS provider, "
        f"EXISTS (SELECT 1 FROM recalls r WHERE r.recall_id = a.recall_id AND {INJECTED}) AS injected, "
        f"a.status = 'scheduled' AND EXISTS (SELECT 1 FROM encounters e WHERE {SEEN_WITHOUT_DESK}) AS visit_begun, "
        "el.active AS insurance_active, el.copay, payer_key(p.second_payer_id) AS second_payer, "
        "(SELECT balance FROM patient_balances b WHERE b.patient_id = a.patient_id) AS balance, "
        "e.status AS visit_status, EXISTS (SELECT 1 FROM notes n WHERE n.encounter_id = a.encounter_id AND n.kind <> 'moved') AS note_started "
        "FROM appointments a JOIN patients p USING (patient_id, clinic_id) "
        "LEFT JOIN encounters e ON e.encounter_id = a.encounter_id "
        "LEFT JOIN LATERAL (SELECT active, copay FROM eligibility_checks x WHERE x.patient_id = a.patient_id "
        "  AND x.checked_at::date = current_date ORDER BY checked_at DESC LIMIT 1) el ON true "
        "WHERE CASE WHEN %s THEN (a.status = 'scheduled' OR (a.status = 'checked-in' AND e.status NOT IN ('signed', "
        "  'billed'))) AND a.starts_at < now() - interval '12 hours' "
        "  ELSE a.starts_at::date = coalesce(%s, current_date) END ORDER BY a.starts_at", (unresolved, day)).fetchall()
    _not_for_the_desk(user, rows)
    audit.read(conn, "patients", rows, "patient_id")
    return audit.read(conn, "appointments", rows, "appointment_id")


@app.post("/appointments/{appointment_id}/check-in", dependencies=[Depends(auth.require_role(*FRONT))])
def check_in(appointment_id: UUID, seen: bool | None = None, user=Depends(auth.current_user), conn=conn_for):
    """Front desk: verify insurance, open the visit, hand it to the technician. Already opened today by the clinical side
    (the doctor started it as a walk-in, and may have signed it since): the appointment joins that visit, so nobody gets a
    second chart. If it is signed, 409 `seen_by` asks first: seen=true, that visit was this appointment; seen=false, a new one."""
    enc = conn.execute(   # locked before the appointment, as everywhere (encounter -> appointment -> recall)
        "SELECT e.* FROM encounters e JOIN appointments a USING (patient_id, provider_id, clinic_id) WHERE a.appointment_id = %s "
        "AND (e.status IN ('queued', 'in-progress') OR (e.status IN ('signed', 'billed') AND e.signed_at > a.created_at)) "
        "AND e.date_of_service = current_date AND NOT EXISTS (SELECT 1 FROM appointments x WHERE x.encounter_id = e.encounter_id) "
        "ORDER BY e.signed_at NULLS FIRST, e.created_at LIMIT 1 FOR UPDATE OF e",
        (appointment_id,)).fetchone()
    a = conn.execute("SELECT * FROM appointments WHERE appointment_id = %s FOR UPDATE", (appointment_id,)).fetchone()
    if not a:
        raise HTTPException(404, "appointment not found")
    if a["status"] != "scheduled":
        raise HTTPException(409, f"appointment is {a['status']}")
    a["reason"] = (a["reason"] or "").strip() or None
    try:   # a payer outage or missing coverage must not stop the visit; it becomes the front desk's task
        elig = check_eligibility(conn, a["patient_id"])
    except HTTPException as exc:
        elig = None
        _task(conn, a["patient_id"], None, "insurance", "Insurance could not be checked", "NA", "frontdesk",
              detail=f"eligibility check failed: {exc.detail}. Re-run it from the patient's chart.")
    else:
        if not elig["active"]:
            _task(conn, a["patient_id"], None, "insurance", "No active coverage found", "NA", "frontdesk",
                  detail=f"{elig['detail'] or 'inactive'}. Update the insurance before checkout. If the patient has none, the biller can bill them after the visit.")
    # asked again now that both rows are locked: another appointment may have joined it, or this one moved to another doctor
    if enc and (enc["provider_id"] != a["provider_id"] or conn.execute(
            "SELECT 1 FROM appointments WHERE encounter_id = %s", (enc["encounter_id"],)).fetchone()):
        enc = None
    if enc and enc["status"] in ("signed", "billed"):
        if seen is None:
            by = conn.execute("SELECT full_name FROM users WHERE user_id = %s", (enc["provider_id"],)).fetchone()["full_name"]
            raise HTTPException(409, {"message": f"{by} has already seen and signed this patient today.", "seen_by": by})
        enc = enc if seen else None
    elif seen and not enc:   # answered late: never a new visit for someone who has left
        raise HTTPException(409, "That visit now belongs to another appointment. Refresh the schedule and look again.")
    joined = bool(enc)
    if joined and enc["status"] in ("signed", "billed"):   # as at signing: a follow-up the physician left open is booked again
        conn.execute("UPDATE recalls SET status = 'due' WHERE recall_id = %s AND status = 'scheduled'", (a["recall_id"],))
        _late_booking_over(conn, user, a["recall_id"])
    elif joined:
        # both reasons: what the desk was told may be the worse one, and from now on it stands nowhere else (calls._AT_VISIT)
        enc = conn.execute("UPDATE encounters SET chief_complaint = CASE WHEN lower(chief_complaint) = lower(%(r)s) THEN chief_complaint ELSE nullif(concat_ws('; booked for: ', chief_complaint, %(r)s), '') END "
                           "WHERE encounter_id = %(e)s RETURNING *", {"r": a["reason"], "e": enc["encounter_id"]}).fetchone()
    else:
        by = conn.execute("SELECT full_name, role = 'provider' AND disabled_at IS NULL AS here FROM users WHERE user_id = %s",
                          (a["provider_id"],)).fetchone()
        if not by["here"]:   # nobody could sign that visit
            raise HTTPException(409, {"message": f"{by['full_name']} no longer sees patients here. Choose another doctor, then check in.",
                                      "doctor_left": True})
        enc = conn.execute("INSERT INTO encounters (clinic_id, patient_id, provider_id, chief_complaint) "
                           "VALUES (current_clinic(), %s, %s, %s) RETURNING *",
                           (a["patient_id"], a["provider_id"], a["reason"])).fetchone()
    conn.execute("UPDATE appointments SET status = 'checked-in', encounter_id = %s WHERE appointment_id = %s",
                 (enc["encounter_id"], appointment_id))
    if joined:
        calls.joined(conn, user, appointment_id, enc["status"] in ("signed", "billed"))
    enc = {k: v for k, v in enc.items() if k != "chief_complaint" and not k.startswith("urgent_noted")}   # clinical text and measurements, as in the desk's chart
    return {"encounter": enc, "eligibility": elig, "joined": joined}


class AppointmentStatus(BaseModel):
    # left: checked in, but went without being seen; checked-in: that was a mistake, they are still here
    status: Literal["no-show", "cancelled", "left", "checked-in"]


@app.post("/appointments/{appointment_id}/status", dependencies=[Depends(auth.require_role(*FRONT))])
def appointment_status(appointment_id: UUID, body: AppointmentStatus, user=Depends(auth.current_user), conn=conn_for):
    """A missed or cancelled appointment goes on the follow-up list: the recall it was booked from needs booking again,
    or, booked without one, it gets one. The front desk rebooks it or closes it with a reason."""
    if body.status == "checked-in":
        conn.execute("SELECT 1 FROM encounters WHERE encounter_id = (SELECT encounter_id FROM appointments WHERE "
                     "appointment_id = %s) FOR UPDATE", (appointment_id,))
        a = conn.execute("UPDATE appointments a SET status = 'checked-in' FROM encounters e WHERE appointment_id = %s AND a.status = 'left' "
                         "AND a.starts_at::date = current_date AND e.encounter_id = a.encounter_id AND e.status IN ('queued', 'in-progress') "
                         "AND NOT EXISTS (SELECT 1 FROM appointments x WHERE x.patient_id = a.patient_id AND x.provider_id = a.provider_id "
                         "  AND x.appointment_id <> a.appointment_id AND x.status IN ('scheduled', 'checked-in') AND x.starts_at::date = current_date) "
                         "RETURNING a.*", (appointment_id,)).fetchone()
        # its follow-up counts as booked again; one already booked elsewhere or closed stays as it is, and then this is refused
        if not a or not conn.execute("UPDATE recalls SET status = 'scheduled' WHERE recall_id = %s AND status = 'due' RETURNING 1", (a["recall_id"],)).fetchone():
            raise HTTPException(409, "this cannot be taken back any more: book the patient again and check them in")
        return a
    if body.status == "left":   # the visit row is locked, as /process and /sign do: no note can start meanwhile
        conn.execute("SELECT 1 FROM encounters WHERE encounter_id = (SELECT encounter_id FROM appointments WHERE "
                     "appointment_id = %s) FOR UPDATE", (appointment_id,))
        if conn.execute("SELECT 1 FROM notes n JOIN appointments a USING (encounter_id) WHERE a.appointment_id = %s AND n.kind <> 'moved' LIMIT 1",
                        (appointment_id,)).fetchone():
            raise HTTPException(409, "the doctor has started this visit's note: it has to be finished and signed")
    conn.execute("SELECT 1 FROM patients WHERE patient_id = (SELECT patient_id FROM appointments WHERE appointment_id = %s) FOR NO KEY UPDATE", (appointment_id,))   # a doctor may be answering "the booking is fine"
    a = conn.execute("UPDATE appointments SET status = %s WHERE appointment_id = %s AND status = %s RETURNING *",
                     (body.status, appointment_id, "checked-in" if body.status == "left" else "scheduled")).fetchone()
    if not a:
        raise HTTPException(409, "only a scheduled appointment can be marked no-show or cancelled, and only a "
                                 "checked-in one 'left without being seen'")
    if body.status == "left":
        next_time.visit_cancelled(conn, a["encounter_id"])
    calls.booking_over(conn, user, a, {"no-show": "The patient did not come to the appointment of ", "cancelled": "Cancelled: the appointment of ", "left": "The patient left without being seen: the appointment of "}[body.status] + calls._day(conn, a["starts_at"]) + ".")
    r = a["recall_id"] and conn.execute("SELECT status FROM recalls WHERE recall_id = %s FOR UPDATE",
                                        (a["recall_id"],)).fetchone()
    if r and r["status"] in ("due", "scheduled"):
        conn.execute("UPDATE recalls SET status = 'due' WHERE recall_id = %s", (a["recall_id"],))
        _late_booking_over(conn, user, a["recall_id"])
    else:   # booked without a follow-up, or that one has already ended by another visit
        a = conn.execute(
            "WITH r AS (INSERT INTO recalls (clinic_id, patient_id, due_on, reason) VALUES (current_clinic(), %s, %s, %s) "
            "RETURNING recall_id) UPDATE appointments SET recall_id = (SELECT recall_id FROM r) WHERE appointment_id = %s "
            "RETURNING *", (a["patient_id"], a["starts_at"].date(), a["reason"] or "missed appointment", appointment_id)).fetchone()
    return a


class PriorAuthIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cpt_code: str = Field(pattern=r"^\d{5}$")
    drug: str | None = Field(None, max_length=80)
    eye: Literal["OD", "OS", "OU"] | None = None


@app.post("/patients/{patient_id}/prior-auths", status_code=201,
          dependencies=[Depends(auth.require_role("provider", "biller", "admin"))])
def request_prior_auth(patient_id: UUID, body: PriorAuthIn, conn=conn_for):
    """Ask the payer before the injection/procedure (stub payer answers at once; real ones take days)."""
    if not conn.execute("SELECT 1 FROM patients WHERE patient_id = %s", (patient_id,)).fetchone():
        raise HTTPException(404, "patient not found")
    try:
        status, number = clearinghouse.get().prior_auth(body.cpt_code, body.drug)
    except NotImplementedError as exc:
        raise HTTPException(501, str(exc))
    return conn.execute(
        "INSERT INTO prior_auths (clinic_id, patient_id, cpt_code, drug, eye, status, auth_number, valid_until) "
        "VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s) RETURNING *",
        (patient_id, body.cpt_code, body.drug, body.eye, status, number,
         db.today(conn) + dt.timedelta(days=180) if status == "approved" else None)).fetchone()


class RxEye(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sph: float = Field(ge=-30, le=30, multiple_of=0.25)
    cyl: float = Field(0, ge=-10, le=0, multiple_of=0.25)      # minus-cylinder convention
    axis: int | None = Field(None, ge=1, le=180)
    add: float | None = Field(None, ge=0.75, le=3.5, multiple_of=0.25)
    bc: float | None = Field(None, ge=7, le=10)                # contacts: base curve (mm)
    dia: float | None = Field(None, ge=12, le=16)              # contacts: diameter (mm)
    brand: str | None = Field(None, max_length=60)


class RxIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["contacts"]          # glasses: written by the signature (glasses.py), so what prints is always what was signed
    od: RxEye
    os: RxEye
    pd_mm: float | None = Field(None, ge=40, le=80)
    notes: str | None = Field(None, max_length=300)


@app.post("/encounters/{encounter_id}/prescriptions", status_code=201)
def prescribe(encounter_id: UUID, body: RxIn, user=Depends(auth.require_role("provider")), conn=conn_for):
    for side, eye in (("OD", body.od), ("OS", body.os)):
        if eye.cyl and not eye.axis:
            raise HTTPException(422, f"{side}: a cylinder needs an axis (1-180)")
        if not (eye.bc and eye.dia):
            raise HTTPException(422, f"{side}: contact lenses need base curve and diameter")
    _open_encounter(conn, encounter_id)
    expires = db.today(conn) + dt.timedelta(days=365) 
    return conn.execute(
        "INSERT INTO prescriptions (clinic_id, encounter_id, kind, od, os, pd_mm, notes, expires_on) "
        "VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s) RETURNING *",
        (encounter_id, body.kind, Jsonb(body.od.model_dump(exclude_none=True)),
         Jsonb(body.os.model_dump(exclude_none=True)), body.pd_mm, body.notes, expires)).fetchone()


class ImagingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["oct_macula", "oct_nerve", "fundus_photo", "visual_field"]
    eye: Literal["OD", "OS", "OU"]


@app.post("/encounters/{encounter_id}/imaging", status_code=201,
          dependencies=[Depends(auth.require_role("provider", "technician"))])
def order_imaging(encounter_id: UUID, body: ImagingIn, user=Depends(auth.current_user), conn=conn_for):
    _open_encounter(conn, encounter_id)
    return conn.execute("INSERT INTO imaging_studies (clinic_id, encounter_id, patient_id, kind, eye, provenance, "
                        "created_by) SELECT current_clinic(), encounter_id, patient_id, %s, %s, "
                        "'{\"created_via\": \"order\"}'::jsonb, %s FROM encounters WHERE encounter_id = %s RETURNING *",
                        (body.kind, body.eye, user["sub"], encounter_id)).fetchone()


class ReadIn(BaseModel):
    interpretation: required_text(1, 2000)   # trimmed, then checked: never blank (textcheck.py)
    image_revision: int = Field(ge=0)   # the image set the viewer showed (GET /imaging/{id} -> image_revision)
    # not typed: "filled" = they stood in the box by themselves, "picked" = one press on words the note offers (GET .../scan-words)
    words: Literal["filled", "picked"] | None = None
    note: int = 0                                  # with `words`: the note, and this scan's exam findings, they were chosen beside
    exam: list[str | None] = Field([], max_length=20)


@app.put("/imaging/{study_id}")
def interpret_imaging(study_id: UUID, body: ReadIn, user=Depends(auth.require_role("provider")), conn=conn_for):
    """The provider's read of the study (needed to bill 92134/92133/92250), recorded against the exact image set the
    viewer showed: if any image was added, removed or replaced since (another revision), nothing is saved and the 409
    lists what changed. One review per image set; after a change, a new review (even with the same words) is a new
    event, and the earlier one stays in imaging_reads. The database enforces the same rules."""
    from . import imaging, scan_reads
    if body.words and not scan_reads.still_said(conn, user, study_id, body.interpretation, body.words == "filled", body.note, body.exam):
        raise HTTPException(409, {"code": "words_changed", "message": "the note does not say this about the scan any more, or not yet"})
    return imaging.review(conn, user, study_id, body.image_revision, interpretation=body.interpretation)


def _open_encounter(conn, encounter_id):
    e = conn.execute("SELECT status FROM encounters WHERE encounter_id = %s", (encounter_id,)).fetchone()
    if not e:
        raise HTTPException(404, "encounter not found")
    if e["status"] in ("signed", "billed"):
        raise HTTPException(409, "encounter is signed: add an amendment instead")
    _not_closed(e)


# an appointment that carries no open follow-up yet
FREE = ("NOT EXISTS (SELECT 1 FROM recalls x WHERE x.recall_id = a.recall_id AND x.status IN ('due', 'scheduled'))")


@app.get("/recalls", dependencies=[Depends(auth.require_role(*FRONT))])
def list_recalls(status: Literal["due", "scheduled", "done", "closed"] = "due", user=Depends(auth.current_user), conn=conn_for):
    """status=due is the front desk's follow-up list: everything a signed plan or a missed appointment left to book.
    With what is needed to act: phone, the last booking and what became of it, and an upcoming appointment of the same
    patient that was booked without naming this follow-up."""
    rows = conn.execute(
        f"SELECT r.*, {INJECTED} AS injected, CASE WHEN e.encounter_id IS NOT NULL THEN {LATE_AFTER} END AS late_after, p.first_name, p.last_name, p.phone, p.language, p.needs_interpreter, last.status AS last_status, last.starts_at AS last_starts_at, "
        "(SELECT user_id FROM users u WHERE u.role = 'provider' AND u.disabled_at IS NULL AND u.user_id IN "
        "  (last.provider_id, e.provider_id) ORDER BY u.user_id = last.provider_id DESC LIMIT 1) AS provider_id, nxt.appointment_id AS other_appointment_id, "
        "nxt.starts_at AS other_starts_at, nxt.reason AS other_reason "
        "FROM recalls r JOIN patients p USING (patient_id, clinic_id) "
        "LEFT JOIN encounters e ON e.encounter_id = r.encounter_id "
        "LEFT JOIN LATERAL (SELECT status, starts_at, provider_id FROM appointments a WHERE a.recall_id = r.recall_id "
        "  ORDER BY a.starts_at DESC LIMIT 1) last ON true "
        "LEFT JOIN LATERAL (SELECT appointment_id, starts_at, reason FROM appointments a WHERE a.patient_id = r.patient_id "
        f"  AND {FREE} AND a.status = 'scheduled' AND a.starts_at > now() ORDER BY a.starts_at LIMIT 1) nxt "
        "  ON r.status = 'due' "
        "WHERE r.status = %s ORDER BY r.due_on, r.created_at", (status,)).fetchall()
    _not_for_the_desk(user, rows)
    audit.read(conn, "patients", rows, "patient_id")
    return audit.read(conn, "recalls", rows, "recall_id")


class ScheduleRecall(BaseModel):
    starts_at: dt.datetime | None = None
    provider_id: UUID | None = None
    appointment_id: UUID | None = None   # instead of a new one: an appointment the patient already has


@app.post("/recalls/{recall_id}/schedule", status_code=201)
def schedule_recall(recall_id: UUID, body: ScheduleRecall, user=Depends(auth.require_role(*FRONT)),
                    conn=conn_for):
    """Book a follow-up, or name the appointment that covers it. One a physician ordered and that is booked past LATE_AFTER is booked all
    the same, but the physicians get a task: only they can say whether the patient can wait."""
    if (body.starts_at is None) == (body.appointment_id is None):
        raise HTTPException(422, "give either starts_at (a new appointment) or appointment_id (one already booked)")
    r = conn.execute("UPDATE recalls SET status = 'scheduled' WHERE recall_id = %s AND status = 'due' RETURNING *",
                     (recall_id,)).fetchone()
    if not r:
        raise HTTPException(409, "recall not found or already scheduled")
    if body.appointment_id:
        a = conn.execute("UPDATE appointments a SET recall_id = %s WHERE appointment_id = %s AND patient_id = %s "
                         f"AND {FREE} AND status = 'scheduled' AND starts_at > now() RETURNING *",
                         (recall_id, body.appointment_id, r["patient_id"])).fetchone()
        if not a:
            raise HTTPException(409, "that is not an upcoming appointment of this patient, or it belongs to another follow-up")
        return {**a, "late": _booked_late(conn, user, a)}
    # the doctor who last had this follow-up; only without one, the first of the clinic
    last = conn.execute("SELECT user_id FROM users u WHERE role = 'provider' AND disabled_at IS NULL ORDER BY "
                        "user_id = (SELECT provider_id FROM appointments WHERE recall_id = %s ORDER BY starts_at DESC LIMIT 1) "
                        "DESC NULLS LAST, user_id = (SELECT provider_id FROM encounters WHERE encounter_id = %s) DESC NULLS LAST, "
                        "full_name LIMIT 1", (recall_id, r["encounter_id"])).fetchone()
    pid = body.provider_id or (user["sub"] if user["role"] == "provider" else last and last["user_id"])
    pid = _provider(conn, user, pid)
    said = hours.told(conn, body.starts_at, pid)
    a = conn.execute("INSERT INTO appointments (clinic_id, patient_id, provider_id, starts_at, reason, recall_id, closed_ok) "
                     "VALUES (current_clinic(), %s, %s, %s, %s, %s, %s) RETURNING *",
                     (r["patient_id"], pid, body.starts_at, r["reason"], recall_id, said["closed_ok"])).fetchone()
    return {**a, **said, "late": _booked_late(conn, user, a), "also_then": patients_mod.also_then(conn, a)}


LATE = "Return visit booked late (wanted "   # + the due date: tells two returns of one plan apart


def _late_booking_over(conn, user, *recall_ids):
    """That booking is no more (cancelled, missed, booked again, the visit signed): its task has nothing left to decide."""
    conn.execute("UPDATE tasks t SET status = 'done', done_at = now(), done_by = %s, resolution = 'out of date: that booking has ended' FROM recalls r "
                 "WHERE r.recall_id = ANY(%s) AND t.encounter_id = r.encounter_id AND t.status = 'open' AND t.role = 'provider' AND t.kind = 'clinical' "
                 "AND starts_with(t.title, %s || r.due_on || ')')", (user["sub"], list(recall_ids), LATE))


def _booked_late(conn, user, a):
    """True when the physicians were told."""
    r = conn.execute(f"SELECT r.*, e.date_of_service, e.provider_id, a.starts_at::date AS day, a.starts_at::date > {LATE_AFTER} AS late FROM appointments a "
                     "JOIN recalls r USING (recall_id, clinic_id) JOIN encounters e ON e.encounter_id = r.encounter_id WHERE a.appointment_id = %s "
                     "AND r.status = 'scheduled' FOR UPDATE OF r", (a["appointment_id"],)).fetchone()
    if not r or not r["late"] or user["role"] == "provider":
        return False   # not ordered by a physician, already done at another visit, in time, or a physician chose the day
    known = hours.load(conn)
    back = hours.away_until(known, db.today(conn), r["provider_id"])
    name = back and next(c["provider"] for c in known["closures"] if c["provider_id"] == str(r["provider_id"]))
    _task(conn, r["patient_id"], r["encounter_id"], "clinical", f"{LATE}{r['due_on']}): {r['reason'] or 'follow-up'}", None, "provider",
          urgent=(r["due_on"] - r["date_of_service"]).days <= 3,
          detail=f"Booked for {r['day']}. Decide whether the patient can wait until then; if not, ask the front desk for an earlier day." + (
              f" {name}, who ordered it, is away until {back}: a doctor who is here must decide." if back else ""))
    return True


class CloseRecall(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: required_text(3, 300)


@app.post("/recalls/{recall_id}/close")
def close_recall(recall_id: UUID, body: CloseRecall, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """End a follow-up without a visit (moved away, declined): who, when and why stay on file. One a physician asked for
    goes back to the physicians' tasks, so a patient who stops coming is never only the front desk's knowledge."""
    r = conn.execute("UPDATE recalls SET status = 'closed', closed_reason = %s, done_at = now(), done_by = %s "
                     "WHERE recall_id = %s AND status = 'due' RETURNING *", (body.reason, user["sub"], recall_id)).fetchone()
    if not r:
        raise HTTPException(409, "follow-up not found, already closed, or booked (cancel the appointment first)")
    if r["encounter_id"] and user["role"] != "provider":
        by = conn.execute("SELECT u.full_name, e.date_of_service FROM encounters e JOIN users u ON u.user_id = e.provider_id "
                          "WHERE e.encounter_id = %s", (r["encounter_id"],)).fetchone()
        _task(conn, r["patient_id"], r["encounter_id"], "follow-up", f"Follow-up closed without a visit: {body.reason}",
              None, "provider", detail=f"Due {r['due_on']} for {r['reason']}, ordered by {by['full_name']} on "
                                       f"{by['date_of_service']}. Decide whether the patient needs contacting.")
    return r


@app.post("/claims/{claim_id}/remit")
def post_remittance(claim_id: UUID, user=Depends(auth.require_role("biller", "admin")), conn=conn_for):
    """Read the payer's 835 for this claim (stub) and post payment, or record the denial reason. Also for a claim that was
    replaced because the payer did not answer it: the late answer is recorded, and the biller told that two claims exist."""
    c = conn.execute("SELECT b.*, e.patient_id FROM billing_claims b JOIN encounters e USING (encounter_id, clinic_id) "
                     "WHERE claim_id = %s", (claim_id,)).fetchone()
    # lock every version of it: a replacement cannot be approved while this answer is being recorded
    versions = conn.execute("SELECT * FROM billing_claims WHERE encounter_id = %s ORDER BY created_at FOR UPDATE", (c["encounter_id"],)).fetchall() if c else []
    c = c and {**c, **next(x for x in versions if x["claim_id"] == claim_id)}
    # A failed claim that was replaced or closed may have reached the payer after all. So may a refused one ("duplicate" of an
    # earlier try): that matters once the patient was billed, because only the insurer's answer ends their charge.
    late = ["error"] + ["rejected"] * any(v["self_pay_amount"] for v in versions) if c and (c["superseded_at"] or c["closed_at"]) else []
    if not c or c["clearinghouse_status"] not in ("submitted", "accepted", *late):
        raise HTTPException(409, "only a claim that is with the payer can be paid or denied")
    # the full-fee charge this answer ends; a second insurer's (or claim's) answer finds it ended already
    billed = conn.execute("SELECT self_pay_amount AS x FROM billing_claims b WHERE encounter_id = %s AND self_pay_amount IS NOT NULL AND self_pay_stands(b)",
                          (c["encounter_id"],)).fetchone()
    auths = conn.execute("SELECT cpt_code FROM prior_auths WHERE patient_id = %s AND status = 'approved' "
                         "AND valid_until >= current_date", (c["patient_id"],)).fetchall()
    copay = conn.execute("SELECT copay FROM eligibility_checks WHERE patient_id = %s ORDER BY checked_at DESC LIMIT 1",
                         (c["patient_id"],)).fetchone()
    try:
        next_ = insured.other(insured.chart(conn, c["patient_id"]), c["payer_id"], c["member_id"])
        r = clearinghouse.get().remit({**c, "authorized_cpts": {a["cpt_code"] for a in auths},
                                       "copay": copay and copay["copay"], "second": next_[0] if next_[1] else None})
    except NotImplementedError as exc:
        raise HTTPException(501, str(exc))
    out = conn.execute(
        "UPDATE billing_claims SET clearinghouse_status = %s, paid_amount = %s, patient_responsibility = %s, "
        "adjustment = %s, denial_code = %s, status_detail = concat_ws(E'\n', CASE WHEN check_on IS NOT NULL THEN status_detail END, %s::text), payer_claim_number = %s, "
        "posted_at = clock_timestamp() "   # after a replacement made while this waited for the lock (claim_outdated compares)
        "WHERE claim_id = %s RETURNING *",
        (r.status, r.paid_amount, r.patient_responsibility, r.adjustment, r.denial_code, r.detail, r.payer_claim_number, claim_id)).fetchone()
    if billed:
        _task(conn, c["patient_id"], c["encounter_id"], "claim-rejected", claims_mod.LATE_ANSWER[-1], "NA", "biller",
              detail=f"{c['payer_id'] or 'The insurer'} has {r.status} a claim for this visit after all{f' ({r.denial_code})' if r.denial_code else ''}. The patient had been billed {billed['x']}: that "
                     "charge has ended, and they owe only the share the insurer names (none after a denial). Tell the patient, and give back anything they paid beyond that.")
    if c["superseded_at"]:
        if not claims_mod.unanswered(conn, c["encounter_id"]):   # else another version still waits for its answer
            conn.execute("UPDATE tasks SET status = 'done', done_at = now(), done_by = %s, resolution = 'the payer answered' WHERE "
                         "encounter_id = %s AND status = 'open' AND title = %s", (user["sub"], c["encounter_id"], claims_mod.ASK_PAYER))
        what = "taken back" if claims_mod._taken_back({**c, **out}) else r.status
        billed or _task(conn, c["patient_id"], c["encounter_id"], "claim-rejected", f"Late answer to a replaced claim: {what}", "NA", "biller",
              detail=(f"The payer took back claim {c['original_ref']} after all. If the visit's newer claim was not sent yet, it will not be: "
                      "correct it to bill the visit as a new claim, or close it. If it was sent, ask the payer whether it will be paid."
                      if what == "taken back" else
                      f"The payer refused to take back claim {c['original_ref']}: its payment still stands. If the visit's newer claim was not sent yet, "
                      f"it will not be: correct it, keeping the number {c['original_ref']}, or close it."
                      if c["frequency_code"] == "8" else
                      f"{c['payer_id'] or 'The payer'} has {r.status} the earlier claim ({r.payer_claim_number or 'no number given'}). If its replacement was not "
                      "sent yet and goes to the same insurer, correct it so that it names that number, or close it. If it was sent, tell the payer, or the visit may be paid twice."))
    elif billed:
        pass
    elif c["self_pay_amount"] and r.status == "paid":
        _task(conn, c["patient_id"], c["encounter_id"], "claim-rejected", claims_mod.LATE_ANSWER[0], "NA", "biller",
              detail=f"{c['payer_id'] or 'The insurer'} has paid claim {r.payer_claim_number or '(no number given)'} too, after another claim for this visit was already "
                     "answered. Ask which of the two stands, or the visit may be paid twice.")
    elif r.status == "denied" and c["frequency_code"] == "8":
        _task(conn, c["patient_id"], c["encounter_id"], "claim-rejected", "Payer refused to take a claim back", "NA", "biller",
              detail=f"{r.detail or ''} Its payment of claim {c['original_ref']} still stands. Ask the payer why, then take it back again, correct it or close it.".strip())
    elif r.status == "denied":
        _task(conn, c["patient_id"], c["encounter_id"], "claim-rejected", f"Claim denied {r.denial_code or ''}".strip(),
              "NA", "biller", detail=f"{r.detail} Fix the cause (e.g. get the prior auth), then correct the claim on the Claims page.")
    second.first_answered(conn, {**c, **out}, r)
    if claims_mod._taken_back({**c, **out}):
        b = conn.execute("SELECT balance FROM patient_balances WHERE patient_id = %s AND balance + waiting < 0", (c["patient_id"],)).fetchone()      # not while a second insurer may leave it to them
        if b:
            _task(conn, c["patient_id"], c["encounter_id"], "claim-review", "Patient may be due money back", None, "biller",
                  detail=f"The payer took the claim back. The patient has now paid {-b['balance']} more than they owe.")
    return out


@app.post("/claims/{claim_id}/resubmit")
def resubmit(claim_id: UUID, background: BackgroundTasks, user=Depends(auth.require_role("biller", "admin")),
             conn=conn_for):
    """Send the same claim again after fixing something outside it (e.g. the member ID). Only for a claim the payer never
    took. One it denied is replaced instead (/correct), so the denial stays on file and the payer sees a replacement."""
    c = conn.execute("SELECT * FROM billing_claims WHERE claim_id = %s", (claim_id,)).fetchone()
    now = c and claims_mod.insurer_unasked(conn, c)
    if now:
        raise HTTPException(409, f"this claim went to {c['payer_id']}, but the patient's insurer is now {now}: correct the claim and choose which one it goes to")
    if c and (wrong := claims_mod.anothers_authorization(conn, c)):
        raise HTTPException(409, wrong)
    # taken off the chart since. A correction or void made while the chart was empty names an insurer on purpose.
    if c and claims_mod.chart_empty(conn, c) and not (c["payer_id"] and c["replaces_claim_id"] and not c["chart_payer_id"]):
        raise HTTPException(409, claims_mod.NO_INSURER_VOID if c["frequency_code"] == "8" else claims_mod.NO_INSURER +
                            (f" (if this visit belongs to {c['payer_id']}, correct the claim)" if c["payer_id"] else ""))
    if c and c["frequency_code"] != "8" and (free := charges.unpriced(c, conn.execute("SELECT date_of_service AS d FROM encounters WHERE encounter_id = %s", (c["encounter_id"],)).fetchone()["d"])):
        raise HTTPException(409, f"there is no price for {', '.join(free)}: it would go out at $0. Correct the claim, and it takes the price from the price list")
    if c and c["last_attempt_at"] and c["frequency_code"] != "8" and (why := charges.changed_since_sent(conn, c)):
        raise HTTPException(409, f"{why.rstrip('?. ')}: correct the claim, and it asks what is billed now")
    c = conn.execute("UPDATE billing_claims SET clearinghouse_status = 'pending', "
                     "attempts = 0, next_attempt_at = now(), last_error = NULL "   # a person's resubmit: full retries again
                     "WHERE claim_id = %s AND clearinghouse_status IN ('rejected', 'error') AND superseded_at IS NULL AND closed_at IS NULL "
                     "AND paid_amount IS NULL "   # decided by the payer, then resent before 017: must go out as a replacement
                     "AND NOT claim_outdated(billing_claims) "   # an earlier version was decided meanwhile
                     "RETURNING *",
                     (claim_id,)).fetchone()
    if not c:
        raise HTTPException(409, "only a rejected or failed (error) claim can be resubmitted as it is; correct a denied one, or one whose earlier version the payer has answered")
    conn.execute("UPDATE tasks SET status = 'done', done_at = now(), done_by = %s, resolution = 'claim resubmitted' "
                 "WHERE encounter_id = %s AND kind = 'claim-rejected' AND status = 'open' AND title <> ALL(%s)", (user["sub"], c["encounter_id"], [claims_mod.LATE_ANSWER[-1], *claims_mod.SECOND_TASKS]))
    audit.event(conn, "APPROVE", "billing_claims", claim_id, {"resubmitted": True, "last_ack_277ca": c["ack_277ca"]})
    background.add_task(worker.enqueue, user["clinic"], claim_id)
    return c


# Imaging Center (Phase 2A): its routes live in app/imaging.py, which registers them on `app` and uses conn_for above.
from . import imaging  # noqa: E402,F401
from . import charges  # noqa: E402   # prices, drug lines (migration 041)
from . import patients as patients_mod  # noqa: E402   # Finding a patient, near matches, corrections (migration 040): POST /patients/{id}/correct
from . import join_charts  # noqa: E402   # Two charts of one person become one, and back (migration 048): /patients/{id}/join, /chart-doubles; and two again (separate_charts.py)
from . import treatment_routes  # noqa: E402,F401   # Injections and lasers given, per eye (migration 038)
from . import glasses_routes  # noqa: E402,F401   # A corrected or withdrawn glasses prescription (migration 047): POST /encounters/{id}/glasses
from . import calls  # noqa: E402   # Patients' phone calls and the doctors' answers (migration 051): /patients/{id}/calls, /calls
from . import pressure_routes  # noqa: E402,F401   # The target pressure of an eye (migration 045): POST /patients/{id}/iop-target
from . import physician_drafts  # noqa: E402,F401   # Physician working drafts (migration 015): GET/PUT .../physician-draft
from . import hours  # noqa: E402   # Opening hours, closed days, doctors' days away (migration 052): /clinic/hours, /clinic/closures, /appointments/to-move
from . import letters  # noqa: E402   # Letters to other doctors (migration 039): GET /letters/{id}, POST .../sent
from . import papers  # noqa: E402   # Notes for work or school, facts for the insurer (migration 061): GET /papers/{id}, POST .../told, .../given
from . import summary  # noqa: E402   # The page a patient takes home, the clinic's own address (migration 044): GET /encounters/{id}/summary, /clinic/details
from . import bring_over  # noqa: E402,F401   # Patients of an old system, out of CSV files (migration 056): /bring-over
from . import statements  # noqa: E402,F401   # Bills and receipts on paper (migration 057): /statements, /patients/{id}/statement, /payments/{id}/receipt
from . import record_copy  # noqa: E402,F401   # A copy of the record for the patient (migration 054): /patients/{id}/record-copies
from . import spoken_words  # noqa: E402   # Dictated words that are in no note yet (migration 050): GET/PUT .../spoken-words
from . import wrong_chart  # noqa: E402   # Dictated into the wrong chart (migration 063): POST .../whose, .../move-words, .../move
from . import assistant_kept  # noqa: E402   # The visit assistant: reminders and lines that were seen (migration 058): GET/PUT .../assistant-kept
from . import told_meds_routes  # noqa: E402   # What the patient really takes, against the list (migration 062): POST .../said-meds, /medications/{id}/use
from . import next_time  # noqa: E402   # Notes for the next visit, kept until Done (migration 059): POST .../next-time, /next-time/{id}
from . import listen  # noqa: E402,F401   # The visit assistant: what was said against this patient's chart: POST .../listen
from . import look_up as look_up_mod  # noqa: E402,F401   # The visit assistant: a question in the doctor's own words, answered with this patient's own entries: POST .../look-up
from . import over_time  # noqa: E402,F401   # The visit assistant: one eye over the years, with its drops and treatments: GET .../over-time
from . import ask_chart  # noqa: E402,F401   # The visit assistant where no visit is open: GET /patients/{id}/ask, POST .../look-up, GET .../over-time
from . import ask_all as ask_all_mod  # noqa: E402,F401   # The visit assistant asked about all patients: GET /ask-all
from . import recap  # noqa: E402,F401   # The visit assistant: what is different since the last visit: GET .../recap
from . import own_plan_routes  # noqa: E402,F401   # A doctor's own saved plans (migration 060): /own-plans, POST .../keep-plan, .../use-plan
from . import additions  # noqa: E402,F401   # Words said after the note was made: POST .../add-words
from . import diagnosis_search  # noqa: E402,F401   # ICD-10 codes by words, and the codes that can be added by hand: POST /diagnosis-codes, GET /billing-codes
from . import claims as claims_mod  # noqa: E402   # Claim corrections (migration 017): GET /claims/{id}, POST .../correct
from . import second_claims as second  # noqa: E402   # The second insurer's part of a visit (migration 053): /second-claims
from . import payments  # noqa: E402,F401   # What patients owe and paid (migration 023)
from . import staff  # noqa: E402,F401   # Staff accounts, one-time codes, own password (migration 042): /users, /auth/setup, /auth/password, /auth/confirm
from . import ambient_ehr  # noqa: E402,F401   # Ambient sessions (migration 016): /ambient/v1/*, 404 unless AMBIENT_ENABLED=1
