"""Password + TOTP login with JWTs. MFA is forced for every account.

Flow: POST /auth/login (email, password) -> a 5-minute "pending" token that only the
/auth/mfa/* routes accept. First login: /auth/mfa/enroll returns a TOTP secret for an
authenticator app. Then /auth/mfa/verify (6-digit code) -> a 15-minute "access" token.

Throttling and replay protection (Phase 0.3, migration 010; the policy and its numbers are in that migration):
every attempt is reserved in PostgreSQL (auth_gate) BEFORE the password or code is checked, in its own committed
transaction, and finished once (auth_finish). Shared by all API instances; no Redis, no process memory. If the
database cannot be reached the attempt fails (503): there is no path that signs in without the check.
An accepted TOTP code is recorded as its 30-second step (totp_claim) and never accepted again.

Sessions (Phase 0.4, migration 011): the TOTP step starts a server-side session in the same transaction that claims
the code. The access JWT names its session ("sid"), and EVERY request that presents one is checked against the session
in PostgreSQL (current_user -> session_check): revoked, idle, past its absolute lifetime or the user disabled -> 401,
database unreachable -> 503. A refresh token (256 random bits, only its sha256 stored) lives in an HttpOnly cookie and
is rotated on every refresh (POST /auth/refresh); a rotated token presented again revokes the session.

Accounts (migration 042, app/staff.py): an administrator adds or resets an account and hands over a one-time code; until it is
used the account has no password at all, so check_password refuses everything.
"""
import base64
import datetime as dt
import hashlib
import hmac
import ipaddress
import logging
import re
import secrets
import time
from contextlib import contextmanager

import jwt
import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
import psycopg
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import config, db

hasher = PasswordHasher()  # argon2id
bearer = HTTPBearer(auto_error=False)
DUMMY_HASH = hasher.hash("timing-equalizer")
log = logging.getLogger("aetheris.auth")

UNAVAILABLE = "sign-in is unavailable; try again shortly"
SESSION_ENDED = "session ended; sign in again"
# Database failures that mean "the database cannot answer right now", not "the code is wrong": no connection or pool
# timeout, server shutting down, lock or statement timeout, deadlock / serialization failure (all OperationalError),
# a client-side broken connection (InterfaceError) and a failover to a read-only server. Sign-in and session checks
# answer these with 503 and never a token or access. Anything else (a programming error, a missing grant, a uniqueness
# violation) is NOT turned into 503: it propagates as a 500, which also grants nothing.
DB_UNAVAILABLE = (psycopg.OperationalError, psycopg.InterfaceError, psycopg.errors.ReadOnlySqlTransaction)


@contextmanager
def db_required(step):
    """Wrap one database step of authentication. Unavailable database -> 503 with fixed words (no SQL, no exception
    text); the log gets the step and the exception class only."""
    try:
        yield
    except DB_UNAVAILABLE as exc:
        log.error("auth: database unavailable at %s (%s); refused", step, type(exc).__name__)
        raise HTTPException(503, UNAVAILABLE, headers={"Retry-After": "30"}) from None


def check_password(stored_hash, password):
    """Constant work whether or not the user exists (no email enumeration by timing)."""
    try:
        return hasher.verify(stored_hash or DUMMY_HASH, password) and stored_hash is not None
    except VerifyMismatchError:
        return False


def _secret():
    """Never sign or accept tokens with an empty or short key (an empty HMAC key would make tokens forgeable)."""
    if len(config.JWT_SECRET) < 32:
        raise HTTPException(500, "server misconfigured: JWT_SECRET must be at least 32 characters")
    return config.JWT_SECRET


def issue(user, scope, session_id=None, not_after=None):
    """A signed JWT. Access tokens need their session id and never outlive the session's absolute expiry."""
    minutes = config.ACCESS_MINUTES if scope == "access" else config.PENDING_MINUTES
    now = dt.datetime.now(dt.timezone.utc)
    exp = now + dt.timedelta(minutes=minutes)
    if scope == "access":
        if session_id is None:
            raise ValueError("an access token needs its session")
        if not_after is not None:
            exp = min(exp, not_after)
    claims = {"sub": str(user["user_id"]), "clinic": str(user["clinic_id"]),
              "role": user["role"], "scope": scope,
              "iat": now, "exp": exp}
    if session_id is not None:
        claims["sid"] = str(session_id)
    if scope == "mfa_pending":
        claims["pw"] = _password_mark(user["password_hash"])
    return jwt.encode(claims, _secret(), algorithm="HS256")


def _password_mark(password_hash):
    return hmac.new(_secret().encode(), b"aetheris password mark|" + (password_hash or "").encode(), hashlib.sha256).hexdigest()[:32]


def same_password(claims, user):
    """Was this password-step token made with the password the account has now? If not, it opens nothing: whoever knew the old
    password could otherwise set up their own authenticator in the minutes after an administrator reset the account."""
    return bool(user and user["password_hash"]) and hmac.compare_digest(claims.get("pw", ""), _password_mark(user["password_hash"]))


def decode(token, verify_exp=True):
    return jwt.decode(token, _secret(), algorithms=["HS256"], options={"verify_exp": verify_exp})


def _claims(creds: HTTPAuthorizationCredentials | None, scope):
    if creds is None:
        raise HTTPException(401, "missing token")
    try:
        c = decode(creds.credentials)
    except jwt.PyJWTError:
        raise HTTPException(401, "invalid or expired token")
    if c.get("scope") != scope:
        raise HTTPException(401, "MFA required" if scope == "access" else "wrong token")
    return c


def pending_user(creds=Depends(bearer)):
    return _claims(creds, "mfa_pending")


# A request the page makes on its own (a poll that refreshes counts or a list) sends this header; it does not count as
# the person working, so it never keeps an unattended session alive. Faking it can only shorten one's own session.
BACKGROUND_HEADER = "x-aetheris-background"


def current_user(request: Request, creds=Depends(bearer)):
    """The signed access token AND its live server-side session. Nothing in the token is trusted about the session:
    the database says whether it is still open (logout, revocation, idle, absolute lifetime, disabled user) and whether
    the role and clinic the token names are still the user's (migration 012): a demoted user's old token is refused,
    so require_role below only ever sees a role the database confirmed for this request."""
    c = _claims(creds, "access")
    if not c.get("sid"):
        raise HTTPException(401, SESSION_ENDED)   # a token from before sessions existed
    activity = request.headers.get(BACKGROUND_HEADER) != "1"
    with db_required("session check"), db.connect() as conn:
        why = conn.execute("SELECT session_check(%s, %s, %s, %s, %s, make_interval(secs => %s)) AS why",
                           (c["sid"], c["sub"], c["clinic"], c.get("role"), activity,
                            config.SESSION_ACTIVITY_WRITE_SECONDS)).fetchone()["why"]
    if why is not None:
        raise HTTPException(401, SESSION_ENDED)
    return c


CONFIRM_MINUTES = 15


def confirmed(user=Depends(current_user)):
    """For what gives somebody access (a new account, a one-time code, a role): this session entered a 6-digit code in the last
    15 minutes, at sign-in or since (POST /auth/confirm). 428, not 401 or 403: nobody is signed out and nothing is forbidden."""
    with db_required("confirmation check"), db.scoped(user["clinic"], user["sub"]) as conn:
        ok = conn.execute("SELECT session_confirmed(%s, make_interval(mins => %s)) AS ok", (user["sid"], CONFIRM_MINUTES)).fetchone()["ok"]
    if not ok:
        raise HTTPException(428, {"code": "confirm", "message": "enter the 6-digit code from your own authenticator app first"})
    return user


# ---------- one-time codes ----------

CODE_LETTERS = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"   # no I, L, O, U: they are read as 1, 1, 0, V


def new_signin_code():
    """12 characters, 60 random bits, as K7QM-3XRD-9FTW. Guesses are limited like passwords (auth_gate)."""
    c = "".join(secrets.choice(CODE_LETTERS) for _ in range(12))
    return f"{c[:4]}-{c[4:8]}-{c[8:]}"


def signin_code_hash(code: str) -> bytes:
    """With the server's key: 60 bits could be searched by someone who holds a copy of the database, not without the key."""
    plain = re.sub(r"[\s-]", "", code).upper().translate(str.maketrans("ILO", "110"))
    return hmac.new(_secret().encode(), b"aetheris one-time code|" + plain.encode(errors="replace"), hashlib.sha256).digest()


def setup_token(row, secret):
    """Who may finish setting up which account, for 15 minutes. The secret is the one this browser was just shown."""
    now = dt.datetime.now(dt.timezone.utc)
    return jwt.encode({"sub": str(row["user_id"]), "clinic": str(row["clinic_id"]), "scope": "setup", "code": str(row["code_id"]),
                       "totp": secret, "iat": now, "exp": now + dt.timedelta(minutes=15)}, _secret(), algorithm="HS256")


def setup_user(creds=Depends(bearer)):
    return _claims(creds, "setup")


def password_problem(password, *about):
    """Why this password is too easy, or None. about: the person's email and name."""
    low = password.lower()
    if len(password) < 12:
        return "The password needs at least 12 characters"
    if len(password) > 200:
        return "The password is longer than 200 characters"
    if len(set(low)) < 5:
        return "The password repeats the same few characters"
    words = [w for a in about if a for w in re.split(r"[^a-z0-9]+", a.lower().split("@")[0]) if len(w) > 3]
    rest = low
    for w in [*words, "password", "aetheris", "123456789", "qwertyuiop", "1234", "qwerty", "welcome", "clinic"]:
        rest = rest.replace(w, "")
    return "The password is too easy to guess: use a few words that have nothing to do with you or the clinic" if len(rest) < 6 else None


# ---------- refresh tokens ----------

def new_refresh_token():
    """(token for the cookie, sha256 for the database). 256 bits from the OS's secure generator."""
    raw = secrets.token_urlsafe(32)
    return raw, token_hash(raw)


# A rotation operation's id (header X-Aetheris-Refresh-Op): 128-512 bits, base64url, chosen by the web app.
REFRESH_OP = re.compile(r"[A-Za-z0-9_-]{22,86}")


def successor_token(old: str, op: str) -> str:
    """The token that replaces `old` in the rotation named `op` (migration 013). Derived, not drawn: HMAC with the
    server's key over both, so a retry of the same rotation (same old cookie, same op id) yields the same successor
    and the database can tell it apart from a replay. Without the key nobody can compute it from the old token.
    Same format and strength as new_refresh_token (256 bits, base64url)."""
    key = hmac.new(_secret().encode(), b"aetheris refresh successor v1", hashlib.sha256).digest()
    mac = hmac.new(key, old.encode() + b"\0" + op.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).rstrip(b"=").decode()


def token_hash(raw: str) -> bytes:
    # A plain hash is enough: the token is 256 random bits, so it cannot be guessed back from a leaked hash.
    return hashlib.sha256(raw.encode()).digest()


# One cookie NAME per refresh token (aetheris_refresh_<16 hex>, derived from the token; migration 013). A browser stores
# cookies by name, so the answer of an old rotation that arrives late (held on the network while another tab already
# rotated again) adds its own cookie next to the newer one instead of overwriting it. The next refresh then sends both
# and the server uses the live one (session_refresh). Every answer that sets a token also deletes the refresh cookies
# its request carried, so normally exactly one is left. The bare name `aetheris_refresh` is still read and deleted.
MAX_REFRESH_COOKIES = 8   # more than this in one request is not a browser we made: read the first 8 only


def refresh_cookie_name(raw: str) -> str:
    return f"{config.REFRESH_COOKIE}_{hashlib.sha256(b'aetheris cookie name|' + raw.encode()).hexdigest()[:16]}"


def refresh_cookies(request) -> dict:
    """{name: token} of the refresh cookies this request carried (none for no request)."""
    p = config.REFRESH_COOKIE
    got = {k: v for k, v in (request.cookies.items() if request is not None else ())
           if v and (k == p or k.startswith(p + "_"))}
    return dict(list(got.items())[:MAX_REFRESH_COOKIES])


def set_refresh_cookie(response, raw, expires_at, request=None):
    """Store `raw` under its own name and delete the other refresh cookies the request carried."""
    name = refresh_cookie_name(raw)
    for old in refresh_cookies(request):
        if old != name:
            _delete(response, old)
    max_age = max(1, int((expires_at - dt.datetime.now(dt.timezone.utc)).total_seconds()))
    response.set_cookie(name, raw, max_age=max_age, path=config.REFRESH_COOKIE_PATH,
                        secure=config.cookie_secure(), httponly=True, samesite="strict")


def clear_refresh_cookie(response, request=None):
    """Delete every refresh cookie the request carried (and the bare name), with the attributes they were set with."""
    for name in {config.REFRESH_COOKIE, *refresh_cookies(request)}:
        _delete(response, name)


def _delete(response, name):
    response.delete_cookie(name, path=config.REFRESH_COOKIE_PATH,
                           secure=config.cookie_secure(), httponly=True, samesite="strict")


# Cookie-authenticated routes (refresh, logout) also require this header: a cross-site page cannot add it without a
# CORS preflight, which this API never answers (defence in depth on top of SameSite=Strict).
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "aetheris"


def require_csrf_header(request: Request):
    if request.headers.get(CSRF_HEADER) != CSRF_VALUE:
        raise HTTPException(403, "missing X-Requested-With: aetheris")


def require_role(*roles):
    def dep(user=Depends(current_user)):
        if user["role"] not in roles:
            raise HTTPException(403, "not allowed for role " + user["role"])
        return user
    return dep


def new_totp_secret():
    return pyotp.random_base32()


def totp_ok(secret, code):
    return totp_step(secret, code) is not None


def totp_step(secret, code, now=None):
    """The 30-second step whose code matches, or None. Same acceptance as pyotp's verify(valid_window=1) (the current
    step and one either side, for clock drift), but it says WHICH step matched, so that step can be recorded and
    never accepted again. All three candidates are compared, in constant time, whatever matches."""
    if not secret or not isinstance(code, str):
        return None
    totp = pyotp.TOTP(secret)
    step_now = int((time.time() if now is None else now) // totp.interval)
    found = None
    for step in (step_now - 1, step_now, step_now + 1):
        if hmac.compare_digest(totp.at(step * totp.interval), code) and found is None:
            found = step
    return found


def totp_uri(secret, email):
    return pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name="Aetheris EHR")


def _trusted():
    nets = []
    for part in config.TRUSTED_PROXIES.split(","):
        part = part.strip()
        if part and part.lower() != "none":
            nets.append(ipaddress.ip_network(part, strict=False))   # a typo raises (config.problems refuses it)
    return nets


def _ip(text):
    try:
        return ipaddress.ip_address(text.strip())
    except (ValueError, AttributeError):
        return None


def client_ip(request) -> str:
    """The client address that sign-in limits count. X-Forwarded-For is believed only when the connection comes from a
    trusted proxy (config.TRUSTED_PROXIES), and then read from the right: the first address that is not itself a
    trusted proxy is the client (entries further left are whatever the client sent, so they are never used).
    Never trusts a client-supplied header from an untrusted peer."""
    peer = request.client.host if request.client else ""
    addr = _ip(peer)
    if addr is None:
        return "peer:" + (peer or "unknown")          # e.g. a test client; still one bucket per peer
    nets = _trusted()
    if not any(addr in n for n in nets):
        return str(addr)
    hops = [h for h in ",".join(request.headers.getlist("x-forwarded-for")).split(",") if h.strip()]
    for hop in reversed(hops):
        a = _ip(hop)
        if a is None:
            break                                      # garbage: stop, use the last trusted hop we know
        if not any(a in n for n in nets):
            return str(a)
        addr = a
    return str(addr)
