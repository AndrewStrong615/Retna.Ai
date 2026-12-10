"""One Postgres transaction per request, scoped to the caller's clinic.

set_config(..., true) is transaction-local, so the tenant can never leak to the
next request that reuses the connection. RLS policies read it via current_clinic().
"""
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row

from . import config


def connect():
    return psycopg.connect(config.DATABASE_URL, row_factory=dict_row)


@contextmanager
def scoped(clinic_id, user_id):
    """Yield a connection inside a transaction bound to one clinic and user."""
    with connect() as conn, conn.transaction():
        conn.execute("SELECT set_config('app.clinic_id', %s, true), "
                     "set_config('app.user_id', %s, true)", (str(clinic_id), str(user_id)))
        yield conn
