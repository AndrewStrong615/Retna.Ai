-- 026: the report a specialist sends back is filed with its referral, as a study of kind 'outside_report' (a PDF, or photos
-- of the pages), so it has everything images have: storage, signed links, history, and the list of what nobody has read.
ALTER TABLE imaging_studies DROP CONSTRAINT imaging_studies_kind_check;
ALTER TABLE imaging_studies ADD CONSTRAINT imaging_studies_kind_check
  CHECK (kind IN ('oct_macula', 'oct_nerve', 'fundus_photo', 'visual_field', 'outside_report'));
ALTER TABLE imaging_instances DROP CONSTRAINT imaging_instances_format_check;
ALTER TABLE imaging_instances ADD CONSTRAINT imaging_instances_format_check CHECK (format IN ('dicom', 'jpeg', 'png', 'pdf'));
ALTER TABLE imaging_instances DROP CONSTRAINT imaging_instances_content_type_check;
ALTER TABLE imaging_instances ADD CONSTRAINT imaging_instances_content_type_check
  CHECK (content_type IN ('application/dicom', 'image/jpeg', 'image/png', 'application/pdf'));
ALTER TABLE tasks ADD COLUMN report_study_id uuid,
  ADD FOREIGN KEY (report_study_id, clinic_id) REFERENCES imaging_studies (study_id, clinic_id);
CREATE INDEX tasks_report ON tasks (report_study_id) WHERE report_study_id IS NOT NULL;
