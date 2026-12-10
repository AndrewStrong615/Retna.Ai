// Demo backend that runs in the browser (NEXT_PUBLIC_DEMO=1): the same endpoints as the FastAPI
// app, kept in localStorage with made-up patients. Used for the public demo site, which has no
// server. It mirrors backend/app (mock scribe, de-identification, coding checks) in simplified form;
// it has none of the real safeguards (RLS, audit log, real MFA) because there is nothing to protect.
const KEY = "aetheris-demo-v1";
const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
const uid = () => (crypto.randomUUID ? crypto.randomUUID() : Math.random().toString(16).slice(2) + Date.now().toString(16));

type Db = { patients: any[]; encounters: any[]; findings: Record<string, any>; claims: any[] };
const USERS = ["provider", "technician", "biller", "admin"].map((r) => ({
  user_id: "u-" + r, email: `${r}@demo.example`, role: r,
  full_name: { provider: "Dr. Demo Provider", technician: "Tia Technician", biller: "Bo Biller", admin: "Ann Admin" }[r]!,
}));
function fresh(): Db {
  const pts = [["Ada", "Synthetic", "1957-03-14"], ["Ben", "Placeholder", "1949-11-02"], ["Cleo", "Mockridge", "1968-06-21"],
    ["Dev", "Fakeworth", "1975-01-30"], ["Eve", "Testova", "1983-09-09"]];
  return { patients: pts.map(([f, l, d], i) => ({ patient_id: "p" + i, first_name: f, last_name: l, dob: d })), encounters: [], findings: {}, claims: [] };
}
function load(): Db { try { return JSON.parse(localStorage.getItem(KEY) || "") as Db; } catch { return fresh(); } }
function save(db: Db) { try { localStorage.setItem(KEY, JSON.stringify(db)); } catch { /* private mode: state lasts this page only */ } }

const b64 = (o: object) => btoa(JSON.stringify(o)).replace(/=+$/, "");
const tokenFor = (u: (typeof USERS)[number]) => `e30.${b64({ sub: u.user_id, role: u.role })}.demo`;
const who = (auth: string | null) => { try { return JSON.parse(atob(auth!.split(".")[1])); } catch { return null; } };
class HttpError extends Error {}
const fail = (msg: string) => { throw new HttpError(msg); };

// ---- de-identification (backend/app/deid.py, shortened) ----
const PATTERNS: [RegExp, string][] = [
  [/\b[\w.+-]+@[\w-]+\.[\w.-]+\b/gi, "[EMAIL]"], [/\bhttps?:\/\/\S+/gi, "[URL]"], [/\b\d{3}-\d{2}-\d{4}\b/g, "[SSN]"],
  [/(?:\+?1[\s.-]?)?\(?\b\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b/g, "[PHONE]"], [/\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b/g, "[DATE]"],
  [/\b\d{4}-\d{2}-\d{2}\b/g, "[DATE]"], [/\b\d{7,}\b/g, "[ID]"],
];
function mask(text: string, p: any) {
  let out = text.replace(PATTERNS[0][0], PATTERNS[0][1]).replace(PATTERNS[1][0], PATTERNS[1][1]);
  for (const n of [p.first_name, p.last_name]) out = out.replace(new RegExp(`\\b${n}\\b`, "gi"), "[PATIENT]");
  out = out.split(p.dob).join("[DOB]");
  for (const [re, tag] of PATTERNS.slice(2)) out = out.replace(re, tag);
  return out;
}

// ---- mock scribe + coding checks (backend/app/scribe.py) ----
const EXAM = ["lids", "conjunctiva", "cornea", "anterior_chamber", "lens", "macula", "optic_nerve", "periphery"];
const SYN: Record<string, string> = { lids: "lids?|lashes", conjunctiva: "conj(?:unctiva)?|sclera", cornea: "cornea|k\\b",
  anterior_chamber: "a/?c\\b|anterior chamber|cells?|flare", lens: "lens|cataract", macula: "macula|fovea",
  optic_nerve: "(?:optic )?nerve|disc|c/d", periphery: "periphery|retina" };
const DX: [RegExp, Record<string, string>, string][] = [
  [/wet amd|exudative/i, { OD: "H35.3211", OS: "H35.3221", OU: "H35.3231" }, "Exudative AMD with active choroidal neovascularization"],
  [/cataract/i, { OD: "H25.11", OS: "H25.12", OU: "H25.13" }, "Age-related nuclear cataract"],
  [/diabet/i, { NA: "E11.9", OD: "E11.9", OS: "E11.9", OU: "E11.9" }, "Type 2 diabetes without complications"],
];
const FEES: Record<string, number> = { "92012": 110, "92014": 165, "67028": 110, "92134": 45, "92133": 42, "92250": 60 };
const NCCI: [string[], string][] = [
  [["92134", "92250"], "92134 (OCT retina) + 92250 (fundus photo) same day: NCCI pair, usually only one is paid"],
  [["92133", "92134"], "92133 (OCT nerve) + 92134 (OCT retina) same day: mutually exclusive"],
];
const eyeOf = (s: string) => s.match(/\b(OD|OS|OU)\b/i)?.[1].toUpperCase() ?? null;

function scribe(text: string) {
  const exam: Record<string, string> = {}, procs: any[] = [], diags: any[] = [], dx: any[] = [];
  for (const sent of text.split(/(?<=[.;])\s+|\n/)) {
    const s = sent.trim().replace(/[.;]+$/, ""), low = s.toLowerCase(), side = eyeOf(s);
    if (/^(assessment|impression)/.test(low)) { exam.assessment_text = s.split(":").slice(1).join(":").trim() || s; continue; }
    if (low.startsWith("plan")) { exam.plan_text = s.split(":").slice(1).join(":").trim() || s; continue; }
    if (/inject|avastin|eylea|lucentis|vabysmo/.test(low) && side) {
      procs.push({ code: "67028", description: "Intravitreal injection", modifiers: [{ OD: "RT", OS: "LT", OU: "50" }[side]] }); continue;
    }
    if (/\boct\b/.test(low)) {
      const nerve = /nerve|rnfl|glaucoma/.test(low);
      diags.push({ code: nerve ? "92133" : "92134", description: nerve ? "OCT optic nerve" : "OCT retina", modifiers: [] }); continue;
    }
    if (/fundus photo/.test(low)) { diags.push({ code: "92250", description: "Fundus photography", modifiers: [] }); continue; }
    for (const [k, pat] of Object.entries(SYN)) {
      if (side && new RegExp(`\\b(?:${pat})`).test(low)) {
        const f = s.replace(/\b(?:OD|OS|OU)\b/gi, "").replace(new RegExp(`^\\s*(?:${pat})\\b`, "i"), "")
          .replace(/\s+/g, " ").replace(/^[\s,:-]+|[\s,:-]+$/g, "") || "mentioned";
        for (const e of side === "OU" ? ["od", "os"] : [side.toLowerCase()]) exam[`${k}_${e}`] = f;
        break;
      }
    }
  }
  for (const clause of text.split(/[.,;]\s*/)) {
    const side = eyeOf(clause);
    for (const [re, codes, desc] of DX) {
      if (re.test(clause) && (side || codes.NA)) {
        const code = codes[side ?? "NA"];
        if (!dx.some((d) => d.code === code)) dx.push({ code, description: desc, eye: side ?? "NA" });
      }
    }
  }
  const n = Object.keys(exam).filter((k) => EXAM.includes(k.slice(0, -3))).length;
  const findings: Record<string, string | null> = {};
  for (const k of EXAM) for (const e of ["od", "os"]) findings[`${k}_${e}`] = exam[`${k}_${e}`] ?? null;
  findings.assessment_text = exam.assessment_text ?? null;
  findings.plan_text = exam.plan_text ?? null;
  const visit = n >= 6 ? "92014" : "92012";
  return { findings, billing: { visit_code: { code: visit, description: "Eye exam, established patient", modifiers: [] },
    procedures: procs, diagnostics: diags, icd10_codes: dx, ncci_flags: [] as string[] } };
}
function check(b: any) {
  const problems: string[] = [];
  if (!b.icd10_codes.length) problems.push("at least one ICD-10 diagnosis is needed to bill (dictate an assessment)");
  for (const p of b.procedures)
    if (p.code === "67028" && p.modifiers.filter((m: string) => ["RT", "LT", "50"].includes(m)).length !== 1)
      problems.push(`procedure ${p.code} needs exactly one of -RT / -LT / -50`);
  const codes = new Set([...b.procedures, ...b.diagnostics].map((c: any) => c.code));
  for (const [pair, msg] of NCCI) if (pair.every((c) => codes.has(c)) && !b.ncci_flags.includes(msg)) b.ncci_flags.push(msg);
  return problems;
}
const total = (b: any) => [b.visit_code, ...b.procedures, ...b.diagnostics].reduce((s, c) => s + (FEES[c.code] ?? 0), 0);

// ---- the endpoints ----
export async function demoApi(path: string, method: string, body: any, auth: string | null): Promise<any> {
  await new Promise((r) => setTimeout(r, 150)); // feel like a network call
  const db = load(), url = new URL(path, "http://x"), p = url.pathname.split("/").filter(Boolean);
  if (path === "/auth/login") {
    const u = USERS.find((x) => x.email === String(body.email).trim().toLowerCase());
    if (!u || !body.password) fail("wrong email or password");
    return { pending_token: tokenFor(u!), mfa_enrolled: false };
  }
  if (path === "/auth/mfa/enroll") return { secret: "DEMO-ANY-6-DIGITS", otpauth_uri: "#" };
  if (path === "/auth/mfa/verify") { if (!/^\d{6}$/.test(body.code)) fail("enter any 6 digits"); return { access_token: auth }; }
  const me = who(auth);
  if (!me) fail("not signed in");
  const enc = (id: string) => {
    const e = db.encounters.find((x) => x.encounter_id === id) ?? fail("encounter not found");
    const pt = db.patients.find((x) => x.patient_id === e.patient_id);
    return { ...e, first_name: pt.first_name, last_name: pt.last_name, dob: pt.dob };
  };
  const open = (id: string) => {
    const e = enc(id);
    if (me.role !== "provider") fail("only the encounter's provider can process or sign it");
    if (!["queued", "in-progress"].includes(e.status)) fail("encounter already signed");
    return e;
  };
  if (path === "/providers") return USERS.filter((u) => u.role === "provider");
  if (p[0] === "patients") {
    const q = (url.searchParams.get("q") ?? "").toLowerCase();
    return db.patients.filter((x) => x.last_name.toLowerCase().startsWith(q));
  }
  if (path === "/encounters" && method === "POST") {
    const e = { encounter_id: uid(), patient_id: body.patient_id, provider_id: body.provider_id ?? me.sub,
      date_of_service: today(), status: "queued", chief_complaint: null };
    db.encounters.push(e); save(db); return e;
  }
  if (p[0] === "encounters" && p.length === 1) return db.encounters.filter((e) => e.date_of_service === today()).map((e) => enc(e.encounter_id));
  if (p[0] === "encounters" && p.length === 2) return { ...enc(p[1]), findings: db.findings[p[1]] ?? null };
  if (p[2] === "findings") {
    const e = db.encounters.find((x) => x.encounter_id === p[1]);
    if (!e || !["queued", "in-progress"].includes(e.status)) fail("encounter not found or already signed");
    e.status = "in-progress";
    db.findings[p[1]] = { ...db.findings[p[1]], ...body }; save(db); return db.findings[p[1]];
  }
  if (p[2] === "process") {
    const e = open(p[1]), sent = mask(body.transcript, e), r = scribe(sent);
    return { sent_to_llm: sent, baseline: {}, ...r, problems: check(r.billing), total_charges: total(r.billing) };
  }
  if (p[2] === "sign") {
    open(p[1]);
    const problems = check(body.billing);
    if (problems.length) fail(problems.join("; "));
    db.findings[p[1]] = { ...db.findings[p[1]], ...body.findings };
    const b = body.billing, claim = { claim_id: uid(), encounter_id: p[1], total_charges: total(b).toFixed(2),
      cpt_codes: [b.visit_code, ...b.procedures, ...b.diagnostics], clearinghouse_status: "queued",
      clearinghouse_ref: null, status_detail: null, created: Date.now() };
    db.claims.unshift(claim);
    db.encounters.find((x) => x.encounter_id === p[1]).status = "signed";
    save(db);
    return { status: "signed", claim, ncci_flags: b.ncci_flags };
  }
  if (path === "/claims") {
    // The "billing worker": a claim is accepted by the pretend clearinghouse a few seconds after signing.
    for (const c of db.claims) if (c.clearinghouse_status === "queued" && Date.now() - c.created > 4000) {
      Object.assign(c, { clearinghouse_status: "accepted", clearinghouse_ref: "DEMO-" + c.claim_id.slice(0, 8),
        status_detail: "demo clearinghouse: nothing was sent" });
      const e = db.encounters.find((x) => x.encounter_id === c.encounter_id);
      if (e) e.status = "billed";
    }
    save(db);
    return db.claims.map((c) => { const e = enc(c.encounter_id); return { ...c, first_name: e.first_name, last_name: e.last_name, date_of_service: e.date_of_service }; });
  }
  fail("not in the demo");
}
