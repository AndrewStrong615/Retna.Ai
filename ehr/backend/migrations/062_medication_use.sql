-- "He stopped it himself two months ago", "only in the right eye" (app/told_meds.py): the line stays on the medication list and says beside it, in the patient's words and with the
-- day they were said, that he does not use it now, or uses it differently. A later visit changes or clears it; nothing is told to the pharmacy.
ALTER TABLE medications
  ADD COLUMN use_kind      text CHECK (use_kind IN ('not using', 'differently')),
  ADD COLUMN use_words     text CHECK (imaging_text_ok(use_words, 2, 400)),
  ADD COLUMN use_on        date,                                  -- the clinic's day it was said
  ADD COLUMN use_by        uuid REFERENCES users,
  ADD COLUMN use_encounter uuid,                                  -- the visit it was said at
  ADD CONSTRAINT medication_use_visit FOREIGN KEY (use_encounter, clinic_id) REFERENCES encounters (encounter_id, clinic_id),
  ADD CONSTRAINT medication_use_whole CHECK (num_nonnulls(use_kind, use_words, use_on, use_by) IN (0, 4) AND (use_kind IS NOT NULL OR use_encounter IS NULL));
