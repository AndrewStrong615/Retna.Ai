"""Password + TOTP login with JWTs. MFA is forced for every account.

Flow: POST /auth/login (email, password) -> a 5-minute "pending" token that only the
/auth/mfa/* routes accept. First login: /auth/mfa/enroll returns a TOTP secret for an
authenticator app. Then /auth/mfa/verify (6-digit code) -> a 15-minute "access" token.
"""
import datetime as dt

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
    return bool(secret) and pyotp.TOTP(secret).verify(code, valid_window=1)


def totp_uri(secret, email):
    return pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name="Aetheris EHR")
