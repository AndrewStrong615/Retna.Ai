-- The patient's preferred language and whether an interpreter is needed. NULL = not asked (never shown as "English" or "no").
ALTER TABLE patients ADD COLUMN language text CHECK (length(language) BETWEEN 1 AND 60), ADD COLUMN needs_interpreter boolean;
