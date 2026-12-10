"""Settings from environment variables. No secret has a default."""
import os

DATABASE_URL = os.environ.get("DATABASE_URL", "")          # role ehr_app (RLS applies)
OWNER_DATABASE_URL = os.environ.get("OWNER_DATABASE_URL", "")  # migrations + seed only
JWT_SECRET = os.environ.get("JWT_SECRET", "")
ACCESS_MINUTES = 15   # short-lived session token
PENDING_MINUTES = 5   # token between password and MFA code
