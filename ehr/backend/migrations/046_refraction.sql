-- Glasses measurements (refraction), one line per eye in one written form: "-2.25 -0.50 x 090 add +2.00 20/20" (app/refraction.py).
-- Until now a dictated refraction had no field and was lost without a question.
ALTER TABLE clinical_findings ADD COLUMN refraction_od text, ADD COLUMN refraction_os text;
