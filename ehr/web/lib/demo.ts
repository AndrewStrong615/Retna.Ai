// Demo backend that runs in the browser (NEXT_PUBLIC_DEMO=1): the same endpoints as the FastAPI app,
// kept in localStorage with made-up patients. Used for the public demo site, which has no server.
// It mirrors backend/app (mock scribe, review checks, decision support, coding checks, claim policy) in
// simplified form; it has none of the real safeguards (RLS, audit log, real MFA): there is nothing to protect.
const KEY = "aetheris-demo-v2";
const pad = (n: number) => String(n).padStart(2, "0");
const ymd = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const today = () => ymd(new Date());
const addDays = (n: number, from = new Date()) => { const d = new Date(from); d.setDate(d.getDate() + n); return d; };
const now = () => new Date().toISOString();
const uid = () => (crypto.randomUUID ? crypto.randomUUID() : Math.random().toString(16).slice(2) + Date.now().toString(16));

type Row = Record<string, any>;
import { doneToday, NEEDS_DRUG } from "./encounter/treatments";
import { DEMO_SERVICES, demoCodes } from "./demo_codes";
import { find, near } from "./demo_patients";
type Db = Record<"patients" | "encounters" | "appointments" | "eligibility" | "allergies" | "medications" | "problems" |
  "notes" | "tasks" | "recalls" | "claims", Row[]> & { findings: Record<string, Row>; meta?: { days: string[]; rules?: Row }; payments?: Row[]; treatments?: Row[]; asked?: Row[] };
const USERS = ["provider", "technician", "frontdesk", "biller", "admin"].map((r) => ({
  user_id: "u-" + r, email: `${r}@demo.example`, role: r,
  full_name: { provider: "Dr. Demo Provider", technician: "Tia Technician", frontdesk: "Fran Frontdesk", biller: "Bo Biller", admin: "Ann Admin" }[r]!,
}));
const PROVIDER = "u-provider";

// ---- the made-up clinic ----
// Every patient, history entry and visit is fictional. Two layers:
//   1. PATIENTS: the chart of each fictional patient (allergies, medications, problems, earlier signed visits). Added
//      once per patient id, so a browser that already has the demo keeps everything it created and gains new patients.
//   2. TODAY: a clinic day for the browser's LOCAL date (arrivals, finished intakes, one signed visit, later bookings).
//      Added once per date (db.meta.days), so coming back tomorrow (or after a week) opens a full clinic again, while
//      earlier days' visits, notes and claims stay in each chart. A patient who already has a visit or booking today
//      (made by hand in this browser) is skipped, so nothing is duplicated or overwritten.
// Production never runs this file: it is the in-browser backend of NEXT_PUBLIC_DEMO=1 only.
type Hist = { days: number; reason: string; findings: Row; codes?: [string, string, string][]; secs?: number };
type Pt = { id: string; first: string; last: string; dob: string; sex: string; insured?: boolean; language?: string; needs_interpreter?: boolean;
  allergies?: [string, string, string][]; meds?: [string, string, string][]; problems?: [string, string, string][]; history?: Hist[] };
const PATIENTS: Pt[] = [
  { id: "p0", first: "Ada", last: "Synthetic", dob: "1957-03-14", sex: "F", allergies: [["sulfa", "rash", "moderate"]],
    meds: [["latanoprost 0.005%", "OU", "1 drop qHS"]], problems: [["H40.1130", "Primary open-angle glaucoma, stage unspecified", "OU"]],
    history: [{ days: 91, reason: "glaucoma follow-up", secs: 52, codes: [["H40.1130", "Primary open-angle glaucoma, stage unspecified", "OU"]],
      findings: { va_sc_od: "20/25", va_sc_os: "20/30", iop_od: 19, iop_os: 18, optic_nerve_od: "0.6 cup, intact rim", optic_nerve_os: "0.65 cup, intact rim",
        assessment_text: "POAG OU, stable", plan_text: "continue latanoprost OU qHS, return 3 months" } },
      ...([[182, 17, 17], [274, 18, 15]] as const).map(([days, iop_od, iop_os]) => ({ days, reason: "glaucoma follow-up", secs: 50, findings: { va_sc_od: "20/25", va_sc_os: "20/30", iop_od, iop_os,
        assessment_text: "POAG OU, stable", plan_text: "continue latanoprost OU qHS, return 3 months" } }))] },
  { id: "p1", first: "Ben", last: "Placeholder", dob: "1949-11-02", sex: "M",
    meds: [["Albuterol inhaler", "NA", "as needed"], ["aflibercept 2 mg intravitreal", "OS", "every 6 weeks in clinic"]],
    problems: [["J45.909", "Asthma", "NA"], ["H35.3221", "Exudative AMD with active CNV", "OS"]],
    history: [{ days: 42, reason: "wet AMD injection visit", secs: 58, codes: [["H35.3221", "Exudative AMD with active choroidal neovascularization", "OS"]],
      findings: { va_sc_od: "20/30", va_sc_os: "20/70", iop_od: 15, iop_os: 17, macula_od: "drusen, no fluid", macula_os: "trace subretinal fluid; OCT CST 312 µm",
        assessment_text: "Exudative AMD OS, improving; dry AMD OD", plan_text: "aflibercept OS today, return 6 weeks with OCT" } }] },
  { id: "p2", first: "Cleo", last: "Mockridge", dob: "1968-06-21", sex: "F", allergies: [["penicillin", "hives", "moderate"]],
    meds: [["metformin 1000 mg", "NA", "twice daily"], ["lisinopril 10 mg", "NA", "daily"]],
    problems: [["E11.9", "Type 2 diabetes without complications (since 2011)", "NA"]],
    history: [{ days: 364, reason: "diabetic eye exam", secs: 61, codes: [["E11.9", "Type 2 diabetes without complications", "NA"]],
      findings: { va_sc_od: "20/20", va_sc_os: "20/25", iop_od: 16, iop_os: 16, macula_od: "flat, no edema", macula_os: "flat, no edema", periphery_od: "few dot hemorrhages", periphery_os: "flat, no hemorrhages",
        assessment_text: "Mild nonproliferative diabetic retinopathy OD, no macular edema OU; last A1c 7.8%", plan_text: "dilated exam yearly, return 12 months" } }] },
  { id: "p3", first: "Dev", last: "Fakeworth", dob: "1975-01-30", sex: "M", problems: [["H52.13", "Myopia, high (-6.00 OU)", "OU"]] },
  { id: "p4", first: "Eve", last: "Testova", dob: "1983-09-09", sex: "F", insured: false, meds: [["preservative-free artificial tears", "OU", "4 times daily"]],
    problems: [["H04.123", "Dry eye syndrome", "OU"]],
    history: [{ days: 196, reason: "dry eye", secs: 44, codes: [["H04.123", "Dry eye syndrome", "OU"]],
      findings: { va_sc_od: "20/20", va_sc_os: "20/20", cornea_od: "inferior punctate staining", cornea_os: "trace punctate staining", assessment_text: "Dry eye OU, TBUT 6 s",
        plan_text: "preservative-free tears OU qid, warm compresses, return 6 months" } }] },
  { id: "p5", first: "Gus", last: "Exampleton", dob: "1954-08-03", sex: "M",
    meds: [["tamsulosin 0.4 mg", "NA", "daily (floppy-iris risk at surgery)"], ["aspirin 81 mg", "NA", "daily"]],
    problems: [["H25.13", "Age-related nuclear cataract", "OU"]],
    history: [{ days: 380, reason: "annual eye exam", secs: 50, codes: [["H25.13", "Age-related nuclear cataract", "OU"]],
      findings: { va_sc_od: "20/40", va_sc_os: "20/25", iop_od: 16, iop_os: 15, lens_od: "2+ nuclear sclerosis", lens_os: "1+ nuclear sclerosis",
        assessment_text: "Nuclear cataract OU, OD worse", plan_text: "update glasses, return 12 months or sooner if glare worsens" } }] },
  { id: "p6", first: "Hana", last: "Samplewood", dob: "1960-05-27", sex: "F", allergies: [["codeine", "nausea", "mild"]],
    meds: [["prednisolone acetate 1%", "OD", "1 drop 4 times daily"], ["moxifloxacin 0.5%", "OD", "1 drop 4 times daily"]],
    problems: [["Z96.1", "Pseudophakia, cataract surgery yesterday", "OD"], ["H25.12", "Age-related nuclear cataract", "OS"]],
    history: [{ days: 15, reason: "pre-operative cataract visit", secs: 57, codes: [["H25.11", "Age-related nuclear cataract", "OD"]],
      findings: { va_sc_od: "20/80", va_sc_os: "20/30", iop_od: 15, iop_os: 15, lens_od: "3+ nuclear sclerosis", lens_os: "1+ nuclear sclerosis",
        assessment_text: "Visually significant cataract OD", plan_text: "phaco + IOL OD scheduled; post-op day 1 visit" } }] },
  { id: "p7", first: "Ivy", last: "Mockley", dob: "1945-12-11", sex: "F", meds: [["timolol 0.5%", "OU", "1 drop twice daily"]],
    problems: [["H40.013", "Open angle with borderline findings, low risk", "OU"]] },
  { id: "p8", first: "Lena", last: "Sampleton", dob: "1964-02-18", sex: "F", language: "Spanish", needs_interpreter: true },
  { id: "p9", first: "Omar", last: "Testwell", dob: "1951-07-07", sex: "M", allergies: [["povidone-iodine", "skin irritation", "mild"]],
    meds: [["AREDS2 vitamins", "NA", "twice daily"], ["faricimab 6 mg intravitreal", "OD", "every 8 weeks in clinic"], ["apixaban 5 mg", "NA", "twice daily"]],
    problems: [["H35.3211", "Exudative AMD with active CNV", "OD"], ["H35.3122", "Nonexudative AMD, intermediate dry stage", "OS"], ["I48.91", "Atrial fibrillation", "NA"]],
    history: [{ days: 56, reason: "wet AMD injection visit OD", secs: 63, codes: [["H35.3211", "Exudative AMD with active choroidal neovascularization", "OD"]],
      findings: { va_sc_od: "20/60", va_sc_os: "20/25", iop_od: 16, iop_os: 15, macula_od: "intraretinal fluid; OCT CST 344 µm", macula_os: "intermediate drusen, no fluid",
        assessment_text: "Exudative AMD OD, fluid decreasing; dry AMD OS", plan_text: "faricimab OD today, extend to 8 weeks, return with OCT" } }] },
];
// One clinic day. ago = minutes since arrival (intake = minutes since the technician finished; none = still in intake);
// later = minutes from now for a booking nobody has checked in yet; signed = seen and signed earlier today.
type Visit = { pid: string; reason: string; ago?: number; intake?: number; later?: number; signed?: boolean; tech?: Row };
const DAY: Visit[] = [
  { pid: "p7", reason: "glaucoma suspect, visual field review", ago: 150, intake: 135, signed: true, tech: { va_sc_od: "20/25", va_sc_os: "20/25", iop_od: 20, iop_os: 19 } },
  { pid: "p0", reason: "glaucoma follow-up", ago: 52, intake: 38, tech: { va_sc_od: "20/25", va_sc_os: "20/40", iop_od: 18, iop_os: 21, pupils_od: "PERRL", pupils_os: "PERRL, no APD" } },
  { pid: "p9", reason: "wet AMD injection visit OD", ago: 44, intake: 29, tech: { va_sc_od: "20/50", va_sc_os: "20/25", iop_od: 15, iop_os: 16, pupils_od: "PERRL", pupils_os: "PERRL" } },
  { pid: "p6", reason: "post-op day 1, cataract surgery OD", ago: 36, intake: 22, tech: { va_sc_od: "20/40", va_sc_os: "20/30", iop_od: 24, iop_os: 15 } },
  { pid: "p2", reason: "diabetic eye exam", ago: 30, intake: 14, tech: { va_sc_od: "20/20", va_sc_os: "20/30", iop_od: 16, iop_os: 17, pupils_od: "PERRL", pupils_os: "PERRL" } },
  { pid: "p5", reason: "cataract evaluation, glare driving at night", ago: 21, intake: 6, tech: { va_sc_od: "20/60", va_sc_os: "20/30", iop_od: 17, iop_os: 16 } },
  { pid: "p4", reason: "dry eye, burning OU", ago: 12 },
  { pid: "p3", reason: "new floaters OD", ago: 4 },
  { pid: "p1", reason: "wet AMD injection visit", later: 5 },     // at the front desk now: check-in, then intake (the demo's walk-through)
  { pid: "p8", reason: "new patient: blurry near vision", later: 40 },
];
const startOfToday = () => { const d = new Date(); d.setHours(0, 0, 0, 0); return d.getTime(); };
// a moment `min` minutes from now, kept inside today (a demo opened just after midnight still gets today's date)
const todayAt = (min: number, k: number) => new Date(Math.min(Math.max(Date.now() + min * 60000, startOfToday() + (k + 1) * 60000), startOfToday() + 86340000 - k * 60000)).toISOString();

function addPatient(db: Db, p: Pt) {
  if (db.patients.some((x) => x.patient_id === p.id)) return;
  db.patients.push({ patient_id: p.id, first_name: p.first, last_name: p.last, dob: p.dob, sex: p.sex, language: p.language ?? null, needs_interpreter: p.needs_interpreter ?? null, phone: `214-555-01${p.id.slice(1).padStart(2, "0")}`,
    insurance_payer_id: "DEMO-PAYER", insurance_member_id: p.insured === false ? null : "M-000-" + p.first, created_at: now() });
  const old = (d: number) => addDays(-d).toISOString();
  for (const [substance, reaction, severity] of p.allergies ?? [])
    db.allergies.push({ allergy_id: uid(), patient_id: p.id, substance, reaction, severity, source: "frontdesk", recorded_at: old(400) });
  for (const [name, eye, sig] of p.meds ?? [])
    db.medications.push({ med_id: uid(), patient_id: p.id, name, eye, sig, status: "active", erx_status: "n/a", source: "signed visit", recorded_at: old(120) });
  for (const [code, description, eye] of p.problems ?? [])
    db.problems.push({ problem_id: uid(), patient_id: p.id, code, description, eye, status: "active", source: "signed visit", recorded_at: old(400) });
  for (const h of p.history ?? []) {
    const at = old(h.days), e = { encounter_id: uid(), patient_id: p.id, provider_id: PROVIDER, date_of_service: ymd(addDays(-h.days)), status: "billed",
      chief_complaint: h.reason, created_at: at, signed_at: at, intake_done_at: at, physician_seconds: h.secs ?? 55, edits: 1, uncertain_count: 0 };
    db.encounters.push(e);
    db.findings[e.encounter_id] = h.findings;
    db.notes.push({ note_id: uid(), encounter_id: e.encounter_id, version: 1, kind: "signed", content: { findings: h.findings }, created_at: at, transcript: null });
  }
  if (p.id === "p0") db.recalls.push({ recall_id: uid(), patient_id: "p0", due_on: ymd(addDays(-1)), reason: "POAG OU, stable", status: "due", created_at: old(91) });
}

// Injections given: the last one at the demo's own earlier visit, the ones before typed in from another practice. Also added to a demo opened before this existed.
function seedTreatments(db: Db) {
  if (db.treatments) return;
  db.treatments = [];
  for (const [pid, eye, drug, days] of [["p1", "OS", "aflibercept 2 mg (Eylea)", [42, 84, 119]], ["p9", "OD", "faricimab (Vabysmo)", [56, 98, 126, 154]]] as [string, string, string, number[]][])
    days.forEach((d, i) => {
      const e = i ? undefined : db.encounters.find((x) => x.patient_id === pid && ["signed", "billed"].includes(x.status));
      db.treatments!.push({ treatment_id: uid(), patient_id: pid, encounter_id: e?.encounter_id ?? null, code: e ? "67028" : null, name: "Intravitreal injection", eye, drug, lot: null, done_on: e?.date_of_service ?? ymd(addDays(-d)),
        note: e ? null : "at the previous practice", source: e ? "signed visit" : "technician", recorded_by_name: e ? "Dr. Demo Provider" : "Demo Technician", recorded_at: now() });
    });
}

function seedToday(db: Db) {
  db.meta ??= { days: [] };
  const d = today();
  if (db.meta.days.includes(d)) return;
  for (const p of PATIENTS) addPatient(db, p);
  DAY.forEach((v, k) => {
    // someone booked or seen today already (in this browser) keeps that visit: no second one
    if (db.appointments.some((a) => a.patient_id === v.pid && ymd(new Date(a.starts_at)) === d) ||
      db.encounters.some((e) => e.patient_id === v.pid && e.date_of_service === d)) return;
    const arrive = v.later != null ? todayAt(v.later, k) : todayAt(-(v.ago ?? 0), k);
    const slot = new Date(arrive); slot.setMinutes(Math.floor(slot.getMinutes() / 15) * 15, 0, 0);
    const a = { appointment_id: uid(), patient_id: v.pid, provider_id: PROVIDER, starts_at: slot.toISOString(), reason: v.reason, status: "scheduled", encounter_id: null };
    db.appointments.push(a);
    if (v.later != null) return;
    const { encounter: e } = checkIn(db, a);
    e.created_at = arrive;
    if (v.tech) db.findings[e.encounter_id] = { ...v.tech };
    if (v.intake != null) Object.assign(e, { intake_done_at: todayAt(-v.intake, k), status: "in-progress" });
    if (v.signed) {
      const f = Object.assign(db.findings[e.encounter_id], { optic_nerve_od: "0.5 cup, healthy rim", optic_nerve_os: "0.55 cup, healthy rim", visual_fields: "full OU (24-2, reliable)",
        assessment_text: "Glaucoma suspect OU, low risk; fields full, pressure controlled on timolol", plan_text: "continue timolol OU bid, return 6 months with OCT nerve" });
      const at = todayAt(-(v.intake! - 10), k), dx = [{ code: "H40.013", description: "Open angle with borderline findings, low risk", eye: "OU" }];
      const billing = { visit_code: { code: "92014", description: "Eye exam, established patient", modifiers: [] }, procedures: [], diagnostics: [], icd10_codes: dx, ncci_flags: [] };
      db.notes.push({ note_id: uid(), encounter_id: e.encounter_id, version: 1, kind: "signed", transcript: null, created_at: at,
        content: { findings: f, billing, orders: [], medications: [], follow_up: "6 months", recalls_fulfilled: [], acknowledged: [], draft_simulated: true } });
      Object.assign(e, { status: "signed", signed_at: at, physician_seconds: 47, edits: 1, uncertain_count: 0 });
      db.claims.unshift({ claim_id: uid(), encounter_id: e.encounter_id, total_charges: total(billing).toFixed(2), cpt_codes: [billing.visit_code], icd10_codes: dx, clearinghouse_status: "queued",
        review_reasons: [], clearinghouse_ref: null, status_detail: null, created_at: at, created: Date.now(), environment: "test", coding_version: "demo-2026.1 (demo subset, not authoritative)" });
    }
  });
  db.meta.days.push(d);
}

function empty(): Db {
  return { patients: [], encounters: [], appointments: [], eligibility: [], allergies: [], medications: [], problems: [], notes: [], tasks: [], recalls: [], claims: [], findings: {}, meta: { days: [] } };
}
// Loaded on every call: adds today's clinic the first time the demo is used on a new local date (idempotent).
function load(): Db {
  let d: Db | null = null;
  try { const x = JSON.parse(localStorage.getItem(KEY) || ""); if (x.appointments) d = x; } catch { /* first visit */ }
  d ??= empty();
  const before = d.treatments ? d.meta?.days?.length ?? -1 : -2;
  seedToday(d); seedTreatments(d);
  if ((d.meta?.days.length ?? 0) !== before) save(d);
  return d;
}
function save(db: Db) { try { localStorage.setItem(KEY, JSON.stringify(db)); } catch { /* private mode: state lasts this page only */ } }

const b64 = (o: object) => btoa(JSON.stringify(o)).replace(/=+$/, "");
const tokenFor = (u: (typeof USERS)[number]) => `e30.${b64({ sub: u.user_id, role: u.role })}.demo`;
const who = (auth: string | null) => { try { return JSON.parse(atob(auth!.split(".")[1])); } catch { return null; } };
const fail = (msg: string, status = 400, detail?: any): never => { throw Object.assign(new Error(msg), { status, detail: detail ?? msg }); };
const need = (role: string, ...ok: string[]) => { if (!ok.includes(role)) fail("not allowed for this role", 403); };

// ---- de-identification (backend/app/deid.py, shortened) ----
const PATTERNS: [RegExp, string][] = [
  [/\b[\w.+-]+@[\w-]+\.[\w.-]+\b/gi, "[EMAIL]"], [/\bhttps?:\/\/\S+/gi, "[URL]"], [/\b\d{3}-\d{2}-\d{4}\b/g, "[SSN]"],
  [/(?:\+?1[\s.-]?)?\(?\b\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b/g, "[PHONE]"], [/\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b/g, "[DATE]"],
  [/\b\d{4}-\d{2}-\d{2}\b/g, "[DATE]"], [/\b\d{7,}\b/g, "[ID]"],
];
function mask(text: string, p: Row) {
  let out = text.replace(PATTERNS[0][0], PATTERNS[0][1]).replace(PATTERNS[1][0], PATTERNS[1][1]);
  for (const n of [p.first_name, p.last_name]) out = out.replace(new RegExp(`\\b${n}\\b`, "gi"), "[PATIENT]");
  out = out.split(p.dob).join("[DOB]");
  for (const [re, tag] of PATTERNS.slice(2)) out = out.replace(re, tag);
  return out;
}

// ---- mock scribe, review checks, coding checks (backend/app/scribe.py) ----
const EXAM = ["lids", "conjunctiva", "cornea", "anterior_chamber", "iris", "lens", "vitreous", "macula", "optic_nerve", "vessels", "periphery", "pupils", "visual_fields"];
const SYN: [string, string][] = [["lids", "lids?|lashes"], ["conjunctiva", "conj(?:unctiva)?|sclera"], ["cornea", "cornea|k\\b"],
  ["anterior_chamber", "a/?c\\b|anterior chamber|cells?|flare"], ["iris", "iris"], ["lens", "lens|cataract"], ["vitreous", "vitreous|pvd|floaters?"],
  ["macula", "macula|fovea"], ["optic_nerve", "(?:optic )?nerve|disc|c/d"], ["vessels", "vessels?|arteriol|venous"], ["periphery", "periphery|retina"],
  ["pupils", "pupils?|perrla|apd"], ["visual_fields", "(?:visual )?fields?|cvf"]];
const DX: [RegExp, Record<string, string>, string][] = [
  [/wet amd|exudative/i, { OD: "H35.3211", OS: "H35.3221", OU: "H35.3231" }, "Exudative AMD with active choroidal neovascularization"],
  [/cataract/i, { OD: "H25.11", OS: "H25.12", OU: "H25.13" }, "Age-related nuclear cataract"],
  [/glaucoma/i, { OD: "H40.1110", OS: "H40.1120", OU: "H40.1130" }, "Primary open-angle glaucoma, stage unspecified"],
  [/dry eye/i, { OD: "H04.121", OS: "H04.122", OU: "H04.123" }, "Dry eye syndrome"],
  [/diabet/i, { NA: "E11.9", OD: "E11.9", OS: "E11.9", OU: "E11.9" }, "Type 2 diabetes without complications"],
];
const MED = /\b(?:start|begin|prescribe|continue|rx)\s+([^,;]+?)\s+\b(OD|OS|OU)\b\s*([^,;]*)/i;
const NAMES_A_TIME = /\b(?:in|after|before|at|next|every|each|within|by|on|until|when|if|then|again|repeat|days?|weeks?|months?|years?|today|tomorrow|q ?\d+ ?\w*|\d+ ?(?:d|w|m|y)|(?:\d+ ?)?(?:mo|wk|yr)s?|annual(?:ly)?|yearly|monthly|weekly|daily|pre|post|preop|postop|prior|following|later)\b/i;
const ORDER = /\b(?:order|schedule|get|obtain|refer)\b/i;
const FOLLOW = /\b(?:return|follow[- ]?up|rtc|recheck|see (?:her|him|them|back))\b/i;
const HEDGE = /\b(possibl[ey]|maybe|probabl[ey]|questionabl[ey]|i think|not sure|unclear|r\/o|rule out|cannot rule out|vs\.?|versus)\b|\?/i;
const FEES: Record<string, number> = { "92012": 110, "92014": 165, "67028": 110, "67210": 520, "67228": 560, "66821": 310, "92134": 45, "92133": 42, "92250": 60 };
const NCCI: [string[], string][] = [
  [["92134", "92250"], "92134 (OCT retina) + 92250 (fundus photo) same day: NCCI pair, usually only one is paid"],
  [["92133", "92134"], "92133 (OCT nerve) + 92134 (OCT retina) same day: mutually exclusive"],
];
const BLOCKING = ["uncertain", "contradiction", "unsupported", "laterality"];
const eyeOf = (s: string) => s.match(/\b(OD|OS|OU)\b/i)?.[1].toUpperCase() ?? null;
const medOf = (s: string) => { const m = s.match(MED); return m && { name: m[1].trim(), eye: m[2].toUpperCase(), sig: m[3].trim() || "as directed" }; };

function scribe(text: string) {
  const exam: Row = {}, procs: Row[] = [], diags: Row[] = [], dx: Row[] = [], ev: Row[] = [], meds: Row[] = [], orders: Row[] = [];
  let follow: string | null = null;
  for (const sent of text.split(/(?<=[.;])\s+|\n/)) {
    const s = sent.trim().replace(/[.;]+$/, ""), low = s.toLowerCase(), side = eyeOf(s);
    if (!s) continue;
    if (/^(assessment|impression)/.test(low)) { exam.assessment_text = s.split(":").slice(1).join(":").trim() || s; continue; }
    if (exam.plan_text && !low.startsWith("plan")) exam.plan_text += ". " + s;   // sentences after "Plan:" belong to the plan
    if (low.startsWith("plan")) {
      exam.plan_text = s.split(":").slice(1).join(":").trim() || s;
      if (FOLLOW.test(s)) follow = exam.plan_text;
      const m = medOf(exam.plan_text); if (m) meds.push(m);
      continue;
    }
    if (FOLLOW.test(s) && /\d|week|month|year/.test(low)) { follow = s; continue; }
    const m = medOf(s); if (m) { meds.push(m); continue; }
    if (ORDER.test(s)) { orders.push({ kind: /refer/.test(low) ? "referral" : /oct|photo|field|topograph/.test(low) ? "imaging" : "test", title: s, eye: side ?? "NA" }); continue; }
    if (/inject|avastin|eylea|lucentis|vabysmo/.test(low) && side) {
      const mod = { OD: "RT", OS: "LT", OU: "50" }[side];
      if (!procs.some((x: any) => x.modifiers[0] === mod)) procs.push({ code: "67028", description: "Intravitreal injection", modifiers: [mod] });
      continue;
    }
    if (/\boct\b/.test(low)) {
      const nerve = /nerve|rnfl|glaucoma/.test(low);
      diags.push({ code: nerve ? "92133" : "92134", description: nerve ? "OCT optic nerve" : "OCT retina", modifiers: [] }); continue;
    }
    if (/fundus photo/.test(low)) { diags.push({ code: "92250", description: "Fundus photography", modifiers: [] }); continue; }
    if (/\b(eom|extraocular|motility)\b/.test(low)) { exam.eom = s.replace(/^\s*(eoms?|extraocular( movements)?|motility)\b/i, "").replace(/^[\s,:-]+/, "") || s; ev.push({ field: "eom", quote: s }); continue; }
    for (const [k, pat] of SYN) {
      if (side && new RegExp(`\\b(?:${pat})`).test(low)) {
        const f = s.replace(/\b(?:OD|OS|OU)\b/gi, "").replace(new RegExp(`^\\s*(?:${pat})\\b`, "i"), "")
          .replace(/\s+/g, " ").replace(/^[\s,:-]+|[\s,:-]+$/g, "") || "mentioned";
        for (const e of side === "OU" ? ["od", "os"] : [side.toLowerCase()]) { exam[`${k}_${e}`] = f; ev.push({ field: `${k}_${e}`, quote: s }); }
        break;
      }
    }
  }
  for (const clause of text.split(/[.,;]\s*/)) {
    const side = eyeOf(clause);
    for (const [re, codes, desc] of DX) {
      if (re.test(clause) && (side || codes.NA) && !HEDGE.test(clause)) {
        const code = codes[side ?? "NA"];
        if (!dx.some((d) => d.code === code)) dx.push({ code, description: desc, eye: side ?? "NA" });
      }
    }
  }
  const n = Object.keys(exam).filter((k) => EXAM.includes(k.slice(0, -3))).length;
  const findings: Row = {};
  for (const k of EXAM) for (const e of ["od", "os"]) findings[`${k}_${e}`] = exam[`${k}_${e}`] ?? null;
  findings.eom = exam.eom ?? null; findings.assessment_text = exam.assessment_text ?? null; findings.plan_text = exam.plan_text ?? null;
  return { findings, evidence: ev, medications: meds, orders, follow_up: follow, review: [] as Row[],
    billing: { visit_code: { code: n >= 6 ? "92014" : "92012", description: "Eye exam, established patient", modifiers: [] },
      procedures: procs, diagnostics: diags, icd10_codes: dx, ncci_flags: [] as string[] } };
}
// ---- the drugs the dictation names, offered as buttons and never filled in (backend/app/treatments.py) ----
const DRUG_NAMES: [string, string][] = [["eylea[- ]hd|(?:eylea|aflibercept),? (?:8|eight) ?(?:mg|milligrams?)", "aflibercept 8 mg (Eylea HD)"], ["eylea", "aflibercept (Eylea)"], ["aflibercept", "aflibercept"], ["vabysmo", "faricimab (Vabysmo)"], ["faricimab", "faricimab"],
  ["avastin", "bevacizumab (Avastin)"], ["bevacizumab", "bevacizumab"], ["lucentis", "ranibizumab (Lucentis)"], ["ranibizumab", "ranibizumab"], ["beovu", "brolucizumab (Beovu)"], ["syfovre", "pegcetacoplan (Syfovre)"],
  ["izervay", "avacincaptad pegol (Izervay)"], ["ozurdex", "dexamethasone implant (Ozurdex)"], ["triamcinolone", "triamcinolone"]];
const drugsHeard = (text: string) => [...new Set([...text.matchAll(new RegExp(`\\b(?:${DRUG_NAMES.map(([re]) => re).join("|")})\\b`, "gi"))].map((m) => DRUG_NAMES.find(([re]) => new RegExp(`^(?:${re})$`, "i").test(m[0]))![1]))];
const norm = (t: string) => t.toLowerCase().replace(/[^a-z0-9/+.%]+/g, " ").trim();
function sideOf(q: string) {
  const t = ` ${norm(q)} `, r = / (od|right) /.test(t), l = / (os|left) /.test(t);
  return / (ou|both) /.test(t) || (r && l) ? "OU" : r ? "OD" : l ? "OS" : null;
}
function review(r: Row, transcript: string, baseline: Row) {
  const items: Row[] = [], text = norm(transcript);
  for (const [field, value] of Object.entries(r.findings)) {
    if (value == null || field === "assessment_text" || field === "plan_text") continue;
    const qs = r.evidence.filter((e: Row) => e.field === field && norm(e.quote) && text.includes(norm(e.quote))).map((e: Row) => e.quote);
    if (!qs.length) { items.push({ kind: "unsupported", field, message: `${field}: no matching words in the dictation; confirm or clear it` }); continue; }
    const want = /_o[ds]$/.test(field) ? field.slice(-2).toUpperCase() : null;
    const got = qs.map(sideOf).filter(Boolean);
    if (want && got.length && !got.some((g: string) => g === want || g === "OU")) items.push({ kind: "laterality", field, message: `${field}: dictated for ${got.join("/")}, filed under ${want}` });
    if (qs.some((q: string) => HEDGE.test(q))) items.push({ kind: "uncertain", field, message: `${field}: dictation is hedged ("${qs[0]}"); confirm the finding` });
  }
  for (const eye of ["od", "os"]) {
    const m = transcript.match(new RegExp(`\\b(?:iop|pressure)s?\\b[^.]*?\\b${eye}\\b\\s*(?:is|of|=|:)?\\s*(\\d{1,2})\\b`, "i"));
    const tech = baseline[`iop_${eye}`];
    if (m && tech != null && Number(m[1]) !== Number(tech)) items.push({ kind: "contradiction", field: `iop_${eye}`, message: `IOP ${eye.toUpperCase()}: dictated ${m[1]}, technician measured ${tech}` });
  }
  if (!r.findings.assessment_text) items.push({ kind: "missing", field: "assessment_text", message: "no assessment dictated" });
  if (!r.findings.plan_text && !r.follow_up) items.push({ kind: "missing", field: "plan_text", message: "no plan or follow-up dictated" });
  return items;
}
function check(b: Row) {
  const problems: string[] = [];
  if (!b.icd10_codes.length) problems.push("at least one ICD-10 diagnosis is needed to bill (dictate an assessment)");
  for (const p of b.procedures)
    if (p.code === "67028" && p.modifiers.filter((m: string) => ["RT", "LT", "50"].includes(m)).length !== 1)
      problems.push(`procedure ${p.code} needs exactly one of -RT / -LT / -50`);
  const shots = doneToday({ billing: b as any, treatments: null }).filter((t) => t.eye !== "NA").map((t) => `${t.code} is listed twice for the ${t.eye === "OD" ? "right" : "left"} eye`);
  problems.push(...new Set(shots.filter((x, i) => shots.indexOf(x) !== i).map((x) => `procedure ${x}: remove one of the two`)));
  const codes = new Set([...b.procedures, ...b.diagnostics].map((c: Row) => c.code));
  for (const [pair, msg] of NCCI) if (pair.every((c) => codes.has(c)) && !b.ncci_flags.includes(msg)) b.ncci_flags.push(msg);
  return problems;
}
const total = (b: Row) => [b.visit_code, ...b.procedures, ...b.diagnostics].reduce((s: number, c: Row) => s + (FEES[c.code] ?? 0), 0);

// ---- decision support (backend/app/cds.py) ----
const RULES = "aetheris-demo-cds 2026-12-10";
const CLASSES: Record<string, string[]> = { sulfa: ["sulfa", "acetazolamide", "methazolamide", "dorzolamide", "brinzolamide", "sulfacetamide"],
  penicillin: ["penicillin", "amoxicillin", "ampicillin"], fluoroquinolone: ["moxifloxacin", "ofloxacin", "ciprofloxacin", "gatifloxacin"],
  "beta blocker": ["timolol", "betaxolol", "levobunolol", "carteolol"] };
function alerts(pid: string, db: Db, meds: Row[]) {
  const out: Row[] = [], al = db.allergies.filter((a) => a.patient_id === pid), pr = db.problems.filter((p) => p.patient_id === pid && p.status === "active");
  for (const m of meds) {
    const d = m.name.toLowerCase().replace("sulph", "sulf");
    for (const a of al) {
      const s = a.substance.toLowerCase().replace(/\bpcn\b/, "penicillin").replace("sulph", "sulf");
      if (d.includes(s) || Object.entries(CLASSES).some(([c, frags]) => (s.startsWith(c) || s.includes(c)) && frags.some((f) => d.includes(f))))
        out.push({ id: `cds:allergy:${d}`, severity: "stop", message: `${m.name}: documented allergy to ${a.substance}${a.reaction ? ` (${a.reaction})` : ""}`, source: `allergy list; ${RULES}` });
    }
    if (/timolol|levobunolol|carteolol/.test(d))
      for (const p of pr) if (p.code ? /^J4[345]/.test(p.code) : /\b(asthma|copd|emphysema)/i.test(p.description))
        out.push({ id: `cds:disease:${d}`, severity: "stop", message: `${m.name} with ${p.description}: non-selective beta blocker drops can cause bronchospasm in asthma/COPD`, source: `problem list; ${RULES}` });
  }
  for (const r of db.recalls) if (r.patient_id === pid && r.status === "due" && r.due_on < today())
    out.push({ id: `cds:recall:${r.recall_id}`, severity: "info", message: `follow-up was due ${r.due_on} (${r.reason})`, source: `recalls; ${RULES}` });
  return out;
}

// ---- the medication list after signing (backend/app/med_list.py) ----
// Shorter than the server's, never bolder: only the one line of the same name, strength and eye is replaced; every other prescription is added and older lines are asked about.
const MED_BRAND: Record<string, string> = { xalatan: "latanoprost", trusopt: "dorzolamide", azopt: "brinzolamide", cosopt: "dorzolamide timolol", combigan: "brimonidine timolol", simbrinza: "brinzolamide brimonidine" };
const MED_FORM = /^(ointment|gel|xe|tablets?|drops?|eye|ophthalmic|solution|maleate|acetate|and|forte|mild|mg|mcg|ml|artificial)$/;
const medWords = (n: string): string[] => n.toLowerCase().replace(/[a-z]+/g, (w) => MED_BRAND[w] ?? w).match(/[a-z]+/g) ?? [];
const medDrugs = (n: string) => medWords(n).filter((w) => !MED_FORM.test(w) && w.length > 2);
const medName = (n: string) => medWords(n).filter((w) => !/^(drops?|eye|ophthalmic|solution|maleate|acetate|and)$/.test(w)).sort().join(" ");
const medNumber = (n: string) => n.toLowerCase().match(/\d*\.?\d+ ?(%|mg|mcg)?/g)?.join(" ").replace(/ /g, "") ?? "";
const related = (a: Row, b: Row) => medDrugs(a.name).some((w) => medDrugs(b.name).includes(w));
const medLabel = (m: Row) => [m.name, m.eye, m.sig].filter((x) => x && x !== "NA").join(" ");
const sigKey = (s?: string | null) => String(s ?? "").toLowerCase().replace(/\b(as directed|not stated|continue|1 drop|one drop)\b/g, " ").replace(/\b(twice (a|per) day|twice daily)\b/g, "bid").replace(/\b(at bedtime|nightly)\b/g, "qhs").replace(/\s+/g, " ").trim();
const continues = (r: Row, m: Row) => r.eye === m.eye && medName(r.name) === medName(m.name) && (!sigKey(m.sig) || sigKey(m.sig) === sigKey(r.sig)) && (!medNumber(m.name) || medNumber(m.name) === medNumber(r.name));
function medChanges(on: Row[], meds: Row[], text: string) {
  const out: { line: Row; old: Row | null }[] = [], stopped = medRead(on, text).stops.map((q) => q.row);
  for (const m of meds) {
    if (on.some((r) => continues(r, m)) || out.some((c) => medLabel(c.line).toLowerCase() === medLabel(m).toLowerCase())) continue;
    const rows = on.filter((r) => related(r, m)), r = rows[0];
    const sure = rows.length === 1 && meds.filter((x) => related(x, m)).length === 1 && r.eye === m.eye && m.eye !== "NA" && medName(r.name) === medName(m.name) && !stopped.includes(r)
      && (!medNumber(m.name) || medNumber(m.name) === medNumber(r.name)) && /\b(bid|tid|qid|qhs|daily|times|every|hourly|q\d+h)\b/.test(sigKey(m.sig));
    out.push({ old: sure ? r : null, line: { name: sure && !/\d/.test(sigKey(m.sig)) ? r.name : m.name, eye: m.eye, sig: m.sig } });
  }
  return out;
}
function medRead(on: Row[], text: string) {
  const stops: { row: Row; why: string }[] = [], unclear: string[] = [];
  for (const s of text.split(/[;\n]|\.(?!\d)/)) {
    if (!/\b(stop\w*|discontinu\w*|d\/c|hold|held|quit|no longer|no more|pause|off|instead of|(switch|change|replace)\w*\b.* (to|with) [a-z])/i.test(s.replace(/\b(don'?t|do not|never) (stop|discontinue|hold)\b/gi, " "))) continue;
    const said = medWords(s), rows = on.filter((r) => /\ball\b/i.test(s) || medDrugs(r.name).some((w) => said.includes(w)));
    rows.forEach((row) => { if (!stops.some((q) => q.row === row)) stops.push({ row, why: `The plan: “${s.trim()}”` }); });
    if (!rows.length && on.length && !/smok|contact|lens/i.test(s)) unclear.push(s.trim());
  }
  return { stops, unclear };
}
function medAsk(on: Row[], plan: { line: Row; old: Row | null }[], text: string, meds: Row[]) {
  const out = medRead(on, text).stops;
  for (const row of on) {
    const by = plan.filter((c) => !c.old && related(row, c.line) && !(row.eye !== c.line.eye && [row.eye, c.line.eye].every((e) => e === "OD" || e === "OS")));
    if (by.length && !plan.some((c) => c.old === row) && !out.some((q) => q.row === row) && !meds.some((m) => continues(row, m)))
      out.push({ row, why: `Does the new ${by.map((c) => medLabel({ name: c.line.name, eye: c.line.eye })).join(" or ")} replace it?` });
  }
  return out;
}

// ---- workflow helpers ----
const NO_INSURER = "no insurance on file: add it to the patient's chart, or bill the patient";
const rules = (db: Db): Row => db.meta?.rules ?? { writeoff_limit: "50.00", self_pay_discount: 0 };
function account(db: Db, pid: string) {   // as the views of migration 023: each visit's newest paid claim, less what came in
  const visits = db.encounters.filter((e) => e.patient_id === pid).flatMap((e) => {
    const c = db.claims.find((x) => x.encounter_id === e.encounter_id && (x.clearinghouse_status === "paid" || (x.self_pay_amount && !x.superseded_at)));   // newest first
    return c ? [{ encounter_id: e.encounter_id, claim_id: c.claim_id, date_of_service: e.date_of_service, share: c.self_pay_amount ?? c.patient_responsibility ?? 0, self_pay: !!c.self_pay_amount, written_off: ((db.payments ?? []).filter((x) => x.for_claim === c.claim_id).reduce((n, x) => n + Math.round(Number(x.amount) * 100), 0) / 100).toFixed(2), posted_at: c.posted_at ?? c.closed_at ?? c.created_at }] : [];
  });
  const payments = (db.payments ?? []).filter((x) => x.patient_id === pid).reverse().map((x): Row => ({ ...x, voided: db.payments!.some((v) => v.voids === x.payment_id), lapsed: !!x.for_claim && !visits.some((v) => v.claim_id === x.for_claim) }));
  const cents = (xs: any[]) => xs.reduce((n, x) => n + Math.round(Number(x) * 100), 0);
  const owed = cents(visits.map((v) => v.share)), received = cents(payments.filter((x) => x.method !== "writeoff").map((x) => x.amount)), written = cents(visits.map((v) => v.written_off));
  let sum = 0, since: string | null = null;
  for (const v of [...visits].sort((a, b) => a.posted_at.localeCompare(b.posted_at))) if ((sum += cents([v.share]) - cents([v.written_off])) > received) { since = v.posted_at.slice(0, 10); break; }
  return { patient_id: pid, balance: ((owed - received - written) / 100).toFixed(2), written_off: (written / 100).toFixed(2), owed: (owed / 100).toFixed(2), received: (received / 100).toFixed(2), owed_since: since, visits, payments };
}
function checkIn(db: Db, a: Row) {
  const p = db.patients.find((x) => x.patient_id === a.patient_id)!;
  const active = !!p.insurance_member_id && !String(p.insurance_member_id).toUpperCase().startsWith("X");
  const elig = { check_id: uid(), patient_id: p.patient_id, active, plan_name: active ? "DEMO PPO (stub)" : null, copay: active ? 40 : null,
    deductible_remaining: active ? 250 : null, detail: active ? "stub 271: not a real payer response" : "stub 271: no active coverage found for this member ID", checked_at: now() };
  db.eligibility.push(elig);
  const own = db.encounters.find((x) => x.patient_id === a.patient_id && x.provider_id === a.provider_id && x.date_of_service === today()
    && ["queued", "in-progress"].includes(x.status) &&   // (the API also joins one signed meanwhile)
    !db.appointments.some((y) => y.encounter_id === x.encounter_id));
  const e: Row = own ?? { encounter_id: uid(), patient_id: a.patient_id, provider_id: a.provider_id, date_of_service: today(), status: "queued",
    chief_complaint: a.reason, created_at: now(), intake_done_at: null };
  if (own) own.chief_complaint ??= a.reason; else db.encounters.push(e);
  Object.assign(a, { status: "checked-in", encounter_id: e.encounter_id });
  return { encounter: e, eligibility: elig, joined: !!own };
}
const recallDue = (plan: string | null | undefined, visit: string) => {   // counted from the visit date, as the API (which books both when a plan names a next-day and a later return)
  if (/\b(return|follow[- ]?up|f\/?u|rtc|re-?check|come back|see (me|us|you))\b[^.;,\n\d]{0,60}?\btomorrow\b/i.test(plan ?? "")) return ymd(new Date(new Date(visit + "T12:00:00").getTime() + 864e5));
  const m = (plan ?? "").match(/(\d+)\s*(day|week|wk|month|mo|year|yr)s?\b/i);
  if (!m) return null;
  const days = Number(m[1]) * ({ day: 1, week: 7, wk: 7, month: 30, mo: 30, year: 365, yr: 365 } as Record<string, number>)[m[2].toLowerCase()];
  const d = new Date(visit + "T12:00:00"); d.setDate(d.getDate() + days);
  return ymd(d);
};
const isUrgent = (title: string) =>   // simplified: the API (order_due) also reads the plan and "within 48 hours"
  /(?<!not |non[- ])\b(urgent(ly)?|emergen(t|tly|cy)|stat|asap|as soon as possible|immediate(ly)?|now|right away|same[- ]day|today|tonight|tomorrow)\b/i.test(title);
const task = (db: Db, pid: string, eid: string | null, kind: string, title: string, eye: string | null, role: string, due: string | null = null, detail: string | null = null, urgent = false) =>
  db.tasks.push({ task_id: uid(), patient_id: pid, encounter_id: eid, kind, title, eye, role, due_on: due, status: "open", created_at: now(), detail, urgent });
// an appointment that carries no open follow-up yet
const free = (db: Db, a: Row) => !db.recalls.some((r) => r.recall_id === a.recall_id && ["due", "scheduled"].includes(r.status));
const withName = (db: Db, r: Row): Row => { const p = db.patients.find((x) => x.patient_id === r.patient_id)!; return { ...r, first_name: p.first_name, last_name: p.last_name, dob: p.dob, language: p.language ?? null, needs_interpreter: p.needs_interpreter ?? null }; };

// as LATE_AFTER in backend/app/main.py: [days between the visit and the return, the last day it can wait]
const waits = (db: Db, r: Row): [number, string] => {
  const days = Math.max(0, Math.round((Date.parse(r.due_on) - Date.parse(db.encounters.find((e) => e.encounter_id === r.encounter_id)!.date_of_service)) / 864e5));
  return [days, new Date(Date.parse(r.due_on) + Math.min(30, Math.floor(days / 4)) * 864e5).toISOString().slice(0, 10)];
};
const LATE = "Return visit booked late (wanted ";

// ---- the endpoints ----
export async function demoApi(path: string, method: string, body: any, auth: string | null): Promise<any> {
  await new Promise((r) => setTimeout(r, 120)); // feel like a network call
  const db = load(), url = new URL(path, "http://x"), p = url.pathname.split("/").filter(Boolean), q = url.searchParams;
  const done = <T,>(x: T) => (save(db), x);
  if (path === "/auth/login") {
    const u = USERS.find((x) => x.email === String(body.email).trim().toLowerCase());
    if (!u || !body.password) fail("wrong email or password", 401);
    return { pending_token: tokenFor(u!), mfa_enrolled: false };
  }
  if (path === "/status") return { mode: "demo", scribe: { provider: "mock", model: "mock keyword parser (simulated, not AI)", simulated: true,
    prompt_version: "demo" }, clearinghouse: { name: "demo", environment: "test" }, erx: { live: false }, coding: "demo-2026.1 (demo subset, not authoritative)" };
  if (path === "/auth/mfa/enroll") return { secret: "DEMO-ANY-6-DIGITS", otpauth_uri: "#" };
  if (path === "/auth/mfa/verify") { if (!/^\d{6}$/.test(body.code)) fail("enter any 6 digits", 401); return { access_token: auth }; }
  const me = who(auth);
  if (!me) fail("not signed in", 401);
  const role: string = me.role;
  if (path === "/auth/me") return { user_id: me.user_id, role, session_id: "demo", full_name: USERS.find((u) => u.role === role)?.full_name };   // Shell asks this on every page
  const pat = (id: string) => db.patients.find((x) => x.patient_id === id) ?? fail("patient not found", 404);
  const lateOver = (r: Row) => db.tasks.filter((t) => t.status === "open" && t.role === "provider" && t.encounter_id === r.encounter_id && t.title.startsWith(`${LATE}${r.due_on})`))
    .forEach((t) => Object.assign(t, { status: "done", done_at: now(), done_by: me.sub, resolution: "out of date: that booking has ended" }));
  const bookedLate = (r: Row, a: Row) => {   // true when the physicians were told
    const day = ymd(new Date(a.starts_at)), late = !!r.encounter_id && r.status === "scheduled" && role !== "provider" && day > waits(db, r)[1];
    if (late) task(db, r.patient_id, r.encounter_id, "clinical", `${LATE}${r.due_on}): ${r.reason ?? "follow-up"}`, null, "provider", null,
      `Booked for ${day}. Decide whether the patient can wait until then; if not, ask the front desk for an earlier day.`, waits(db, r)[0] <= 3);
    return late;
  };
  const enc = (id: string) => withName(db, db.encounters.find((x) => x.encounter_id === id) ?? fail("encounter not found", 404));
  const lists = (pid: string, activeOnly = false) => ({
    allergies: db.allergies.filter((a) => a.patient_id === pid),
    medications: db.medications.filter((m) => m.patient_id === pid && (!activeOnly || m.status === "active")),
    problems: db.problems.filter((x) => x.patient_id === pid && (!activeOnly || x.status === "active")),
    asked: Object.fromEntries((db.asked ?? []).filter((a) => a.patient_id === pid).map((a) => [a.list, { ...a, today: a.asked_on === today(), ...((holds) => ({ holds, known_none: a.none && holds }))(   // the last one wins
      !(a.list === "allergies" ? db.allergies : db.medications).some((x) => x.patient_id === pid && (x.stopped_at ?? x.recorded_at) > a.reviewed_at)) }])) });
  const treated = (pid: string) => db.treatments!.filter((t) => t.patient_id === pid).sort((a, b) => b.done_on.localeCompare(a.done_on) || b.recorded_at.localeCompare(a.recorded_at)).map((t) => {
    const f: Row = db.findings[t.encounter_id] ?? {}, k = String(t.eye).toLowerCase();
    return { ...t, va: f[`va_cc_${k}`] ?? f[`va_sc_${k}`] ?? null, iop: f[`iop_${k}`] ?? null } as Row;
  });
  const drugAsk = (t: Row) => `Which drug was given? ${t.name}, ${t.eye === "OD" ? "right eye" : t.eye === "OS" ? "left eye" : "eye not recorded"}, ${t.done_on}`;
  const openEnc = (id: string) => {
    const e = enc(id);
    if (role !== "provider" || e.provider_id !== me.sub) fail("only the encounter's provider can process or sign it", 403);
    if (!["queued", "in-progress"].includes(e.status)) fail(e.status === "cancelled" ? "this visit was cancelled" : "encounter already signed", 409);
    return e;
  };

  if (path === "/providers") return USERS.filter((u) => u.role === "provider");

  // patients + chart
  if (path === "/patients/search") {
    return find(db.patients, body?.q ?? "", (id) => [...db.encounters].reverse().find((e) => e.patient_id === id)?.provider_id ?? null);
  }
  if (p[0] === "patients" && body?.language != null && !(body.language = String(body.language).trim())) fail("language: is empty or only whitespace", 422);
  if (p[0] === "patients" && body?.needs_interpreter != null) body.needs_interpreter = String(body.needs_interpreter) === "true";   // a form sends text
  if (p[0] === "patients" && p.length === 1 && method === "POST") {
    need(role, "frontdesk", "provider", "technician", "admin");
    if (!String(body.first_name ?? "").trim() || !String(body.last_name ?? "").trim() || !body.dob || body.dob > today() || body.dob < "1900") fail("check the name and the birthday", 422);
    const same = near(db.patients, body);
    if (same.length && q.get("confirm_new") !== "true") fail("possible duplicate", 409, { possible_duplicates: same });
    const { seen: _seen, ...data } = body, row = { patient_id: uid(), sex: "U", ...data, created_at: now() };
    db.patients.push(row); return done(row);
  }
  if (p[0] === "patients" && p[2] === "correct") {
    need(role, "frontdesk", "provider", "technician", "admin");
    const pt = pat(p[1]), old = Object.fromEntries(["first_name", "last_name", "dob", "sex"].map((k) => [k, pt[k] ?? "U"])), who = Object.fromEntries(Object.keys(old).map((k) => [k, String(body[k] ?? "").trim()]));
    if (String(body.reason ?? "").trim().length < 3) fail("reason: write why this is changed", 422);
    if (JSON.stringify(old) === JSON.stringify(who)) fail("nothing is different from what is on file", 422);
    if (!who.first_name || !who.last_name || !(who.dob >= "1900" && who.dob <= today())) fail("check the name and the birthday", 422);
    const same = near(db.patients.filter((x) => x !== pt && !near([x], pt).length), { ...who, phone: pt.phone }), other = !near([{ ...pt, phone: "" }], who).length;
    if ((other || same.length) && !body.confirm) fail("Look again before this is saved.", 409, { message: "Look again before this is saved.", different_person: other, possible_duplicates: same });
    (pt.corrections ??= []).unshift({ correction_id: uid(), ...old, reason: String(body.reason).trim(), corrected_at: now(), corrected_by_name: USERS.find((u) => u.role === role)!.full_name });
    return done({ ...Object.assign(pt, who), insurance: null });
  }
  if (p[0] === "patients" && p.length === 2 && method === "PATCH") return done(Object.assign(pat(p[1]), body));
  if (p[0] === "patients" && p.length === 2) {
    const pt = pat(p[1]), encs = db.encounters.filter((e) => e.patient_id === p[1]);
    const ids = new Set(encs.map((e) => e.encounter_id));
    return { ...pt, encounters: [...encs].sort((a, b) => b.created_at.localeCompare(a.created_at)),
      appointments: db.appointments.filter((a) => a.patient_id === p[1]), eligibility: db.eligibility.filter((e) => e.patient_id === p[1]).reverse(),
      prior_auths: [], prescriptions: [], imaging: [], recalls: db.recalls.filter((r) => r.patient_id === p[1]), ...lists(p[1]), ...(["frontdesk", "biller"].includes(role) ? {} : { treatments: treated(p[1]) }),
      notes: db.notes.filter((n) => ids.has(n.encounter_id) && n.kind !== "ai_draft").reverse(),
      tasks: db.tasks.filter((t) => t.patient_id === p[1]), claims: db.claims.filter((c) => ids.has(c.encounter_id)) };
  }
  if (p[0] === "balances" || p[2] === "account" || p[2] === "payments" || p[0] === "payments") need(role, "frontdesk", "biller", "admin");
  if (path === "/clinic/billing-rules") {
    need(role, ...(body ? ["admin"] : ["frontdesk", "biller", "admin"]));
    if (body) { db.meta = { ...db.meta!, rules: { writeoff_limit: Number(body.writeoff_limit).toFixed(2), self_pay_discount: body.self_pay_discount } }; return done(rules(db)); }
    return rules(db);
  }
  if (path === "/clinic/prices") {
    need(role, ...(body ? ["admin"] : ["biller", "admin"]));
    if (body) fail("the demo keeps its sample prices");
    return Object.entries(FEES).map(([code, price]) => ({ code, words: [...DEMO_SERVICES.visit, ...DEMO_SERVICES.procedures, ...DEMO_SERVICES.tests].find((x) => x.code === code)?.description ?? code, price, from: null, source: "sample", next: null, waiting: 0, unit: null, dose: null }));
  }
  if (p[0] === "balances") return db.patients.map((x) => ({ ...account(db, x.patient_id), first_name: x.first_name, last_name: x.last_name, phone: x.phone, language: x.language, needs_interpreter: x.needs_interpreter }))
    .filter((x) => Number(x.balance)).sort((a, b) => String(a.owed_since).localeCompare(String(b.owed_since)));
  if (p[0] === "patients" && p[2] === "account") { pat(p[1]); return account(db, p[1]); }
  if (p[0] === "patients" && p[2] === "write-offs") {
    need(role, "biller", "admin"); pat(p[1]);
    const all = (db.payments ??= []), a = account(db, p[1]), most = Number(rules(db).writeoff_limit), had = all.find((x) => x.payment_id === body.payment_id);
    if (had) return had;
    const given = a.payments.filter((x) => x.kind === "writeoff" && !x.voided && !x.lapsed).reduce((n, x) => n + Number(x.amount), 0);
    const v = a.visits.find((x) => x.claim_id === body.claim_id) ?? fail("visit not found", 404);
    if (Number(body.amount) > Number(v.share) - Number(v.written_off)) fail("more than this visit still costs the patient cannot be written off; reload the page", 409);
    if (Number(body.amount) > Number(a.balance)) fail("more than the patient owes now cannot be written off", 409);
    if (role !== "admin" && given + Number(body.amount) > most) fail(`an administrator must write this off: a biller may write off $${most.toFixed(2)} per patient in a year, and $${given.toFixed(2)} is used`, 409);
    const row = { payment_id: body.payment_id, patient_id: p[1], kind: "writeoff", amount: Number(body.amount).toFixed(2), method: "writeoff", for_claim: body.claim_id, note: body.reason, voids: null, taken_by_name: USERS.find((u) => u.role === role)!.full_name, taken_at: now() };
    all.push(row); return done(row);
  }
  if ((p[0] === "patients" && p[2] === "payments") || (p[0] === "payments" && p[2] === "void")) {
    const all = (db.payments ??= []), old = p[2] === "void" ? all.find((x) => x.payment_id === p[1]) ?? fail("payment not found", 404) : null;
    const pid = old ? old.patient_id : pat(p[1]).patient_id, amount = old ? -Number(old.amount) : (body.kind === "refund" ? -1 : 1) * Number(body.amount);
    if (all.some((x) => x.payment_id === body.payment_id)) return done(all.find((x) => x.payment_id === body.payment_id)!);
    if (old && all.some((x) => x.voids === old.payment_id)) fail("this payment was already voided", 409);
    if (old?.kind === "writeoff") need(role, "biller", "admin");
    if (old?.kind !== "writeoff" && Number(account(db, pid).received) + amount < 0) fail("more would go back than the patient has paid", 409);
    const row = { payment_id: body.payment_id, patient_id: pid, kind: old ? "void" : body.kind, amount: amount.toFixed(2), method: old?.method ?? body.method, for_claim: old?.for_claim ?? null, note: body.reason ?? body.note,
      voids: old?.payment_id ?? null, taken_by_name: USERS.find((u) => u.role === role)!.full_name, taken_at: now() };
    all.push(row); return done(row);
  }
  if (p[0] === "patients" && ["allergies", "medications", "problems"].includes(p[2])) {
    pat(p[1]);
    const words = String(body.substance ?? body.name ?? "").toLowerCase().replace(/[./]/g, "").split(/[\s,;:]+/).filter(Boolean);
    if (p[2] !== "problems" && words.some((w) => /^(no|none|nil|na|nk[dfm]?a|denies)$/.test(w)) && words.every((w) => /^(no|none|nil|na|nk[dfm]?a|denies|any|known|current(ly)?|reported|food|drugs?|environmental|other|and|or|to|meds?|medications?|medicines?|allerg(y|ies)|patient|pt)$/.test(w))) fail("if the patient has none, use the button that says so", 422);
    const row = { patient_id: p[1], source: role, recorded_at: now(), ...body,
      ...(p[2] === "allergies" ? { allergy_id: uid() } : p[2] === "medications" ? { med_id: uid(), status: "active", erx_status: "n/a" } : { problem_id: uid(), status: "active" }) };
    (db as any)[p[2]].push(row); return done(row);
  }
  if (p[2] === "treatments" || p[0] === "treatments") {
    need(role, "provider", "technician", "admin");
    const by = USERS.find((u) => u.role === role)!.full_name, said = (v: any) => String(v ?? "").trim() || null;
    if (p[0] === "patients") {
      pat(p[1]);
      if (!said(body.name) || !body.done_on) fail("say what was done and when", 422);
      if (!["OD", "OS", "OU", "NA"].includes(body.eye) || String(body.name).length > 200) fail("which eye?", 422);
      if (body.done_on < (pat(p[1]).dob ?? "1900-01-01")) fail(`the date ${body.done_on} is before the patient was born: check the year`, 422);
      if (body.done_on > today()) fail("the date is in the future: a treatment is recorded once it was given", 422);
      const rows = (body.eye === "OU" ? ["OD", "OS"] : [body.eye]).map((eye: string) => ({ treatment_id: uid(), patient_id: p[1], encounter_id: null, code: null, name: said(body.name), eye, drug: said(body.drug), lot: said(body.lot),
        done_on: body.done_on, note: said(body.note), source: role, recorded_by_name: by, recorded_at: now() }));
      db.treatments!.push(...rows); return done(rows);
    }
    const t = db.treatments!.find((x) => x.treatment_id === p[1] && !x.removed_at) ?? fail("treatment not found or already taken off", 409);
    const answered = (how: string) => db.tasks.filter((x) => x.encounter_id === t.encounter_id && x.title === drugAsk(t) && x.status === "open").forEach((x) => Object.assign(x, { status: "done", done_at: now(), done_by: me.sub, resolution: how }));
    if (p[2] === "fill") {
      if ((said(body.drug) && t.drug) || (said(body.lot) && t.lot)) fail("already recorded: if it is wrong, take the treatment off with a reason and enter it again", 409);
      Object.assign(t, { drug: t.drug ?? said(body.drug), lot: t.lot ?? said(body.lot), filled_at: now() });
      if (said(body.drug)) answered(`recorded on the chart: ${t.drug}`);
      return done(t);
    }
    if (String(body.reason).trim().length < 3) fail("give a reason", 422);
    if (role !== "provider" && t.source === "signed visit") fail("this treatment is part of a signed note: only a physician can take it off", 403);
    answered(`taken off the chart: ${body.reason}`);
    return done(Object.assign(t, { removed_at: now(), removed_reason: body.reason, removed_by_name: by }));
  }
  if (p[0] === "problems" && p[2] === "end") {
    need(role, "provider", "technician", "admin");
    const x = db.problems.find((y) => y.problem_id === p[1] && y.status === "active") ?? fail("problem not found or already ended", 409);
    if (String(body.reason).trim().length < 3) fail("give a reason", 422);
    if (role !== "provider" && x.source === "signed visit") fail("this diagnosis was signed by a physician: only a physician can end it", 403);
    if (role !== "provider") task(db, x.patient_id, null, "clinical", `Problem taken off the list: ${x.description}`, x.eye, "provider", null, `${body.outcome === "resolved" ? "Resolved" : "Entered by mistake"}: ${body.reason}. If that is wrong, record the problem again.`);
    return done(Object.assign(x, { status: body.outcome, ended_at: now(), ended_reason: body.reason }));
  }
  if (p[0] === "allergies" && p[2] === "remove") {
    need(role, "provider", "technician", "admin");
    const a = db.allergies.find((x) => x.allergy_id === p[1]) ?? fail("allergy not found or already taken off the list", 409);
    if (String(body.reason).trim().length < 3) fail("give a reason", 422);
    db.allergies = db.allergies.filter((x) => x !== a);   // shortcut: the real server keeps the row, the reason and who
    db.asked = (db.asked ?? []).filter((x) => x.patient_id !== a.patient_id || x.list !== "allergies");
    if (role !== "provider") task(db, a.patient_id, null, "clinical", `Allergy taken off the list: ${a.substance}`, null, "provider", null, `Reason: ${body.reason}. If that is wrong, record the allergy again.`);
    return done(a);
  }
  if (p[0] === "patients" && p[2] === "asked") {
    pat(p[1]);
    const on = (lists(p[1], true) as any)[body.list].map((x: Row) => x.allergy_id ?? x.med_id);
    if (on.length !== body.shown.length || on.some((x: string) => !body.shown.includes(x))) fail("This list has changed since it was opened. Reload it and ask again.", 409);
    (db.asked ??= []).push({ patient_id: p[1], list: body.list, none: !body.shown.length, by: USERS.find((u) => u.role === role)!.full_name, asked_on: today(), reviewed_at: now() });
    return done(lists(p[1]).asked);
  }
  if (p[0] === "medications" && p[2] === "stop") {
    const m = db.medications.find((x) => x.med_id === p[1] && x.status === "active") ?? fail("medication not found or already stopped", 409);
    need(role, "provider", "technician", "admin");
    return done(Object.assign(m, { status: "stopped", stopped_at: now(), stopped_reason: body?.reason ?? null, stopped_by_name: USERS.find((u) => u.role === role)!.full_name }));
  }

  // scheduling
  const alsoThen = (a: Row) => db.appointments.filter((x) => x !== a && x.appointment_id !== a.appointment_id && !["cancelled", "no-show", "left"].includes(x.status) && Math.abs(Date.parse(x.starts_at) - Date.parse(a.starts_at)) < 20 * 6e4).map((x) => withName(db, x));
  if (path.startsWith("/appointments") && p.length === 1 && method === "GET") {
    const d = q.get("day") ?? today(), late = new Date(Date.now() - 12 * 36e5).toISOString();
    return db.appointments.filter((a) => (q.get("unresolved") === "true" ? (a.status === "scheduled" || (a.status === "checked-in" && !["signed", "billed"].includes(db.encounters.find((e) => e.encounter_id === a.encounter_id)!.status))) && a.starts_at < late : ymd(new Date(a.starts_at)) === d)).sort((a, b) => a.starts_at.localeCompare(b.starts_at)).map((a) => {
      const el = [...db.eligibility].reverse().find((x) => x.patient_id === a.patient_id && x.checked_at.slice(0, 10) === today());
      return { ...withName(db, a), provider: "Dr. Demo Provider", days_away: Math.round((Date.parse(ymd(new Date(a.starts_at))) - Date.parse(today())) / 864e5), visit_status: db.encounters.find((e) => e.encounter_id === a.encounter_id)?.status ?? null, note_started: db.notes.some((n) => n.encounter_id === a.encounter_id), insurance_active: el?.active ?? null, copay: el?.copay ?? null, balance: account(db, a.patient_id).balance };
    });
  }
  if (p[0] === "appointments" && p.length === 1) {
    pat(body.patient_id);
    const same = db.appointments.filter((x) => x.patient_id === body.patient_id && ["scheduled", "checked-in"].includes(x.status) && ymd(new Date(x.starts_at)) === ymd(new Date(body.starts_at)));
    if (same.length && q.get("confirm_second") !== "true") fail("This patient already has an appointment that day.", 409, { already_booked: same.map((x) => ({ ...x, provider: "Dr. Demo Provider" })) });
    const a = { appointment_id: uid(), patient_id: body.patient_id, provider_id: body.provider_id ?? PROVIDER, starts_at: body.starts_at, reason: body.reason ?? null, status: "scheduled", encounter_id: null };
    db.appointments.push(a); return done({ ...a, also_then: alsoThen(a) });
  }
  if (p[0] === "appointments" && p[2] === "move") {
    const a = db.appointments.find((x) => x.appointment_id === p[1]) ?? fail("appointment not found", 404);
    if (a.status !== "scheduled") fail(`appointment is ${a.status}`, 409);
    if (ymd(new Date(a.starts_at)) < today()) fail("that day is over: first say what became of the appointment (no-show or cancelled), then book the follow-up", 409);
    if (ymd(new Date(body.starts_at)) < today()) fail("choose today or a later day", 422);
    const r = ymd(new Date(body.starts_at)) !== ymd(new Date(a.starts_at)) && db.recalls.find((x) => x.recall_id === a.recall_id);
    Object.assign(a, { starts_at: body.starts_at, provider_id: body.provider_id ?? a.provider_id });
    if (r) lateOver(r);
    return done({ ...a, late: r ? bookedLate(r, a) : false, also_then: alsoThen(a) });
  }
  if (p[0] === "appointments" && p[2] === "check-in") {
    const a = db.appointments.find((x) => x.appointment_id === p[1]) ?? fail("appointment not found", 404);
    if (a.status !== "scheduled") fail(`appointment is ${a.status}`, 409);
    return done(checkIn(db, a));
  }
  if (p[0] === "appointments" && p[2] === "status") {
    if (body.status === "checked-in") {
      const a = db.appointments.find((x) => x.appointment_id === p[1] && x.status === "left" && ymd(new Date(x.starts_at)) === today()), r = a && db.recalls.find((x) => x.recall_id === a.recall_id && x.status === "due");
      if (!a || !r) fail("this cannot be taken back any more: book the patient again and check them in", 409);
      r!.status = "scheduled"; return done(Object.assign(a!, { status: "checked-in" }));
    }
    const a = db.appointments.find((x) => x.appointment_id === p[1] && x.status === (body.status === "left" ? "checked-in" : "scheduled")) ?? fail("only a scheduled appointment can be marked no-show or cancelled", 409);
    if (body.status === "left" && db.notes.some((n) => n.encounter_id === a.encounter_id)) fail("the doctor has started this visit's note: it has to be finished and signed", 409);
    // As the API: a missed or cancelled appointment goes on the follow-up list.
    const r = db.recalls.find((x) => x.recall_id === a.recall_id && ["due", "scheduled"].includes(x.status));
    if (r) { r.status = "due"; lateOver(r); }
    else { a.recall_id = uid(); db.recalls.push({ recall_id: a.recall_id, patient_id: a.patient_id, encounter_id: null, due_on: ymd(new Date(a.starts_at)), reason: a.reason ?? "missed appointment", status: "due", created_at: now() }); }
    return done(Object.assign(a, { status: body.status }));
  }

  // encounters
  if (path === "/encounters" && method === "POST") {
    const e = { encounter_id: uid(), patient_id: body.patient_id, provider_id: body.provider_id ?? (role === "provider" ? me.sub : PROVIDER),
      date_of_service: today(), status: "queued", chief_complaint: null, created_at: now(), intake_done_at: null };
    db.encounters.push(e); return done(e);
  }
  const leftUnseen = (e: Row) => db.appointments.some((a) => a.encounter_id === e.encounter_id && a.status === "left") && !db.notes.some((n) => n.encounter_id === e.encounter_id);
  const gone = (e: Row) => leftUnseen(e) && !e.intake_done_at && !db.findings[e.encounter_id];   // as the API: measured, a physician still has to look
  if (p[0] === "encounters" && p.length === 1) return db.encounters.filter((e) => e.date_of_service === today() && e.status !== "cancelled" && !gone(e)).map((e) => ({ ...enc(e.encounter_id), left_unseen: leftUnseen(e) }));
  if (path === "/diagnosis-codes") return demoCodes(body.q ?? "", body.assessment ?? "");
  if (path === "/billing-codes") return DEMO_SERVICES;
  if (path === "/encounters/unsigned") return db.encounters.filter((e) => e.provider_id === me.sub && ["queued", "in-progress"].includes(e.status) && e.date_of_service < today()
    && !gone(e))
    .sort((a, b) => (a.date_of_service + a.created_at).localeCompare(b.date_of_service + b.created_at)).map((e) => ({ ...enc(e.encounter_id), left_unseen: leftUnseen(e), note_started: db.notes.some((n) => n.encounter_id === e.encounter_id) }));
  if (p[0] === "encounters" && p.length === 2) {
    const e = enc(p[1]), pid = e.patient_id, l = lists(pid, true);
    const earlier = db.encounters.filter((x) => x.patient_id === pid && x.encounter_id !== e.encounter_id && ["signed", "billed"].includes(x.status) && x.date_of_service <= e.date_of_service)
      .sort((a, b) => b.date_of_service.localeCompare(a.date_of_service)).slice(0, 8)
      .map((x) => ({ ...x, provider: "Dr. Demo Provider", ...(db.findings[x.encounter_id] ?? {}),
        amendments: db.notes.filter((n) => n.encounter_id === x.encounter_id && n.kind === "amendment").map((n) => ({ text: n.content.text, at: n.created_at })) })) as Row[];
    const previous = earlier.slice(0, 3), trend = earlier.map((x) => ({ ...x, amended: x.amendments.length > 0 }));
    const el = [...db.eligibility].reverse().find((x) => x.patient_id === pid) ?? null;
    const al = [...alerts(pid, db, []), ...alerts(pid, { ...db, recalls: [] }, l.medications).map((a) => ({ ...a, id: `chart:${a.id}`, severity: "warn", message: `On the medication list: ${a.message}` }))];
    const stopped = db.medications.filter((m) => m.patient_id === pid && m.status === "stopped" && !m.replaced_by && (!previous.length || m.stopped_at.slice(0, 10) >= (previous[0] as Row).date_of_service));
    if (el && !el.active) al.push({ id: "elig", severity: "warn", message: "insurance not active at last check", source: `eligibility ${el.checked_at.slice(0, 10)}` });
    return { ...e, findings: db.findings[p[1]] ?? null, prescriptions: [], imaging: [], notes: db.notes.filter((n) => n.encounter_id === p[1]).sort((a, b) => a.version - b.version),
      context: { ...l, treatments: treated(pid).filter((t) => !t.removed_at), previous, trend, stopped_medications: stopped, recalls: db.recalls.filter((r) => r.patient_id === pid && ["due", "scheduled"].includes(r.status)).map((r) => ({ ...r, booked_for_this_visit: db.appointments.some((a) => a.recall_id === r.recall_id && a.encounter_id === p[1]) })),
        open_tasks: db.tasks.filter((t) => t.patient_id === pid && t.status === "open"), eligibility: el, alerts: al, rules_version: RULES } };
  }
  if (p[2] === "cancel") {
    openEnc(p[1]);
    const e = db.encounters.find((x) => x.encounter_id === p[1])!, seen: string[] = body.seen ?? [], reason = String(body.reason ?? "").trim();
    if (reason.length < 3) fail("a reason is needed", 422);
    const has = [...(db.findings[p[1]] ? ["measurements"] : []), ...(db.notes.some((n) => n.encounter_id === p[1]) ? ["a draft note"] : [])];
    if (has.some((h) => !seen.includes(h))) fail(`This visit already has ${has.join(", ")}.`, 409, { code: "has_content", has });
    Object.assign(e, { status: "cancelled", cancelled_at: now(), cancel_reason: reason, cancelled_by_name: "Dr. Demo Provider" });
    const a = db.appointments.find((x) => x.encounter_id === p[1] && x.status === "checked-in");
    if (a) Object.assign(a, { status: "scheduled", encounter_id: null });
    return done({ status: "cancelled", appointment_reopened: !!a });
  }
  if (p[2] === "findings") {
    need(role, "provider", "technician");
    const e = db.encounters.find((x) => x.encounter_id === p[1]);
    if (!e || !["queued", "in-progress"].includes(e.status)) fail("encounter not found, already signed or cancelled", 409);
    for (const k of ["iop_od", "iop_os"]) if (body[k] != null) {
      if (!/^\d{1,2}$/.test(body[k]) || Number(body[k]) > 99) fail(`${k}: a whole number from 0 to 99`, 422);
      body[k] = Number(body[k]);
    }
    for (const k of ["va_sc_od", "va_sc_os", "va_cc_od", "va_cc_os"]) if (body[k] != null) {
      const m = String(body[k]).trim().toUpperCase().match(/^(20\/[1-9]\d{1,2})\s*([+-]\s*\d)?$|^(CF|HM)(?:\s*@?\s*(\d{1,2})\s*FT)?$|^(LP|NLP)$/);
      if (!m) fail(`${k}: write it like 20/25, 20/25-2, CF, CF 3 ft, HM, LP or NLP`, 422);
      body[k] = m![5] ?? (m![1] ? m![1] + (m![2] ? " " + m![2].replace(/\s/g, "") : "") : m![3] + (m![4] ? ` ${m![4]} FT` : ""));
    }
    if (body.chief_complaint != null) body.chief_complaint = String(body.chief_complaint).trim() || null;
    const old: Row = { ...db.findings[p[1]], chief_complaint: e!.chief_complaint }, conflicts: Row = {}, replaces: Row = body.replaces ?? {}; delete body.replaces;
    for (const [k, v] of Object.entries(body)) if (old[k] != null && String(old[k]) !== String(v) && replaces[k] !== String(old[k])) conflicts[k] = { on_file: String(old[k]), new: v == null ? "" : String(v) };
    if (Object.keys(conflicts).length && q.get("confirm") !== "true") fail("different from what is on file", 409, { conflicts });
    e!.status = "in-progress";
    if ("chief_complaint" in body) e!.chief_complaint = body.chief_complaint;
    delete old.chief_complaint; delete body.chief_complaint;
    if (!Object.keys(body).length) return done({ chief_complaint: e!.chief_complaint });
    db.findings[p[1]] = { ...old, ...body }; return done(db.findings[p[1]]);
  }
  if (p[2] === "intake-done") {
    const f = db.findings[p[1]] ?? {};
    if (!["va_sc_od", "va_sc_os", "va_cc_od", "va_cc_os", "iop_od", "iop_os"].some((k) => f[k] != null)) fail("enter at least vision or pressure before marking intake complete", 422);
    const e = db.encounters.find((x) => x.encounter_id === p[1])!;
    e.intake_done_at = now(); return done(e);
  }
  if (p[2] === "process") {
    const e = openEnc(p[1]), sent = mask(body.transcript, e), f = db.findings[p[1]] ?? {};
    const baseline: Row = {}; for (const k of ["va_sc_od", "va_sc_os", "va_cc_od", "va_cc_os", "iop_od", "iop_os"]) if (f[k] != null) baseline[k] = f[k];
    const r = scribe(sent);
    r.review = review(r, sent, baseline);
    const out = { ...r, drugs_heard: drugsHeard(sent), problems: check(r.billing), alerts: alerts(e.patient_id, db, r.medications), total_charges: total(r.billing),
      model: "mock keyword parser (simulated, not AI)", simulated: true, prompt_version: "demo" };
    // While dictating: a preview only, never stored, so it can never be signed (same rule as the API).
    if (q.get("provisional") === "true") return { sent_to_llm: sent, baseline, provisional: true, draft_version: null, ...out };
    const version = Math.max(0, ...db.notes.filter((n) => n.encounter_id === p[1]).map((n) => n.version)) + 1;
    db.notes.push({ note_id: uid(), encounter_id: p[1], version, kind: "ai_draft", transcript: body.transcript, content: out, model: "mock keyword parser", created_at: now() });
    return done({ sent_to_llm: sent, baseline, provisional: false, draft_version: version, ...out });
  }
  if (p[2] === "check-meds") return alerts(enc(p[1]).patient_id, db, body.medications ?? []).filter((a) => a.severity === "stop");
  if (p[2] === "medication-list") {
    const on = lists(openEnc(p[1]).patient_id, true).medications, text = `${body.assessment_text ?? ""}\n${body.plan_text ?? ""}`, meds: Row[] = body.medications ?? [];
    const plan = medChanges(on, meds, text), asked = medAsk(on, plan, text, meds), rest = on.filter((r) => !asked.some((q) => q.row === r) && !plan.some((c) => c.old === r));
    return { shown: on.map((m) => m.med_id), changes: plan.map((c) => ({ from: c.old && medLabel(c.old), to: medLabel(c.line) })),
      questions: asked.map((q) => ({ med_id: q.row.med_id, label: medLabel(q.row), eye: q.row.eye, why: q.why })), same: on.filter((r) => !plan.some((c) => c.old === r) && meds.some((m) => continues(r, m))).map(medLabel),
      unclear: medRead(on, text).unclear, others: rest.map((r) => ({ med_id: r.med_id, label: medLabel(r), eye: r.eye })) };
  }
  if (p[2] === "sign") {
    const e = openEnc(p[1]), pid = e.patient_id, ack: string[] = body.acknowledged ?? [];
    const draft = db.notes.filter((n) => n.encounter_id === p[1] && n.kind === "ai_draft").sort((a, b) => b.version - a.version)[0];
    if (!draft) fail("structure the dictation first: there is no draft to sign", 422);
    if (body.draft_version !== draft.version) fail(`draft ${body.draft_version} is not the latest (version ${draft.version}); review the latest draft`, 409);
    const problems = check(body.billing);
    if (problems.length) fail(problems.join("; "), 422);
    // As backend/app/signing.py: items re-derived from the stored draft; clearing a field drops that field's
    // unsupported/laterality/uncertain items; nothing else is cleared by an edit; only explicit acks count.
    const cleared = (f: string | null) => f != null && body.findings[f] in { "": 1, null: 1, undefined: 1 } && draft.content.findings[f] != null;
    const items = review(draft.content, mask(draft.transcript, e), Object.fromEntries(["iop_od", "iop_os"].map((k) => [k, db.findings[p[1]]?.[k]])))
      .filter((i: Row) => BLOCKING.includes(i.kind) && !(cleared(i.field) && i.kind !== "contradiction"));
    const open = [...items.filter((i: Row) => !ack.includes(`${i.kind}:${i.field ?? "-"}`)).map((i: Row) => i.message),
      ...(String(body.findings.assessment_text ?? "").trim() ? [] : ["an assessment is required before signing"]),
      ...alerts(pid, db, body.medications ?? []).filter((a) => a.severity === "stop" && !ack.includes(a.id)).map((a) => a.message)];
    if (open.length) fail(open.map((m) => "resolve before signing: " + m).join("; "), 422);
    if (db.claims.some((c) => c.encounter_id === p[1])) fail("this visit already has a claim", 409);
    // As the API: only the recalls the physician names are completed; checked before anything is written.
    const fulfilled: string[] = [...new Set<string>(body.fulfilled_recalls ?? [])].filter((id) => !db.recalls.some((r) => r.recall_id === id && r.patient_id === pid && r.status === "closed"));
    for (const rid of fulfilled)
      if (!db.recalls.some((r) => r.recall_id === rid && r.patient_id === pid && ["due", "scheduled"].includes(r.status)))
        fail(`recall ${rid} is not an open recall of this patient`, 422);
    const onList = lists(pid, true).medications, seen = body.medication_list, planText = `${body.findings.assessment_text ?? ""}\n${body.findings.plan_text ?? ""}`,
      medPlan = medChanges(onList, body.medications ?? [], planText).map((c) => (seen ? c : { ...c, old: null }));
    if (seen && (seen.shown.length !== onList.length || onList.some((m) => !seen.shown.includes(m.med_id))))
      fail("The patient's medication list was changed by someone else meanwhile. Nothing was saved: open Review & sign again to see the list as it is now.", 409, { code: "medication_list_changed" });
    const answers: Record<string, Row> = Object.fromEntries((seen?.answers ?? []).map((a: Row) => [a.med_id, a]));
    const asked = medAsk(onList, medPlan, planText, body.medications ?? []);
    db.findings[p[1]] = { ...db.findings[p[1]], ...Object.fromEntries(Object.entries(body.findings).filter(([, v]) => v != null)) };
    const given = doneToday({ billing: body.billing, treatments: body.treatments }).map((t) => ({ ...t, drug: t.drug?.trim() || null, lot: t.lot?.trim() || null }));
    for (const t of given) {
      db.treatments!.push({ treatment_id: uid(), patient_id: pid, encounter_id: p[1], ...t, done_on: e.date_of_service, note: null, source: "signed visit", recorded_by_name: "Dr. Demo Provider", recorded_at: now() });
      if (NEEDS_DRUG.includes(t.code) && !t.drug) task(db, pid, p[1], "clinical", drugAsk({ ...t, done_on: e.date_of_service }), t.eye, "technician", null,
        "The signed note does not say which drug it was. Look it up in the injection log or ask the physician, then add it on the patient's chart under Treatments.");
    }
    const version = Math.max(0, ...db.notes.filter((n) => n.encounter_id === p[1]).map((n) => n.version)) + 1;
    db.notes.push({ note_id: uid(), encounter_id: p[1], version, kind: "signed", transcript: draft?.transcript ?? null, created_at: now(),
      content: { findings: db.findings[p[1]], billing: body.billing, orders: body.orders ?? [], medications: body.medications ?? [], follow_up: body.follow_up,
        treatments: given, recalls_fulfilled: fulfilled, acknowledged: ack, draft_version: draft.version, draft_simulated: true } });
    for (const d of body.billing.icd10_codes)
      if (!db.problems.some((x) => x.patient_id === pid && x.code === d.code && x.status === "active" && (x.eye === d.eye || x.eye === "OU" || [x.eye, d.eye].includes("NA"))))   // shortcut: the server also ends an outdated stage
        db.problems.push({ problem_id: uid(), patient_id: pid, encounter_id: p[1], code: d.code, description: d.description, eye: d.eye, status: "active", source: "signed visit", recorded_at: now() });
    db.recalls.filter((r) => fulfilled.includes(r.recall_id))
      .forEach((r) => Object.assign(r, { status: "done", fulfilled_by_encounter: p[1], done_at: now(), done_by: me.sub }));
    db.recalls.filter((r) => fulfilled.includes(r.recall_id)).forEach(lateOver);
    const from = db.appointments.find((a) => a.encounter_id === p[1] && a.status === "checked-in")?.recall_id;   // booked from it, left open: book again
    db.recalls.filter((r) => r.recall_id === from && r.status === "scheduled").forEach((r) => { r.status = "due"; lateOver(r); });
    const add = (m: Row, erx: string) => { const row = { ...m, med_id: uid(), patient_id: pid, encounter_id: p[1], status: "active", erx_status: erx, source: "signed visit", recorded_at: now() }; db.medications.push(row); return row; };
    const stopMed = (m: Row, why: string, by: string | null = null) => {
      const at = db.medications.findIndex((x) => x.med_id === m.med_id);
      db.medications[at] = { ...db.medications[at], status: "stopped", stopped_at: now(), stopped_reason: why, stopped_by_name: "Dr. Demo Provider", replaced_by: by };
    };
    for (const q of asked.filter((x) => !(x.row.med_id in answers)))
      task(db, pid, p[1], "clinical", `Medication list: is it stopped? ${medLabel(q.row)}`, q.row.eye, "technician", null, `${q.why} It is still on the patient's list, and nobody said at signing. Ask the physician; if it is stopped, press Stop on the chart. Close with the answer.`);
    const unclear = seen?.unclear_settled ? [] : medRead(onList, planText).unclear;
    if (unclear.length)
      task(db, pid, p[1], "clinical", "Medication list: which medication does the plan stop?", null, "technician", null, `The plan: ${unclear.map((x) => `“${x}”`).join(" ")} No line of the patient's list was recognised in it, and nobody said at signing. Ask the physician; if one is stopped, press Stop on the chart. Close with the answer.`);
    for (const m of onList.filter((x) => answers[x.med_id]?.stop && !medPlan.some((c) => c.old === x))) {
      const eye = m.eye === "OU" ? answers[m.med_id].eye : null;
      stopMed(m, eye ? `stopped for the ${eye === "OD" ? "right" : "left"} eye at a signed visit, the other eye goes on` : "stopped at a signed visit");
      if (eye) add({ name: m.name, sig: m.sig, eye: eye === "OD" ? "OS" : "OD" }, "n/a");
    }
    for (const c of medPlan) {
      const m = c.line, row = add(m, "not-sent");
      if (c.old) stopMed(c.old, "directions changed at a signed visit", row.med_id);
      task(db, pid, p[1], "rx", `Prescription not sent electronically: ${[m.name, m.eye, m.sig].filter((x) => x && x !== "NA").join(" ")}`, m.eye, "technician", null,
        "Electronic prescribing is not live. Print it for the physician's signature or call it in; close with the pharmacy and how it was sent.");
    }
    for (const o of body.orders ?? []) {
      const kind = o.kind === "referral" ? "referral" : "order", plain = (s: string) => s.toLowerCase().replace(/[ .]+$/, ""), soon = isUrgent(o.title) ? enc(p[1]).date_of_service : null;
      // ordered again while the first one is still open: that task stays; a title that names a time can be a second, later order (as in the API)
      const old = NAMES_A_TIME.test(o.title) ? [] : db.tasks.filter((t) => t.status === "open" && t.patient_id === pid && t.kind === kind && t.eye === o.eye && plain(t.title) === plain(o.title) && t.encounter_id !== p[1]);
      for (const t of old) Object.assign(t, { detail: [t.detail, `Ordered again on ${today()}.`].filter(Boolean).join("\n"), urgent: t.urgent || !!soon, due_on: t.due_on ? [t.due_on, soon ?? today()].sort()[0] : soon });
      if (!old.length) task(db, pid, p[1], kind, o.title, o.eye, kind === "referral" ? "frontdesk" : "technician", soon, null, !!soon);
    }
    const due = recallDue(body.follow_up, enc(p[1]).date_of_service) ?? recallDue(body.findings.plan_text, enc(p[1]).date_of_service);
    if (due) {
      const reason = (body.findings.assessment_text ?? "follow-up").slice(0, 200);
      db.recalls.push({ recall_id: uid(), patient_id: pid, encounter_id: p[1], due_on: due, reason, status: "due", created_at: now() });
    } else task(db, pid, p[1], "follow-up", "No return interval in the signed plan", null, "frontdesk", null,
      "The signed note names no follow-up interval. Check the plan; book a return visit if one is expected, otherwise close with 'none needed per plan'.");
    const cover = [...db.eligibility].reverse().find((x) => x.patient_id === pid);
    const b = body.billing, reasons = [...b.ncci_flags, ...(!pat(pid).insurance_payer_id ? [NO_INSURER] : cover?.active === false ? [`insurance was not active when checked on ${ymd(new Date(cover.checked_at))}: update it before sending, or the payer may refuse`] : [])];
    const claim = { claim_id: uid(), encounter_id: p[1], total_charges: total(b).toFixed(2), cpt_codes: [b.visit_code, ...b.procedures, ...b.diagnostics], icd10_codes: b.icd10_codes,
      clearinghouse_status: reasons.length ? "review" : "queued", review_reasons: reasons, clearinghouse_ref: null, status_detail: null, created_at: now(), created: Date.now(),
      environment: "test", coding_version: "demo-2026.1 (demo subset, not authoritative)" };
    db.claims.unshift(claim);
    if (reasons.length) task(db, pid, p[1], "claim-review", "Review claim: " + reasons.join("; "), null, "biller");
    Object.assign(db.encounters.find((x) => x.encounter_id === p[1])!, { status: "signed", signed_at: now(), physician_seconds: body.telemetry?.active_seconds ?? null,
      edits: body.telemetry?.edits ?? null, uncertain_count: ack.length, telemetry: body.telemetry ?? null });
    return done({ status: "signed", note_version: version, claim, ncci_flags: b.ncci_flags, claim_review: reasons, recall_due: due, recalls_fulfilled: fulfilled });
  }
  if (p[2] === "amend") {
    const e = enc(p[1]);
    if (role !== "provider" || !["signed", "billed"].includes(e.status)) fail("only the signing provider can amend a signed note", 409);
    const version = Math.max(0, ...db.notes.filter((n) => n.encounter_id === p[1]).map((n) => n.version)) + 1;
    const n = { note_id: uid(), encounter_id: p[1], version, kind: "amendment", content: { text: body.text }, created_at: now() };
    db.notes.push(n); return done(n);
  }

  // work queues, claims, reports
  if (path === "/imaging/unread") return [];   // no image storage in the browser demo
  const ASK = "Confirm codes for a corrected claim";
  // Codes (with their side) beyond the last claim the physician confirmed, else the one they signed: backend/app/claims.py.
  const keys = (x: Row) => [...x.cpt_codes.map((l: Row) => [l.code, ...["RT", "LT", "50", "E1", "E2", "E3", "E4"].filter((s) => l.modifiers.includes(s))].join("-")), ...(x.icd10_codes ?? []).map((d: Row) => d.code)].sort() as string[];
  const vouched = (c: Row): string[] => db.notes.filter((n) => n.encounter_id === c.encounter_id && n.content.billing_codes).at(-1)?.content.billing_codes
    ?? keys(db.claims.find((x) => x.encounter_id === c.encounter_id && !x.replaces_claim_id)!);
  const unsigned = (c: Row): string[] => {
    if (!c.replaces_claim_id || c.frequency_code === "8") return [];
    const ok = [...vouched(c)];
    return keys(c).filter((k) => { const i = ok.indexOf(k); if (i >= 0) ok.splice(i, 1); return i < 0; });
  };
  if (path === "/tasks/overlooked") {   // as overlooked() in backend/app/main.py
    need(role, "provider");
    const from = (t: Row) => t.due_on ?? ymd(new Date(t.created_at));
    const N = "(\\d{1,2}|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)", OR = `(?: ?(?:-|to|or) ?${N})?[ -]?`;
    const num = (x: string) => (/^\d/.test(x) ? +x : Math.max(1, ["", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"].indexOf(x.toLowerCase())));
    const unit: Record<string, number> = { day: 1, week: 7, wk: 7, month: 30, mo: 30, year: 365, yr: 365 };
    const after = (t: Row) => {
      if (t.urgent) return 0;
      if (["rx", "clinical"].includes(t.kind)) return 2;
      if (t.due_on) return 14;
      const w = t.title.match(new RegExp(`\\bwithin (?:the next )?${N}${OR}(day|week)s?\\b|\\bthis (week)\\b|\\bby (?:mon|tues|wednes|thurs|fri|satur|sun)(day)\\b`, "i"));
      if (w) return Math.min(14, w[1] ? num(w[2] ?? w[1]) * unit[w[3].toLowerCase()] : 7);
      const l = t.title.match(new RegExp(`^(?!.*\\b(?:return|rtc|see me|back|follow|last|past|none|not?|since|worse)\\b)[^,;:.]* in ${N}${OR}(day|week|wk|month|mo|year|yr)s?\\.?$`, "i"));
      const days = l ? num(l[2] ?? l[1]) * unit[l[3].toLowerCase()] : 14;
      return l ? Math.min(days + Math.min(14, days), t.kind === "referral" ? 14 : 9999) : 14;
    };
    const coming = (a: Row) => a.status === "scheduled" && ymd(new Date(a.starts_at)) >= today();
    const booked = (r: Row) => r.status === "scheduled" && db.appointments.some((a) => a.recall_id === r.recall_id
      && (coming(a) || (a.status === "checked-in" && ["queued", "in-progress"].includes(db.encounters.find((e) => e.encounter_id === a.encounter_id)?.status))));
    // an order "at next visit" is not late while that visit is still to come (VISIT_AHEAD and scan_orders.py)
    const ahead = (t: Row) => {
      if (t.kind !== "order" || t.urgent || t.due_on || !/^(?:repeat )?(?:visual fields?|hvf|oct(?: macula| nerve| optic nerve)?|fundus photos?|dilated exam)(?: ou| od| os| (?:both|right|left) eyes?)? (?:at |on )?(?:the )?next visit\.?$/i.test(t.title)) return false;
      const by = db.encounters.find((e) => e.encounter_id === t.encounter_id), r = db.recalls.filter((x) => x.encounter_id === t.encounter_id && x.status !== "done").sort((a, b) => a.due_on.localeCompare(b.due_on))[0];
      return !!r && r.status !== "closed" && !!by && (booked(r) || waits(db, r)[1] >= today()) && !db.encounters.some((e) => e.patient_id === t.patient_id && e.status !== "cancelled" && e.date_of_service > by.date_of_service && e.date_of_service < today());
    };
    const recalls = db.recalls.filter((r) => r.encounter_id && (r.status === "due" || (r.status === "scheduled" && !booked(r)))).map((r) => {
      const [days, last] = waits(db, r);
      const next = db.appointments.filter((a) => a.patient_id === r.patient_id && coming(a)).map((a) => ymd(new Date(a.starts_at))).sort()[0];
      return { ...r, last, kind: "recall", title: `Return visit not booked: ${r.reason ?? "follow-up"}`, role: "frontdesk", urgent: days <= 3, detail: [db.patients.find((x) => x.patient_id === r.patient_id)?.phone, next && `has an appointment on ${next}, not booked for this`].filter(Boolean).join(" · ") } as Row;
    }).filter((r) => r.last < today());
    return [...recalls, ...db.tasks.filter((t) => t.status === "open" && t.role !== "provider" && ["order", "referral", "rx", "clinical"].includes(t.kind) && from(t) < ymd(addDays(-after(t))) && !ahead(t))]
      .sort((a, b) => Number(b.urgent ?? false) - Number(a.urgent ?? false) || from(a).localeCompare(from(b))).map((t) => withName(db, t));
  }
  if (path.startsWith("/tasks") && p.length === 1) {
    if (q.get("role") && q.get("role") !== role && role !== "admin") fail("you can only see your own role's queue", 403);
    return db.tasks.filter((t) => t.role === (q.get("role") ?? role) && t.status === (q.get("status") ?? "open"))
      .sort((a, b) => Number(b.urgent ?? false) - Number(a.urgent ?? false) || (a.due_on ?? ymd(new Date(a.created_at))).localeCompare(b.due_on ?? ymd(new Date(b.created_at)))).map((t) => (t.patient_id ? withName(db, t) : t));
  }
  if (p[0] === "tasks" && p[2] === "done") {
    const t = db.tasks.find((x) => x.task_id === p[1] && x.status === "open" && (x.role === role || role === "admin")) ?? fail("task not found, not yours, or already done", 409);
    const what = String(body?.resolution ?? "").trim(), how = body?.outcome ?? "done";
    if (what.length < 2) fail("say what was done", 422);
    if ((how === "waiting") !== !!body?.check_on) fail("check_on goes with outcome 'waiting', and only with it", 422);
    const outdated = (why: string) => db.tasks.filter((x) => x.status === "open" && x.role === "provider" && x.title === `Still waiting: ${t.title}` && x.patient_id === t.patient_id && x.encounter_id === t.encounter_id && x.eye === t.eye)
      .forEach((x) => Object.assign(x, { status: "done", done_at: now(), done_by: me.sub, resolution: `out of date: ${why}` }));
    if (how === "waiting") {
      if (body.check_on < ymd(new Date()) || body.check_on > ymd(addDays(180))) fail("check_on must be from today to 180 days ahead", 422);
      if (t.urgent && body.check_on > ymd(addDays(7))) fail("this is urgent: look again within 7 days", 422);
      outdated("put on hold again");
      if (t.urgent && t.role !== "provider" && ["order", "referral", "rx", "clinical"].includes(t.kind))   // the API also tells them after 90 days
        task(db, t.patient_id, t.encounter_id, "clinical", `Still waiting: ${t.title}`, t.eye, "provider", null, `${what} (put on hold until ${body.check_on})\nDecide whether the patient needs something else.`, true);
      return done(Object.assign(t, { due_on: body.check_on, detail: [t.detail, `${ymd(new Date())}: ${what}`].filter(Boolean).join("\n") }));
    }
    outdated("the task was closed");
    Object.assign(t, { status: how === "done" ? "done" : "cancelled", done_at: now(), done_by: me.sub, resolution: what + (body?.result_to_read === false ? " (closed as: no result left to read)" : "") });
    const title = t.kind === "referral" ? (how === "done" ? "Read the report" : "No report") : how === "not-done" && ["order", "rx", "clinical"].includes(t.kind) ? "Not done" : t.kind === "order" && body?.result_to_read !== false ? "Read the result" : null;
    if (title && t.role !== "provider")
      task(db, t.patient_id, t.encounter_id, "clinical", `${title}: ${t.title}`, t.eye, "provider", null, `${what}\nDecide whether the patient needs something else.`, t.urgent);
    return done(t);
  }
  // no demo claim is old enough to be overdue or stuck
  const attention = (c: Row) => !c.closed_at && ["review", "rejected", "error", "denied"].includes(c.clearinghouse_status);
  if (path === "/claims/count") return { attention: db.claims.filter((c) => !c.superseded_at && attention(c)).length };
  if (path === "/claims") {
    // The "billing worker" + pretend clearinghouse: a queued claim gets its 999 + 277CA a few seconds later.
    for (const c of db.claims) if (["queued", "pending"].includes(c.clearinghouse_status) && Date.now() - c.created > 4000) {
      const e = db.encounters.find((x) => x.encounter_id === c.encounter_id)!, pt = pat(e.patient_id);
      const ok = !!pt.insurance_member_id;
      Object.assign(c, { clearinghouse_status: ok ? "accepted" : "rejected", clearinghouse_ref: "DEMO-" + c.claim_id.slice(0, 8), ack_999: "A (stub)",
        ack_277ca: ok ? "A1:20 accepted for processing (stub)" : "A7:164 rejected: member number missing (stub)", status_detail: "demo clearinghouse: nothing was sent" });
      if (ok) e.status = "billed";
    }
    save(db);
    return db.claims.filter((c) => !c.superseded_at).map((c) => { const e = enc(c.encounter_id); return { ...c, attention: attention(c), waiting_for_confirmation: c.closed_at ? [] : unsigned(c), can_answer: !c.closed_at && role === "provider" && e.provider_id === me.sub && unsigned(c).length > 0, provider_name: "the physician", no_insurer: !pat(e.patient_id).insurance_payer_id, first_name: e.first_name, last_name: e.last_name, date_of_service: e.date_of_service }; });
  }
  if (p[0] === "claims") {
    need(role, ...(p.length === 2 ? ["biller", "admin", "provider"] : p[2] === "answer" ? ["provider"] : ["biller", "admin"]));
    const c = db.claims.find((x) => x.claim_id === p[1]) ?? fail("claim not found", 404);
    const closeTasks = () => db.tasks.filter((t) => t.encounter_id === c.encounter_id && t.status === "open" && (t.kind === "claim-review" || t.title === ASK)).forEach((t) => Object.assign(t, { status: "done", done_at: now() }));
    // as claim_cancelled, _standing and _voidable in backend/app/claims.py; db.claims is newest first
    const all = db.claims.filter((x) => x.encounter_id === c.encounter_id), back = (x: Row) => x.frequency_code === "8" && x.clearinghouse_status === "paid";
    const gone = new Set<string>(all.filter(back).map((x) => x.original_ref));
    for (const x of all) if (gone.has(x.payer_claim_number) && x.original_ref) gone.add(x.original_ref);   // what it had replaced
    const cancelled = (x: Row) => gone.has(x.payer_claim_number) || (gone.has(x.original_ref) && (x.clearinghouse_status !== "paid" || x.frequency_code === "8"));
    const standing = all.filter((x) => !cancelled(x) && x.frequency_code !== "8"), live = all.find((x) => !x.superseded_at)!;
    const paidOne = ["review", "rejected", "denied", "paid"].includes(live.clearinghouse_status) && !(live.frequency_code === "8" && live.clearinghouse_status === "review" && !live.closed_at)
      ? standing.find((x) => x.clearinghouse_status === "paid") : undefined;
    const off = rules(db).self_pay_discount, pt = pat(enc(c.encounter_id).patient_id);
    const selfPay = !c.superseded_at && !c.closed_at && c.frequency_code !== "8" && ["review", "rejected", "error"].includes(c.clearinghouse_status) && all.every((x) => x.paid_amount == null && x.clearinghouse_status !== "denied" && !x.payer_claim_number && !x.original_ref)
      ? { unsure: false, charges: c.total_charges, discount: off, no_fee: [], amount: (Math.round(Number(c.total_charges) * (100 - off)) / 100).toFixed(2), insurer: pt.insurance_payer_id || pt.insurance_member_id || null } : null;
    if (p.length === 2) return { ...c, self_pay: selfPay, insurers: [], insurer_changed: false, voidable: paidOne ? [{ payer_id: null, payer_number: paidOne.payer_claim_number, paid_amount: paidOne.paid_amount }] : [], waiting_for_confirmation: unsigned(c), confirmed_codes: vouched(c), claim_codes: keys(c), payer_number: cancelled(c) ? null : c.payer_claim_number ?? c.original_ref, cancelled: cancelled(c), payer_processed: standing.some((x) => x.paid_amount != null), auth_on_file: null, versions: all.map((x) => ({ ...x, cancelled: cancelled(x) })).reverse() };
    if (c.superseded_at) fail("this claim was already replaced by a corrected one; reload the list", 409);
    if (p[2] === "answer") {
      const pid = enc(c.encounter_id).patient_id, codes = unsigned(c);
      if (c.closed_at || c.clearinghouse_status !== "review" || !codes.length) fail("this claim changed or no longer waits for these codes; reload it", 409);
      if (body.supported) db.notes.push({ note_id: uid(), encounter_id: c.encounter_id, kind: "amendment", created_at: now(), content: { text: body.text, billing_codes: keys(c) },
        version: Math.max(0, ...db.notes.filter((n) => n.encounter_id === c.encounter_id).map((n) => n.version)) + 1 });
      c.status_detail = body.supported ? null : `Physician did not support ${codes.join(", ")}: ${body.text}`;
      closeTasks();
      task(db, pid, c.encounter_id, "claim-review", `Physician ${body.supported ? "confirmed" : "did NOT support"} ${codes.join(", ")}`, null, "biller", null, body.text);
      return done({ supported: body.supported });
    }
    if (p[2] === "correct") {   // as backend/app/claims.py, with the demo's shorter code checks
      if (!["review", "rejected", "error", "denied", "paid"].includes(c.clearinghouse_status)) fail(`a claim that is ${c.clearinghouse_status} cannot be corrected yet`, 409);
      const problems = check({ visit_code: body.cpt_codes[0], procedures: body.cpt_codes, diagnostics: [], icd10_codes: body.icd10_codes, ncci_flags: [] });
      problems.push(...body.cpt_codes.filter((l: Row) => !(l.code in FEES)).map((l: Row) => `${l.code} is not in the demo code set`));
      if (problems.length) fail(problems.join("; "), 422);
      const ref = body.payer_claim_number ?? (cancelled(c) ? null : c.payer_claim_number ?? c.original_ref) ?? null;
      const n: Row = { claim_id: uid(), encounter_id: c.encounter_id, cpt_codes: body.cpt_codes, icd10_codes: body.icd10_codes,
        total_charges: body.cpt_codes.reduce((s: number, l: Row) => s + (FEES[l.code] ?? 0), 0).toFixed(2), clearinghouse_status: "review",
        review_reasons: ["corrected claim: approve before it is sent", ...(pt.insurance_payer_id ? [] : [NO_INSURER])], correction_reason: body.reason, replaces_claim_id: c.claim_id, corrected_by_name: "demo biller",
        frequency_code: ref ? "7" : "1", original_ref: ref, prior_auth_number: body.prior_auth_number, clearinghouse_ref: null, status_detail: null,
        created_at: now(), created: Date.now(), environment: "test", coding_version: c.coding_version };
      c.superseded_at = now(); db.claims.unshift(n);
      const pid = enc(c.encounter_id).patient_id, waiting = unsigned(n);
      closeTasks();
      task(db, pid, c.encounter_id, "claim-review", "Approve corrected claim", null, "biller");
      if (waiting.length) task(db, pid, c.encounter_id, "clinical", ASK, null, "provider", null, `The corrected claim bills ${keys(n).join(", ")}. Signed or confirmed so far: ${vouched(n).join(", ")}. Biller's reason: ${body.reason}`);
      return done({ ...n, waiting_for_confirmation: waiting });
    }
    if (p[2] === "void") {
      if (!paidOne) fail("only a claim the payer paid can be taken back, once, and not while another version is with the payer; reload the list", 409);
      const n: Row = { ...paidOne!, claim_id: uid(), clearinghouse_status: "review", review_reasons: [`takes back payer claim ${paidOne!.payer_claim_number}: the payer will want its ${paidOne!.paid_amount} back`],
        correction_reason: body.reason, replaces_claim_id: c.claim_id, corrected_by_name: "demo biller", frequency_code: "8", original_ref: paidOne!.payer_claim_number, payer_claim_number: null, paid_amount: null,
        patient_responsibility: null, posted_at: null, superseded_at: null, approved_by: null, clearinghouse_ref: null, ack_999: null, ack_277ca: null, status_detail: null, created_at: now(), created: Date.now() };
      c.superseded_at = now(); db.claims.unshift(n);
      closeTasks();
      task(db, enc(c.encounter_id).patient_id, c.encounter_id, "claim-review", "Approve taking back a paid claim", null, "biller");
      return done(n);
    }
    if (p[2] === "bill-patient") {
      if (!selfPay) fail("only a visit that no insurer has received a claim for can be billed to the patient; reload the list", 409);
      if (selfPay!.insurer && !body.not_insured) fail("the patient's chart names an insurer: confirm that it does not cover this visit", 409);
      if (unsigned(c).length) fail(`waiting for the physician: ${unsigned(c).join(", ")}`, 409);
      if (body.amount !== selfPay!.amount) fail("the amount changed: reload the claim", 409);
      Object.assign(c, { closed_at: now(), closed_reason: body.reason, closed_by_name: "demo biller", self_pay_amount: selfPay!.amount });
      closeTasks();
      return done(c);
    }
    if (p[2] === "close") {
      if (c.closed_at || !["review", "rejected", "error", "denied"].includes(c.clearinghouse_status)) fail("this claim is already closed or replaced, is paid, or is still on its way; reload the list", 409);
      Object.assign(c, { closed_at: now(), closed_reason: body.reason, closed_by_name: "demo biller" });
      closeTasks();
      return done(c);
    }
    if (c.closed_at) fail("this claim was closed; correct it to bill it again", 409);
    if (p[2] === "approve") {
      if (c.clearinghouse_status !== "review") fail("claim not waiting for review", 409);
      if (!pt.insurance_payer_id) fail(NO_INSURER, 409);
      if (unsigned(c).length) fail(`waiting for the physician: ${unsigned(c).join(", ")} is not in the signed note's codes`, 409);
      Object.assign(c, { clearinghouse_status: "queued", approved_by: me.sub, created: Date.now(), next_attempt_at: now() });
      closeTasks();
    } else if (p[2] === "remit") {
      if (c.clearinghouse_status !== "accepted") fail("only an accepted claim can be paid or denied", 409);
      const t = c.frequency_code === "8" ? 0 : Number(c.total_charges), pr = Math.min(40, t), paid = Math.max(0, Math.round((t * 0.8 - pr) * 100) / 100);
      Object.assign(c, { clearinghouse_status: "paid", paid_amount: paid.toFixed(2), patient_responsibility: pr.toFixed(2), posted_at: now(), payer_claim_number: "DEMO-PCN-" + c.claim_id.slice(0, 8).toUpperCase(), status_detail: c.frequency_code === "8" ? "stub 835: claim taken back, the earlier payment is reversed" : "stub 835: not a real payment" });
    } else if (p[2] === "resubmit") {
      if (!["rejected", "error"].includes(c.clearinghouse_status)) fail("only a rejected or failed (error) claim can be resubmitted as it is; correct a denied one", 409);
      if (!pt.insurance_payer_id) fail(NO_INSURER, 409);
      Object.assign(c, { clearinghouse_status: "queued", created: Date.now(), next_attempt_at: now() });
    }
    return done(c);
  }
  if (path.startsWith("/reports/metrics")) {
    const s = db.encounters.filter((e) => e.signed_at), t = s.filter((e) => e.physician_seconds != null).map((e) => e.physician_seconds).sort((a, b) => a - b);
    const med = t.length ? (t.length % 2 ? t[(t.length - 1) / 2] : (t[t.length / 2 - 1] + t[t.length / 2]) / 2) : null;
    const avg = (xs: number[]) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null);
    const live = db.claims.filter((c) => !c.superseded_at);
    const by: Row = {}; for (const c of live) { const k = c.closed_at ? "closed" : c.frequency_code === "8" && c.clearinghouse_status === "paid" ? "taken back" : c.clearinghouse_status; by[k] = (by[k] ?? 0) + 1; }
    return { days: 30, visits: { signed: s.length, timed: t.length, median_seconds: med, share_under_60s: avg(t.map((x) => +(x < 60))),
      mean_edits: avg(s.filter((e) => e.edits != null).map((e) => e.edits)), share_with_review_items: avg(s.map((e) => +((e.uncertain_count ?? 0) > 0))) },
      claims_by_status: Object.entries(by).map(([status, n]) => ({ status, n })), source: "browser-measured per visit",
      telemetry_medians: Object.fromEntries(["active_seconds", "dictation_seconds", "review_seconds", "idle_seconds", "background_seconds",
        "open_to_context_ms", "dictation_start_ms", "partial_latency_ms", "final_transcript_ms", "structuring_ms", "edits", "manual_entries"]
        .map((k) => { const xs = s.map((e) => e.telemetry?.[k]).filter((x) => x != null).sort((a, b) => a - b);
          return [k, xs.length ? (xs.length % 2 ? xs[(xs.length - 1) / 2] : (xs[xs.length / 2 - 1] + xs[xs.length / 2]) / 2) : null]; })),
      claims_without_manual_touch: avg(live.map((c) => +(!c.approved_by && !c.review_reasons?.length))),
      visits_with_technician_data: avg(s.map((e) => +(db.findings[e.encounter_id]?.iop_od != null || db.findings[e.encounter_id]?.va_sc_od != null))) };
  }
  if (path.startsWith("/recalls") && p.length === 1) {
    return db.recalls.filter((r) => r.status === (q.get("status") ?? "due")).sort((a, b) => a.due_on.localeCompare(b.due_on)).map((r) => {
      const last = db.appointments.filter((a) => a.recall_id === r.recall_id).sort((a, b) => a.starts_at.localeCompare(b.starts_at)).at(-1);
      const nxt = db.appointments.filter((a) => a.patient_id === r.patient_id && free(db, a) && a.status === "scheduled" && a.starts_at > now())
        .sort((a, b) => a.starts_at.localeCompare(b.starts_at))[0];
      return { ...withName(db, r), phone: pat(r.patient_id).phone, late_after: r.encounter_id ? waits(db, r)[1] : null, last_status: last?.status ?? null, last_starts_at: last?.starts_at ?? null, provider_id: PROVIDER,
        other_appointment_id: nxt?.appointment_id ?? null, other_starts_at: nxt?.starts_at ?? null, other_reason: nxt?.reason ?? null };
    });
  }
  if (p[0] === "recalls") {
    const r = db.recalls.find((x) => x.recall_id === p[1] && x.status === "due") ?? fail("follow-up not found, already closed, or booked", 409);
    if (p[2] === "close") {
      const reason = String(body.reason ?? "").trim();
      if (reason.length < 3) fail("say why no visit is needed", 422);
      Object.assign(r, { status: "closed", closed_reason: reason, done_at: now(), done_by: me.sub });
      if (r.encounter_id && role !== "provider") task(db, r.patient_id, r.encounter_id, "follow-up", `Follow-up closed without a visit: ${reason}`, null, "provider", null,
        `Due ${r.due_on} for ${r.reason}. Decide whether the patient needs contacting.`);
      return done(r);
    }
    const a = body.appointment_id ? db.appointments.find((x) => x.appointment_id === body.appointment_id && x.patient_id === r.patient_id && free(db, x) && x.status === "scheduled") ?? fail("not an upcoming appointment of this patient", 409)
      : { appointment_id: uid(), patient_id: r.patient_id, provider_id: body.provider_id ?? PROVIDER, starts_at: body.starts_at, reason: r.reason, status: "scheduled", encounter_id: null };
    if (!body.appointment_id) db.appointments.push(a);
    r.status = "scheduled"; a.recall_id = r.recall_id;
    return done({ ...a, late: bookedLate(r, a), also_then: alsoThen(a) });
  }
  fail("not in the demo", 404);
}
