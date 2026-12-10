"""Password + TOTP login with JWTs. MFA is forced for every account.

Flow: POST /auth/login (email, password) -> a 5-minute "pending" token that only the
/auth/mfa/* routes accept. First login: /auth/mfa/enroll returns a TOTP secret for an
authenticator app. Then /auth/mfa/verify (6-digit code) -> a 15-minute "access" token.

Throttling and replay protection (Phase 0.3, migration 010; the policy and its numbers are in that migration):
every attempt is reserved in PostgreSQL (auth_gate) BEFORE the password or code is checked, in its own committed
transaction, and finished once (auth_finish). Shared by all API instances; no Redis, no process memory. If the
database cannot be reached the attempt fails (503): there is no path that signs in without the check.
An accepted TOTP code is recorded as its 30-second step (totp_claim) and never accepted again.
"""
import datetime as dt
import hmac
import ipaddress
import time

import jwt
import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import config

hasher = PasswordHasher()  # argon2id
bearer = HTTPBearer(auto_error=False)
DUMMY_HASH = hasher.hash("timing-equalizer")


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


def issue(user, scope):
    minutes = config.ACCESS_MINUTES if scope == "access" else config.PENDING_MINUTES
    now = dt.datetime.now(dt.timezone.utc)
    claims = {"sub": str(user["user_id"]), "clinic": str(user["clinic_id"]),
              "role": user["role"], "scope": scope,
              "iat": now, "exp": now + dt.timedelta(minutes=minutes)}
    return jwt.encode(claims, _secret(), algorithm="HS256")


def _claims(creds: HTTPAuthorizationCredentials | None, scope):
    if creds is None:
        raise HTTPException(401, "missing token")
    try:
        c = jwt.decode(creds.credentials, _secret(), algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "invalid or expired token")
    if c.get("scope") != scope:
        raise HTTPException(401, "MFA required" if scope == "access" else "wrong token")
    return c


def pending_user(creds=Depends(bearer)):
    return _claims(creds, "mfa_pending")


def current_user(creds=Depends(bearer)):
    return _claims(creds, "access")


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
