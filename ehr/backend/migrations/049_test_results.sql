-- Results of tests in the physician's own words, whole sentences with the eye in them: "Pachymetry 510 right, 515 left." (app/test_results.py).
-- Until now a dictated gonioscopy, pachymetry, topography, ultrasound or Schirmer had no field and most were lost without a question.
ALTER TABLE clinical_findings ADD COLUMN test_results text;
