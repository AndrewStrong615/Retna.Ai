"""Read auditing. Writes are logged by database triggers (001_init.sql); reads cannot
fire triggers, so every query that returns PHI goes through read() below."""


def read(conn, table, rows, key):
    """Log one READ per returned record, in the same transaction, then return the rows."""
    if rows:
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id) "
                "VALUES (current_clinic(), current_app_user(), 'READ', %s, %s)",
                [(table, str(r[key])) for r in rows])
    return rows
