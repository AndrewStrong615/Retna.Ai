"""Staff accounts (migration 042): the administrator's page, the one-time code, and one's own password.

Nobody ever sets or learns another person's password. An administrator adds an account or resets a sign-in and gets a one-time code
to hand over in person; the person types it on the sign-in page (/auth/setup), chooses a password and scans the authenticator key,
and only then (/auth/setup/finish) is anything saved and the code used up. Nothing is e-mailed. Every rule about who may
change whom is in the database functions; routes are registered on main.app, as in payments.py."""
import json
import re
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, HTTPException, Request, Response
from psycopg.types.json import Jsonb
from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from . import auth, db
from .main import Code, _db_required, _finish, _gate, _open_session, _signed_in, app, conn_for
from .textcheck import required_text

ADMIN = Depends(auth.require_role("admin"))
CONFIRMED = Depends(auth.confirmed)   # after ADMIN: gives somebody access, so the administrator's own code must be recent
Role = Literal["provider", "technician", "frontdesk", "biller", "admin"]


def _email(v: str) -> str:
    v = v.strip().lower()
    if len(v) > 254 or not re.fullmatch(r"[a-z0-9._%+'-]+@[a-z0-9-]+(\.[a-z0-9-]+)+", v):
        raise ValueError("This is not an email address")
    return v


def _npi(v: str) -> str | None:
    """10 digits; the last is a check digit over 80840 + the number (Luhn), so a mistyped one is caught here, not by the payer."""
    v = re.sub(r"[\s-]", "", v)
    if not v:
        return None
    digits = [int(d) for d in "80840" + v] if re.fullmatch(r"[0-9]{10}", v) else []
    if not digits or sum(d if i % 2 == 0 else sum(divmod(2 * d, 10)) for i, d in enumerate(reversed(digits))) % 10:
        raise ValueError("This NPI is not valid: check the 10 digits")
    return v


class Person(BaseModel):
    model_config = ConfigDict(extra="forbid")
    full_name: required_text(2, 120)
    email: Annotated[str, AfterValidator(_email)]
    npi: Annotated[str, AfterValidator(_npi)] | None = None


class NewPerson(Person):
    role: Role


class Correction(BaseModel):
    """Only what was changed: a field that is not sent stays as it is."""
    model_config = ConfigDict(extra="forbid")
    full_name: required_text(2, 120) = None
    email: Annotated[str, AfterValidator(_email)] = None
    npi: Annotated[str, AfterValidator(_npi)] | None = None
    role: Role = None


def _as_typed(o):
    return json.dumps(o, ensure_ascii=False)   # half a character is then refused like everywhere else (main._no_text)


TAKEN = "This email address cannot be used: it already signs in to an account. Look for it in the list, also under closed accounts, or use another address"
REFUSED = {"not_allowed": (403, "an administrator cannot do this to their own account"), "no_user": (404, "no such user"), "email_taken": (409, TAKEN),
           "bad_role": (422, "unknown role"), "closed": (409, "This account is closed: reopen it first")}


def _ok(status):
    if status in REFUSED:
        raise HTTPException(*REFUSED[status])


def _code(conn, user_id):
    code = auth.new_signin_code()
    r = conn.execute("SELECT * FROM staff_reset(%s, %s)", (user_id, auth.signin_code_hash(code))).fetchone()
    _ok(r["status"])
    return {"user_id": str(user_id), "code": code, "expires_at": r["expires_at"]}   # shown once: only its hash is kept


@app.get("/users", dependencies=[ADMIN])
def staff(conn=conn_for):
    """The clinic's accounts, with what a doctor would leave behind: visits only they can sign, and booked patients."""
    return conn.execute(
        "SELECT s.*, (SELECT count(*) FROM encounters e WHERE e.provider_id = s.user_id AND e.status IN ('queued', 'in-progress')) AS open_visits, "
        "(SELECT count(*) FROM appointments a WHERE a.provider_id = s.user_id AND a.status = 'scheduled' AND a.starts_at >= current_date) AS booked "
        "FROM staff_list() s").fetchall()


@app.post("/users", status_code=201, dependencies=[ADMIN, CONFIRMED])
def add_staff(body: NewPerson, conn=conn_for):
    r = conn.execute("SELECT * FROM staff_add(%s, %s, %s, %s)", (body.email, body.full_name, body.role, body.npi)).fetchone()
    _ok(r["status"])
    return _code(conn, r["user_id"])


@app.patch("/users/{user_id}", dependencies=[ADMIN])
def edit_staff(user_id: UUID, body: Correction, user=Depends(auth.current_user), conn=conn_for):
    """Name, email, NPI and role together: all of it is saved or nothing."""
    changes = body.model_dump(exclude_unset=True)
    if changes.keys() & {"email", "role"}:   # who can sign in here, and what they may do
        auth.confirmed(user)
    role = changes.pop("role", None)
    got = [conn.execute("SELECT auth_set_role(%s, %s) AS r", (user_id, role)).fetchone()["r"]] if role else []
    if changes:
        got.append(conn.execute("SELECT staff_edit(%s, %s) AS r", (user_id, Jsonb(changes, dumps=_as_typed))).fetchone()["r"])
    for r in got:
        _ok(r)
    return {"user_id": str(user_id), "changed": "ok" in got}


@app.post("/users/{user_id}/reset", dependencies=[ADMIN, CONFIRMED])
def reset_sign_in(user_id: UUID, conn=conn_for):
    """Forgotten password, lost phone, or a first code that ran out: a new one-time code. What they had stops working at once."""
    return _code(conn, user_id)


class Disable(BaseModel):
    disabled: bool


@app.post("/users/{user_id}/disabled", dependencies=[ADMIN])
def set_disabled(user_id: UUID, body: Disable, user=Depends(auth.current_user), conn=conn_for):
    """Close (or reopen) an account of the admin's own clinic, never their own. Closing ends every session at once (migration 011
    trigger) and never waits for a code; reopening gives access again, so it does."""
    if not body.disabled:
        auth.confirmed(user)
    if not conn.execute("SELECT auth_set_disabled(%s, %s) AS ok", (user_id, body.disabled)).fetchone()["ok"]:
        raise HTTPException(404, "no such user")
    return {"user_id": str(user_id), "disabled": body.disabled}


class SetRole(BaseModel):
    role: str


@app.post("/users/{user_id}/role", dependencies=[ADMIN, CONFIRMED])
def set_role(user_id: UUID, body: SetRole, conn=conn_for):
    """Change the role of a user of the admin's own clinic (not their own). The change is audited and ends every
    session of that user at once (migration 012 trigger): they sign in again and get the new role's access only then.
    Another clinic's user answers 404, like an unknown one."""
    r = conn.execute("SELECT auth_set_role(%s, %s) AS r", (user_id, body.role)).fetchone()["r"]
    if r == "not_allowed":
        raise HTTPException(403, "an admin cannot change their own role")
    _ok(r)
    return {"user_id": str(user_id), "role": body.role, "changed": r == "ok"}


@app.post("/users/{user_id}/unlock", dependencies=[ADMIN, CONFIRMED])
def unlock_user(user_id: UUID, user=Depends(auth.current_user), conn=conn_for):
    """Lift a user's sign-in locks early (both stages; audited). Only users of the admin's own clinic, never oneself: the limit on
    guessing the administrator's own code would be worth nothing."""
    if str(user_id) == user["sub"]:
        raise HTTPException(*REFUSED["not_allowed"])
    if not conn.execute("SELECT auth_unlock(%s) AS ok", (user_id,)).fetchone()["ok"]:
        raise HTTPException(404, "no such user")
    return {"unlocked": str(user_id)}


# ---------- the person with the code ----------

class SetupStart(BaseModel):
    email: str = Field(max_length=254)
    code: str = Field(max_length=40)


@app.post("/auth/setup")
def setup_start(body: SetupStart, request: Request):
    """Email + one-time code -> a 15-minute set-up token and a new authenticator key. Nothing is saved yet, so a closed tab costs
    nothing. Guesses count like wrong passwords (same limits, same counter), and a wrong code, an unknown address, a closed account
    and a code that ran out all get the same answer."""
    with _db_required("password lookup"), db.connect() as conn:
        u = conn.execute("SELECT * FROM auth_lookup(%s)", (body.email.strip(),)).fetchone()
    attempt = _gate("password", auth.client_ip(request), email=body.email, user=u)
    with _db_required("one-time code check"), db.connect() as conn:
        row = conn.execute("SELECT * FROM setup_lookup(%s, %s)", (body.email, auth.signin_code_hash(body.code))).fetchone()
    _finish(attempt, bool(row), "one_time_code" if row else "wrong_one_time_code", "one-time code record")
    if not row:
        raise HTTPException(401, "wrong email or code")
    secret = auth.new_totp_secret()
    return {"setup_token": auth.setup_token(row, secret), "full_name": row["full_name"], "email": row["email"],
            "secret": secret, "otpauth_uri": auth.totp_uri(secret, row["email"])}


class SetupFinish(Code):
    password: str


@app.post("/auth/setup/finish")
def setup_finish(body: SetupFinish, request: Request, response: Response, claims=Depends(auth.setup_user)):
    """The new password and a code from the new authenticator -> both saved, the one-time code used up, signed in: all or nothing."""
    step = auth.totp_step(claims["totp"], body.code)
    if step is None:
        raise HTTPException(422, {"code": "wrong_code", "message": "That 6-digit code is not right"})
    ip = auth.client_ip(request)
    with _db_required("account set-up"), db.scoped(claims["clinic"], claims["sub"]) as conn:
        u = conn.execute("SELECT user_id, clinic_id, role, email, full_name FROM users WHERE user_id = %s", (claims["sub"],)).fetchone()
        why = auth.password_problem(body.password, u and u["email"], u and u["full_name"])
        if why:
            raise HTTPException(422, {"code": "password", "message": why})
        hashed = auth.hasher.hash(body.password)
        if not (conn.execute("SELECT setup_finish(%s, %s, %s) AS ok", (claims["code"], hashed, claims["totp"])).fetchone()["ok"]
                and conn.execute("SELECT totp_claim(%s) AS ok", (step,)).fetchone()["ok"]):
            raise HTTPException(409, "this one-time code was used already, replaced or ran out")
        raw, s = _open_session(conn, request, ip)
    return _signed_in(request, response, u, raw, s)


# ---------- one's own ----------

class NewPassword(BaseModel):
    current: str
    new: str


@app.post("/auth/password")
def change_password(body: NewPassword, request: Request, response: Response, user=Depends(auth.current_user)):
    """Change one's own password. The current one is asked again, with the same limits as at sign-in; every session ends."""
    with _db_required("password lookup"), db.scoped(user["clinic"], user["sub"]) as conn:
        u = conn.execute("SELECT * FROM users WHERE user_id = %s", (user["sub"],)).fetchone()
    why = auth.password_problem(body.new, u["email"], u["full_name"]) or ("This is the password you have now" if body.new == body.current else None)
    if why:
        raise HTTPException(422, {"code": "password", "message": why})
    attempt = _gate("password", auth.client_ip(request), email=u["email"], user=u)
    if not auth.check_password(u["password_hash"], body.current):
        _finish(attempt, False, "wrong_password", "password failure record")
        raise HTTPException(422, {"code": "current", "message": "The current password is not right"})
    _finish(attempt, True, None, "password success record")
    hashed = auth.hasher.hash(body.new)
    with _db_required("password change"), db.scoped(user["clinic"], user["sub"]) as conn:
        if not conn.execute("SELECT auth_change_password(%s, %s) AS ok", (u["password_hash"], hashed)).fetchone()["ok"]:
            raise HTTPException(409, "your sign-in was changed meanwhile; nothing was saved")
    auth.clear_refresh_cookie(response, request)
    return {"changed": True}


@app.post("/auth/confirm")
def confirm(body: Code, request: Request, user=Depends(auth.current_user)):
    """The signed-in person's own 6-digit code again, before giving somebody access (auth.confirmed). Limits, single use and
    audit as at sign-in."""
    attempt = _gate("totp", auth.client_ip(request), user={"user_id": user["sub"], "clinic_id": user["clinic"]})
    with _db_required("code check"), db.scoped(user["clinic"], user["sub"]) as conn:
        u = conn.execute("SELECT mfa_secret FROM users WHERE user_id = %s", (user["sub"],)).fetchone()
        step = auth.totp_step(u["mfa_secret"], body.code)
        ok = (step is not None and conn.execute("SELECT totp_claim(%s) AS ok", (step,)).fetchone()["ok"]
              and conn.execute("SELECT session_confirm(%s) AS ok", (user["sid"],)).fetchone()["ok"])
        if ok:
            conn.execute("SELECT auth_finish(%s, true, NULL)", (attempt,))
    if not ok:
        _finish(attempt, False, "wrong_code", "code failure record")
        raise HTTPException(422, {"code": "wrong_code", "message": "Code not accepted: enter the newest one (each works once)"})
    return {"confirmed": True}
