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
# Old-protocol review confirmations (bare ids in /sign `acknowledged`) cannot say WHICH value was confirmed, so a
# confirmation of "2+ NS" also signed "4+ NS". They are REFUSED by default, with or without a working draft. Only for a
# temporary migration of a client that cannot send `acknowledgements` yet: EHR_LEGACY_UNBOUND_ACK=1 honors them for
# visits that have no working draft of the current AI draft (the signed note records binding "legacy-unbound").
LEGACY_UNBOUND_ACK = os.environ.get("EHR_LEGACY_UNBOUND_ACK", "0") == "1"
ACCESS_MINUTES = 15   # short-lived session token
PENDING_MINUTES = 5   # token between password and MFA code

# Server-side sessions (Phase 0.4, migration 011). A session starts at the TOTP step and ends at logout, revocation,
# after SESSION_IDLE_MINUTES without the person working (background polls do not count), or SESSION_ABSOLUTE_HOURS
# after sign-in, whatever happens in between (refreshing never extends it). Activity is written to the database at
# most once per SESSION_ACTIVITY_WRITE_SECONDS per session, so idle is measured to within that much.
SESSION_IDLE_MINUTES = int(os.environ.get("SESSION_IDLE_MINUTES", "30"))
SESSION_ABSOLUTE_HOURS = int(os.environ.get("SESSION_ABSOLUTE_HOURS", "12"))
SESSION_ACTIVITY_WRITE_SECONDS = int(os.environ.get("SESSION_ACTIVITY_WRITE_SECONDS", "60"))
# A rotation whose answer never reached the browser (lost, delayed, tab suspended) can be retried with the same
# operation id for this long and gets the same new token (migration 013); later, the old token is reuse. 0 = off.
REFRESH_RECOVERY_SECONDS = int(os.environ.get("REFRESH_RECOVERY_SECONDS", "120"))
# The refresh token's cookie: HttpOnly (JavaScript never sees it), SameSite=Strict, sent only to the auth routes.
# REFRESH_COOKIE_PATH is the path the BROWSER uses: Next.js serves the API under /api, so /api/auth.
REFRESH_COOKIE = "aetheris_refresh"
REFRESH_COOKIE_PATH = os.environ.get("REFRESH_COOKIE_PATH", "/api/auth")


def cookie_secure() -> bool:
    """Secure cookies (HTTPS only): always in production; elsewhere only if COOKIE_SECURE=1 (local http works)."""
    v = os.environ.get("COOKIE_SECURE")
    return mode() == "production" if v is None else v == "1"

# Addresses allowed to tell the API the real client address in X-Forwarded-For (sign-in throttling counts per IP).
# Default: loopback, where the Next.js server that forwards /api/* runs. Behind a load balancer add its addresses
# (comma-separated IPs or CIDR ranges); "none" trusts no proxy. Production must set it explicitly (problems()).
TRUSTED_PROXIES = os.environ.get("TRUSTED_PROXIES", "127.0.0.1/32,::1/128")


# Imaging Center (Phase 2A). The store itself is chosen in app/storage.py (IMAGING_STORAGE=s3|local, IMAGING_S3_*).
IMAGING_MAX_BYTES = int(os.environ.get("IMAGING_MAX_BYTES", str(64 * 1024 * 1024)))   # one uploaded file
IMAGING_LINK_SECONDS = int(os.environ.get("IMAGING_LINK_SECONDS", "120"))   # signed image links
IMAGING_STALE_MINUTES = int(os.environ.get("IMAGING_STALE_MINUTES", "15"))  # 'uploading' this long -> 'failed'


# Ambient encounter sessions (app/ambient_ehr.py, migration 016). OFF by default; refused in production (not clinically
# validated). Read at request time so a test can switch it. The snapshot key encrypts the stored session state (pgcrypto);
# it has no default and must be at least 32 characters when the feature is on.
def ambient_enabled() -> bool:
    return os.environ.get("AMBIENT_ENABLED", "0") == "1"


def ambient_snapshot_key() -> str:
    return os.environ.get("AMBIENT_SNAPSHOT_KEY", "")


def ambient_retention_hours() -> int:
    return int(os.environ.get("AMBIENT_RETENTION_HOURS", "12"))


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
    if not 1 <= SESSION_IDLE_MINUTES <= 1440:
        out.append("SESSION_IDLE_MINUTES must be 1-1440")
    if not 1 <= SESSION_ABSOLUTE_HOURS <= 168 or SESSION_IDLE_MINUTES > SESSION_ABSOLUTE_HOURS * 60:
        out.append("SESSION_ABSOLUTE_HOURS must be 1-168 and at least the idle timeout")
    if not 0 <= SESSION_ACTIVITY_WRITE_SECONDS <= 300 or SESSION_ACTIVITY_WRITE_SECONDS >= SESSION_IDLE_MINUTES * 60:
        out.append("SESSION_ACTIVITY_WRITE_SECONDS must be 0-300 and shorter than the idle timeout")
    if not 0 <= REFRESH_RECOVERY_SECONDS <= 600:
        out.append("REFRESH_RECOVERY_SECONDS must be 0-600")
    from . import storage
    try:
        storage.backend()
    except storage.StorageError as exc:
        out.append(f"imaging storage: {exc}")
    if not 1 <= IMAGING_LINK_SECONDS <= 900:
        out.append("IMAGING_LINK_SECONDS must be 1-900")
    if ambient_enabled():
        if len(ambient_snapshot_key()) < 32:
            out.append("AMBIENT_ENABLED=1 needs AMBIENT_SNAPSHOT_KEY (at least 32 characters) to encrypt stored sessions")
        try:
            if not 1 <= ambient_retention_hours() <= 72:
                out.append("AMBIENT_RETENTION_HOURS must be 1-72")
        except ValueError:
            out.append("AMBIENT_RETENTION_HOURS must be a whole number of hours")
        if os.environ.get("AMBIENT_PROVIDER", "simulated") not in ("simulated", "anthropic"):
            out.append("AMBIENT_PROVIDER must be simulated or anthropic")
    if mode() == "production":
        if dev_credentials(DATABASE_URL):
            out.append("production cannot use the development password of ehr_app (it is public in this repository): set a "
                       "managed one (ALTER ROLE ehr_app PASSWORD ...) and put it in DATABASE_URL")
        if ambient_enabled():
            out.append("production cannot use AMBIENT_ENABLED=1: ambient sessions are not clinically validated")
        if os.environ.get("IMAGING_STORAGE", "local") != "s3" or not storage.describe()["production_ready"]:
            out.append("production needs IMAGING_STORAGE=s3 with server-side encryption (IMAGING_S3_SSE aws:kms or "
                       "AES256): the local folder store is for development only")
        if not cookie_secure():
            out.append("production cannot use COOKIE_SECURE=0: the refresh-token cookie must be HTTPS-only")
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
