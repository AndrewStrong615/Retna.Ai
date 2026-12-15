// Deterministic synthetic fixtures. Fictional people, fictional clinic. No real patient data.
import type { PatientFixture, PatientKey, Scenarios } from "./types";

export const TODAY = "2026-12-15";
export const CLINICIAN = { name: "Dr. Priya Raman", initials: "PR" };

export const defaultScenarios: Scenarios = {
  missingIntake: false, genFailure: false, staleRevision: false, noPriorImaging: false,
  saveFailure: false, signRejection: false, longText: false,
};

const mitchell: PatientFixture = {
  profile: {
    key: "mitchell", name: "Eleanor Mitchell", initials: "EM", age: 68, sex: "F", dob: "1958-03-09", mrn: "10482",
    reason: "Glaucoma follow-up", room: "Room 3", appointment: "09:30",
    allergies: [{ substance: "Penicillin", reaction: "rash" }],
    problems: [
      { text: "Primary open-angle glaucoma", eye: "OU", since: "2019" },
      { text: "Cataract, nuclear sclerosis, mild", eye: "OU", since: "2024" },
      { text: "Dry eye", eye: "OU", since: "2022" },
    ],
    medications: [
      { name: "Latanoprost 0.005%", eye: "OU", sig: "1 drop at bedtime", source: "Chart, confirmed 2026-06-16" },
      { name: "Lisinopril 10 mg", sig: "daily", source: "Patient list, 2026-06-16" },
      { name: "Atorvastatin 20 mg", sig: "daily", source: "Patient list, 2026-06-16" },
      { name: "Artificial tears", eye: "OU", sig: "as needed", source: "Chart, 2026-06-16" },
    ],
    lastVisit: {
      date: "2026-06-16", by: "Dr. Priya Raman", iop: { od: 18, os: 19 }, va: { od: "20/25", os: "20/25" },
      exam: { cornea_od: "Clear", cornea_os: "Clear", anterior_chamber_od: "Deep and quiet", anterior_chamber_os: "Deep and quiet", optic_nerve_od: "Cup-to-disc 0.65", optic_nerve_os: "Cup-to-disc 0.70" },
      summary: "POAG stable on latanoprost. Cup-to-disc 0.65 OD, 0.70 OS. Visual field stable. Return in 6 months.",
    },
    previousNote:
      "2026-06-16 · Dr. Priya Raman\nSubjective: no new symptoms; drops used nightly.\nExam: cornea clear OU. Anterior chamber deep and quiet OU. Cup-to-disc 0.65 OD, 0.70 OS.\nAssessment: Primary open-angle glaucoma OU, stable. IOP 18/19 mmHg.\nPlan: continue latanoprost OU at bedtime. Humphrey 24-2 field 2026-06-16 stable.\nFollow-up: 6 months.",
    notOnFile: ["Family history of glaucoma", "Pharmacy on file"],
    confirmedAbsent: ["Tobacco use (confirmed 2026-06-16)", "Prior eye surgery (confirmed 2026-06-16)"],
  },
  measurements: {
    va: { od: "20/25", os: "20/20" }, iop: { od: 16, os: 17 }, pupils: "Round, reactive OU; no RAPD",
    dilation: "Dilated 09:12", intake: "complete", by: "Tech J. Alvarez", at: "09:05",
  },
  trend: [
    { date: "2024-12-10", od: 21, os: 22 }, { date: "2025-06-17", od: 20, os: 20 }, { date: "2025-12-09", od: 19, os: 20 },
    { date: "2026-06-16", od: 18, os: 19 }, { date: "2026-12-15", od: 16, os: 17 },
  ],
  script: [
    { id: 0, startAt: 0, latency: 2, text: "Eleanor Mitchell, sixty-eight, glaucoma follow-up. No new symptoms, drops used every night in both eyes.",
      provisional: "eleanor mitchell sixty eight glaucoma follow up no new symptoms drops used every night in" },
    { id: 1, startAt: 3, latency: 2, text: "Right eye: cornea clear, anterior chamber deep and quiet, cup to disc point six five.",
      provisional: "right eye cornea clear anterior chamber deep and quiet cup to disk point six" },
    { id: 2, startAt: 6, latency: 2, text: "Left eye: cornea clear, anterior chamber deep and quiet, cup to disc point seven.",
      provisional: "left eye cornea clear anterior chamber deep and quite cup to disk point" },
    { id: 3, startAt: 9, latency: 2, text: "Assessment: primary open-angle glaucoma both eyes, pressure at target, optic nerves stable. Continue latanoprost both eyes at bedtime.",
      provisional: "assessment primary open angle glaucoma both eyes pressure at target optic nerves" },
    { id: 4, startAt: 12, latency: 2, text: "Return in about six months, maybe four if the field looks worse.",
      provisional: "return in about six months maybe for if the field" },
    { id: 5, startAt: 15, latency: 5, text: "Repeat the visual field before the next visit.",
      provisional: "repeat the visual field before the" },
  ],
  draft: {
    fields: {
      cornea_od: { value: "Clear", source: "dictation", evidence: [1] },
      cornea_os: { value: "Clear", source: "dictation", evidence: [2] },
      anterior_chamber_od: { value: "Deep and quiet", source: "dictation", evidence: [1] },
      anterior_chamber_os: { value: "Deep and quiet", source: "dictation", evidence: [2] },
      lens_od: { value: null, source: "dictation", evidence: [] },
      lens_os: { value: null, source: "dictation", evidence: [] },
      optic_nerve_od: { value: "Cup-to-disc 0.65", source: "dictation", evidence: [1] },
      optic_nerve_os: { value: "Cup-to-disc 0.70", source: "dictation", evidence: [2] },
      macula_od: { value: null, source: "dictation", evidence: [] },
      macula_os: { value: null, source: "dictation", evidence: [] },
      assessment: { value: "Primary open-angle glaucoma, both eyes. Pressure at target (OD 16, OS 17 mmHg). Optic nerves stable.", source: "assistant", evidence: [3] },
      plan: { value: "Continue latanoprost 0.005% at bedtime, both eyes. Repeat visual field before the next visit.", source: "dictation", evidence: [3, 5] },
      follow_up: { value: "6 months", source: "dictation", evidence: [4] },
    },
    review: [{
      id: "follow_up_unclear", field: "follow_up",
      message: "Return interval unclear: dictated as “about six months, maybe four”.",
      why: "The dictation gives two intervals and a condition (“if the field looks worse”). Only you can decide which one the note should say.",
      choices: [{ label: "Keep 6 months", value: "6 months" }, { label: "Use 4 months", value: "4 months" }, { label: "Remove follow-up", value: null }],
    }],
  },
  studies: [
    { id: "od-2026-12-15", eye: "OD", date: "2026-12-15", label: "OCT optic nerve", cup: 0.66 },
    { id: "od-2026-06-16", eye: "OD", date: "2026-06-16", label: "OCT optic nerve", cup: 0.64 },
    { id: "od-2025-06-17", eye: "OD", date: "2025-06-17", label: "OCT optic nerve", cup: 0.62 },
    { id: "od-undated", eye: "OD", date: null, label: "Optic nerve photo (date missing)", cup: 0.6 },
    { id: "os-2026-12-15", eye: "OS", date: "2026-12-15", label: "OCT optic nerve", cup: 0.7 },
    { id: "os-2026-06-16", eye: "OS", date: "2026-06-16", label: "OCT optic nerve", cup: 0.69 },
  ],
};

const okafor: PatientFixture = {
  profile: {
    key: "okafor", name: "Marcus Okafor", initials: "MO", age: 54, sex: "M", dob: "1972-08-21", mrn: "10517",
    reason: "Annual diabetic eye exam", room: "Room 5", appointment: "10:15",
    allergies: [{ substance: "Sulfonamides", reaction: "hives" }],
    problems: [
      { text: "Type 2 diabetes, no retinopathy", eye: "OU", since: "2018" },
      { text: "Myopia", eye: "OU", since: "2005" },
    ],
    medications: [
      { name: "Metformin 1000 mg", sig: "twice daily", source: "Patient list, 2026-01-12" },
      { name: "Empagliflozin 10 mg", sig: "daily", source: "Patient list, 2026-01-12" },
    ],
    lastVisit: { date: "2025-12-04", by: "Dr. Priya Raman", iop: { od: 15, os: 15 }, va: { od: "20/20", os: "20/25" }, exam: { cornea_od: "Clear", cornea_os: "Clear", macula_od: "Flat, no retinopathy", macula_os: "Flat, no retinopathy" }, summary: "No diabetic retinopathy. Return in 12 months." },
    previousNote:
      "2025-12-04 · Dr. Priya Raman\nExam: cornea clear OU. Macula flat OU. No diabetic retinopathy.\nAssessment: Type 2 diabetes without retinopathy OU.\nPlan: glycemic control with PCP.\nFollow-up: 12 months.",
    notOnFile: ["Latest HbA1c result"],
    confirmedAbsent: ["Tobacco use (confirmed 2025-12-04)"],
  },
  measurements: { va: { od: "20/20", os: "20/25" }, iop: { od: 14, os: 15 }, pupils: "Round, reactive OU; no RAPD", dilation: "Dilated 10:30", intake: "complete", by: "Tech J. Alvarez", at: "10:22" },
  trend: [{ date: "2024-12-03", od: 15, os: 16 }, { date: "2025-12-04", od: 15, os: 15 }, { date: "2026-12-15", od: 14, os: 15 }],
  script: [
    { id: 0, startAt: 0, latency: 2, text: "Marcus Okafor, fifty-four, annual diabetic eye exam. No visual complaints.", provisional: "marcus okafor fifty four annual diabetic eye exam no visual" },
    { id: 1, startAt: 3, latency: 2, text: "Right eye: cornea clear, macula flat, no retinopathy.", provisional: "right eye cornea clear macula flat no" },
    { id: 2, startAt: 6, latency: 2, text: "Left eye: cornea clear, macula flat, no retinopathy.", provisional: "left eye cornea clear macular flat no" },
    { id: 3, startAt: 9, latency: 4, text: "Type 2 diabetes without retinopathy both eyes. Return in twelve months.", provisional: "type two diabetes without retinopathy both" },
  ],
  draft: {
    fields: {
      cornea_od: { value: "Clear", source: "dictation", evidence: [1] }, cornea_os: { value: "Clear", source: "dictation", evidence: [2] },
      anterior_chamber_od: { value: null, source: "dictation", evidence: [] }, anterior_chamber_os: { value: null, source: "dictation", evidence: [] },
      lens_od: { value: null, source: "dictation", evidence: [] }, lens_os: { value: null, source: "dictation", evidence: [] },
      optic_nerve_od: { value: null, source: "dictation", evidence: [] }, optic_nerve_os: { value: null, source: "dictation", evidence: [] },
      macula_od: { value: "Flat, no retinopathy", source: "dictation", evidence: [1] }, macula_os: { value: "Flat, no retinopathy", source: "dictation", evidence: [2] },
      assessment: { value: "Type 2 diabetes without retinopathy, both eyes.", source: "assistant", evidence: [3] },
      plan: { value: "Routine monitoring. Glycemic control with primary care.", source: "previous", evidence: [] },
      follow_up: { value: "12 months", source: "dictation", evidence: [3] },
    },
    review: [],
  },
  studies: [
    { id: "od-2026-12-15", eye: "OD", date: "2026-12-15", label: "Macula photo", cup: 0.35 },
    { id: "od-2025-12-04", eye: "OD", date: "2025-12-04", label: "Macula photo", cup: 0.35 },
    { id: "os-2026-12-15", eye: "OS", date: "2026-12-15", label: "Macula photo", cup: 0.36 },
    { id: "os-2025-12-04", eye: "OS", date: "2025-12-04", label: "Macula photo", cup: 0.36 },
  ],
};

const FIXTURES: Record<PatientKey, PatientFixture> = { mitchell, okafor };

/** Fixture for a patient; `longText` swaps in an unusually long name and medication list to stress the layout. */
export function getPatient(key: PatientKey, longText = false): PatientFixture {
  const f = FIXTURES[key];
  if (!longText) return f;
  return {
    ...f,
    profile: {
      ...f.profile,
      name: key === "mitchell" ? "Eleanor Maria-Josephine Mitchell-Featherstonehaugh" : f.profile.name,
      medications: [
        ...f.profile.medications,
        ...Array.from({ length: 8 }, (_, i) => ({ name: `Synthetic medication ${i + 1} with a deliberately very long product name 500 mg extended release`, sig: "twice daily with food", source: "Patient list, 2026-06-16" })),
      ],
    },
  };
}

export const EXAM_ROWS: { key: string; label: string }[] = [
  { key: "cornea", label: "Cornea" }, { key: "anterior_chamber", label: "Anterior chamber" }, { key: "lens", label: "Lens" },
  { key: "optic_nerve", label: "Optic nerve" }, { key: "macula", label: "Macula" },
];
