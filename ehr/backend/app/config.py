"""Settings from environment variables. No secret has a default.

APP_MODE says what this server is for, and the API refuses combinations that would mislead:
- development: a developer's machine; mock AI and the test clearinghouse are fine.
- demo:        synthetic-data demonstration; same as development, every simulated part labelled.
- test:        automated tests (pytest, CI).
- production:  real patients. Refuses to start with the mock scribe, the stub clearinghouse, a weak JWT secret,
               or without AI_PHI_APPROVED=1 (the person deploying states that the AI vendor arrangement, e.g. a
               BAA, covers PHI; code cannot check a contract).
"""
import os

MODES = ("development", "demo", "test", "production")

DATABASE_URL = os.environ.get("DATABASE_URL", "")          # role ehr_app (RLS applies)
WORKER_DATABASE_URL = os.environ.get("WORKER_DATABASE_URL", "")  # role ehr_worker: billing worker only (RLS applies)
OWNER_DATABASE_URL = os.environ.get("OWNER_DATABASE_URL", "")  # migrations + seed only
JWT_SECRET = os.environ.get("JWT_SECRET", "")
ACCESS_MINUTES = 15   # short-lived session token
PENDING_MINUTES = 5   # token between password and MFA code

# Addresses allowed to tell the API the real client address in X-Forwarded-For (sign-in throttling counts per IP).
# Default: loopback, where the Next.js server that forwards /api/* runs. Behind a load balancer add its addresses
# (comma-separated IPs or CIDR ranges); "none" trusts no proxy. Production must set it explicitly (problems()).
TRUSTED_PROXIES = os.environ.get("TRUSTED_PROXIES", "127.0.0.1/32,::1/128")


DEV_PASSWORDS = ("ehr_app_dev", "ehr_worker_dev", "ehr_owner_dev")   # created by the migrations; development only


def dev_credentials(url: str) -> bool:
    """True if a database URL still uses a password the migrations ship with (public in this repository)."""
    return any(f":{p}@" in url for p in DEV_PASSWORDS)


def mode() -> str:
    m = os.environ.get("APP_MODE", "development")
    if m not in MODES:
        raise RuntimeError(f"APP_MODE must be one of {MODES}, not {m!r}")
    return m


def problems() -> list[str]:
    """Why this configuration must not serve requests (empty = fine). Checked at startup and by /status."""
    from . import clearinghouse, coding, scribe   # late: they import config
    out = []
    if len(JWT_SECRET) < 32:
        out.append("JWT_SECRET must be at least 32 characters")
    for check in (scribe.provider, clearinghouse.name, coding.resource):   # a typo is refused, not defaulted
        try:
            check()
        except (RuntimeError, ValueError, LookupError) as exc:
            out.append(str(exc))
    try:
        from . import auth
        auth._trusted()
    except ValueError as exc:
        out.append(f"TRUSTED_PROXIES is not a list of IP addresses / CIDR ranges: {exc}")
    if mode() == "production":
        if "TRUSTED_PROXIES" not in os.environ:
            out.append("production must set TRUSTED_PROXIES (the proxies in front of the API, or 'none'): "
                       "sign-in throttling counts per client address")
        if os.environ.get("SCRIBE_PROVIDER", "mock") == "mock":
            out.append("production cannot use the mock scribe (SCRIBE_PROVIDER=anthropic)")
        if os.environ.get("AI_PHI_APPROVED") != "1":
            out.append("production needs AI_PHI_APPROVED=1: confirm the AI vendor arrangement (BAA) covers PHI")
        if os.environ.get("CLEARINGHOUSE", "stub") == "stub":
            out.append("production cannot use the stub clearinghouse")
        if os.environ.get("CODING_RESOURCES", "demo") == "demo" or not coding.all_authoritative():
            out.append("production cannot use the demo coding subset or any set marked not authoritative "
                       "(CODING_RESOURCES)")
    return out
