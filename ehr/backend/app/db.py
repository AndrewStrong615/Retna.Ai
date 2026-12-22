"""One Postgres transaction per request, scoped to the caller's clinic.

set_config(..., true) is transaction-local, so the tenant can never leak to the next request that reuses a
pooled connection: it ends with the transaction. RLS policies read it via current_clinic().
Connections come from a pool (opening a new Postgres connection per request cost ~20 ms; bench.py).
"""
import datetime as dt
from contextlib import contextmanager

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from . import config

_pools: dict[str, ConnectionPool] = {}


def pool(url=None) -> ConnectionPool:
    url = url or config.DATABASE_URL   # the API's role; the billing worker passes its own (config.WORKER_DATABASE_URL)
    if url not in _pools:   # keyed by URL: tests point config at a fresh database
        _pools[url] = ConnectionPool(url, min_size=1, max_size=10, kwargs={"row_factory": dict_row}, open=True)
    return _pools[url]


def close_all():
    while _pools:
        _pools.popitem()[1].close()


@contextmanager
def connect(url=None):
    """A pooled connection with no clinic set (RLS shows nothing; login's auth_lookup, the worker's claim_jobs_due)."""
    with pool(url).connection() as conn:
        yield conn


@contextmanager
def scoped(clinic_id, user_id, url=None):
    """Yield a connection inside a transaction bound to one clinic and user."""
    with pool(url).connection() as conn, conn.transaction():
        conn.execute("SELECT set_config('app.clinic_id', %s, true), "
                     "set_config('app.user_id', %s, true)", (str(clinic_id), str(user_id)))
        # "today" is the clinic's day: current_date and ::date follow the session's TimeZone (ends with the transaction)
        conn.execute("SELECT set_config('TimeZone', time_zone, true) FROM clinics WHERE clinic_id = current_clinic()")
        yield conn


def today(conn) -> dt.date:
    """The clinic's date now, for Python code (the server's own dt.date.today() is usually UTC)."""
    return dt.datetime.now(conn.info.timezone).date()
