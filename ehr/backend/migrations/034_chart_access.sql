-- "Who opened this patient's chart?" (GET /patients/{id}/access) looks audit rows up by the record they name.
CREATE INDEX audit_logs_record ON audit_logs (clinic_id, table_name, record_id);
