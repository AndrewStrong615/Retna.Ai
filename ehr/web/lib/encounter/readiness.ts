// Signing readiness: ONE answer to "can this note be signed, and if not, what is left?", shared by the review panel, the
// action bar and the Review & sign button, so they can never disagree (the bug this replaces: "Nothing flagged" + "Ready to
// sign" + "Fix before signing: at least one ICD-10 diagnosis is needed" on screen at once, with the button enabled).
//
// The server stays the final authority: it re-checks everything at Sign and its refusal is always shown. This file only
// gathers what is already KNOWN to block signing, from three places:
//   1. the review: the server's open items (or the draft's, on a server without working drafts) and "assessment missing";
//   2. billing requirements: a small mirror of the format rules in the backend's scribe.check() that need no coding
//      table (ICD-10 present, code formats, modifier counts, at most 12 diagnoses), re-evaluated on every edit;
//   3. problems the server itself reported (the draft's `problems` from /process, or a refused signature). The side-modifier
//      rule is re-checked live on every procedure line; any other message blocks until the physician deliberately marks it
//      "check again when I sign" (one click, never automatic) or the server answers again, so a known blocker never vanishes
//      because an unrelated field was edited, and a corrected draft is never held back for good.
// Pure functions, no React, no imports at run time (tested with plain node: e2e/readiness_unit.mjs).
import type { Note } from "./model";

export type Group = "review" | "clinical" | "billing" | "server" | "state";
export type Fix = "review_item" | "assessment" | "add_diagnosis" | "restore_diagnoses" | "codes" | "modifier" | "recheck" | "none" | "identity" | "conversation" | "dictation";
export type Req = { id: string; group: Group; message: string; fix: Fix; field?: string | null; code?: string };
export type ServerProblem = { text: string; scope: "billing" | "content"; snapshot: string; from: "draft" | "sign" };
export type Readiness = {
  ready: boolean;          // true only when nothing known blocks signing (the server still re-checks)
  blockers: Req[];         // known blockers, in the order a physician should work through them
  recheck: Req[];          // server messages about an EARLIER version of the content: shown, not blocking
  headline: string;        // one sentence for the action bar
  counts: Record<Group, number>;
};

const ICD = /^[A-Z][0-9][0-9A-Z](\.[0-9A-Z]{1,4})?$/, CPT = /^([0-9]{4}[0-9A-Z]|[A-Z][0-9]{4})$/, MOD = /^[0-9A-Z]{2}$/;
export const icdFormatOk = (c: string) => ICD.test(c);

// Billing rules that can be checked in the browser without the coding table (mirror of scribe.check; the server re-checks).
export function billingRequirements(b: Note["billing"] | null | undefined): Req[] {
  if (!b) return [];
  const out: Req[] = [];
  const lines = [b.visit_code, ...b.procedures, ...b.diagnostics].filter(Boolean);
  if (!b.icd10_codes.length) out.push({ id: "billing:no_icd10", group: "billing", fix: "add_diagnosis", message: "Add at least one ICD-10 diagnosis. A claim cannot be billed without one." });
  for (const d of b.icd10_codes) if (!ICD.test(d.code)) out.push({ id: `billing:icd_format:${d.code}`, group: "billing", fix: "codes", code: d.code, message: `“${d.code}” is not an ICD-10-CM code. Correct or remove it.` });
  for (const c of lines) if (!CPT.test(c.code)) out.push({ id: `billing:cpt_format:${c.code}`, group: "billing", fix: "codes", code: c.code, message: `“${c.code}” is not a CPT/HCPCS code (5 characters).` });
  for (const c of lines) for (const m of c.modifiers) if (!MOD.test(m)) out.push({ id: `billing:mod_format:${c.code}:${m}`, group: "billing", fix: "modifier", code: c.code, message: `${c.code}: modifier “${m}” is not a 2-character modifier.` });
  for (const c of lines) if (c.modifiers.length > 4) out.push({ id: `billing:mod_count:${c.code}`, group: "billing", fix: "modifier", code: c.code, message: `${c.code}: at most 4 modifiers fit on a claim line.` });
  if (b.icd10_codes.length > 12) out.push({ id: "billing:icd_count", group: "billing", fix: "codes", message: `${b.icd10_codes.length} diagnoses: a claim holds at most 12. Remove the extra ones.` });
  return out;
}

// Server messages the browser re-derives itself (above) are not shown twice. Matching on the text of scribe.check's own
// messages is deliberate and only ever DROPS a duplicate that a live rule already covers; an unknown text is never dropped.
const COVERED = [/^at least one ICD-10 diagnosis is needed/i, /is not an ICD-10-CM code$/i, /is not a CPT\/HCPCS code/i, /is not a 2-character modifier$/i,
  /at most 4 modifiers fit on a claim line$/i, /diagnoses: a claim holds at most 12$/i];
const SIDE = /^procedure (\S+) needs exactly one of -RT \/ -LT \/ -50$/i;

// Canonical JSON (keys sorted), so the same content always gives the same snapshot whatever order the server sent its keys in.
export const canon = (v: unknown): string => v === undefined ? "null" : v === null || typeof v !== "object" ? JSON.stringify(v)
  : Array.isArray(v) ? `[${v.map(canon).join(",")}]` : `{${Object.keys(v as object).sort().map((k) => JSON.stringify(k) + ":" + canon((v as any)[k])).join(",")}}`;
export const snapshotOf = (n: Note, scope: "billing" | "content", fulfilled: string[] = []) =>
  scope === "billing" ? canon(n.billing) : canon([n.findings, n.billing, n.orders, n.medications, n.follow_up ?? null, [...fulfilled].sort()]);

// The side rule ("procedure X needs exactly one of -RT / -LT / -50") is about EVERY line with that code, never about "the"
// line: a note can bill the same procedure twice (both eyes, or a duplicate). The server message names only the code, and
// it tells us that code is a lateral procedure in the coding set in force; from then on each occurrence is checked on its
// own, live, exactly as scribe.check does ({RT, LT, 50} ∩ modifiers must have one element). A valid line never hides an
// invalid one with the same code, reordering changes nothing, and a removed line that comes back is checked again.
export const sideOk = (mods: string[]) => new Set(mods.filter((m) => m === "RT" || m === "LT" || m === "50")).size === 1;
// The procedures that need a side in the coding set (backend/app/coding_data/demo-2026.json lateral_procedures; e2e/readiness_unit.mjs compares them), so a missing
// side is asked for while the note is written and not only after the server refused the signature.
export const LATERAL = ["67028", "67210", "67228", "66821", "65855", "68200", "67515", "67500", "67027", "66761", "66984"];
// The review asks for the same side ("67028 (an intravitreal injection) has no side; dictated for OS"): one card, not two.
export const askedSide = (message: string) => /^(\w{5}) \(.*\) has no side\b/.exec(message)?.[1] ?? null;
export const lateralCodes = (problems: ServerProblem[]) => new Set(problems.map((p) => SIDE.exec(p.text.trim())?.[1]).filter((c): c is string => !!c));
export function sideReqs(n: Note, lateral: Set<string>): Req[] {
  const out: Req[] = [];
  const procs = n.billing.procedures;
  for (const code of lateral) {
    const lines = procs.map((p, i) => ({ p, i })).filter((x) => x.p.code === code);
    lines.forEach(({ p, i }, k) => {
      if (sideOk(p.modifiers)) return;
      const which = lines.length > 1 ? ` (line ${k + 1} of ${lines.length} with this code)` : "";
      const now = p.modifiers.length ? `has ${p.modifiers.map((m) => "-" + m).join(" ")}` : "has no side";
      out.push({ id: `billing:side:${code}:${k + 1}`, group: "billing", fix: "modifier", code, field: `procedure:${i}`,
        message: `Procedure ${code}${which} ${now}. It needs exactly one of -RT, -LT or -50.` });
    });
  }
  return out;
}

// Other server messages cannot be re-derived here, so they keep blocking until the physician deliberately says they have
// dealt with them ("check again when I sign", which marks them RECHECK) or the server sends a fresh answer (a new draft or
// a new refusal replaces them). Editing an unrelated field never makes one disappear. The snapshot only tells the screen
// whether the note changed since the message was reported, so it can say so.
export const RECHECK = "(re-check at sign)";
export function serverProblemReqs(n: Note | null, problems: ServerProblem[], fulfilled: string[] = []): { blockers: Req[]; recheck: Req[] } {
  const blockers: Req[] = [], recheck: Req[] = [];
  if (!n) return { blockers, recheck };
  blockers.push(...sideReqs(n, new Set([...LATERAL, ...lateralCodes(problems)])));
  const seen = new Set<string>();
  for (const p of problems) {
    const text = p.text.trim();
    if (!text || seen.has(text) || COVERED.some((r) => r.test(text)) || SIDE.test(text)) continue;
    seen.add(text);
    const group: Group = p.from === "draft" ? "billing" : "server";
    if (p.snapshot === RECHECK) { recheck.push({ id: `server:${text}`, group, fix: "recheck", message: text }); continue; }
    const changed = snapshotOf(n, p.scope, fulfilled) !== p.snapshot;
    blockers.push({ id: `server:${text}`, group, fix: "recheck", message: text + (changed ? " (You have edited the note since. If that fixed it, choose “check again when I sign”.)" : "") });
  }
  return { blockers, recheck };
}

// What the hook feeds readinessOf for review items and the assessment, as ONE pure function (so it is tested directly, with realistic server
// reviews). Nothing is dropped: a server "required" item for the assessment stays an open review item, the browser's own look at the text always
// counts (blank / whitespace-only = missing), and `extra` is 1 only when the gap has no review item of its own (so the count is exact).
export type ReviewRow = { id: string; kind: string; field: string | null; message: string; state: string };
export type ServerReviewLite = { open_items: { kind: string; field: string | null; message: string }[]; assessment_missing: boolean };
export function reviewInputs(note: Note | null, inSync: boolean, review: ServerReviewLite | null | undefined, rows: ReviewRow[]) {
  const noAssessment = !!note && !String(note.findings.assessment_text ?? "").trim();
  const useServer = inSync && !!review;
  const assessmentMissing = !!note && (noAssessment || (useServer && review!.assessment_missing));
  const openReview = useServer ? review!.open_items.map((i) => ({ id: `${i.kind}:${i.field ?? "-"}`, kind: i.kind, field: i.field, message: i.message }))
    : rows.filter((r) => r.state !== "confirmed").map((r) => ({ id: r.id, kind: r.kind, field: r.field, message: r.message }));
  const covered = openReview.some((r) => r.field === "assessment_text");
  return { noAssessment, assessmentMissing, openReview, openCount: openReview.length + (assessmentMissing && !covered ? 1 : 0) };
}

export type ReadinessInput = {
  note: Note | null; provider: boolean; open: boolean;
  generating: boolean; adding?: boolean; checking: boolean; conflict: boolean; stale: boolean; submitting: boolean;
  saveBlocked: string | null;                               // e.g. "Saving your latest edit…" (server-draft mode only)
  openReview: { id: string; message: string; field: string | null; kind: string }[];   // review items still open
  assessmentMissing: boolean;
  serverProblems: ServerProblem[]; fulfilled: string[];
  // Blockers from the ambient conversation (lib/ambient/useAmbient.ts: open identity hold, recording still live, a draft made before
  // the latest speech or identity decision). Listed FIRST; an identity hold also becomes the headline. The server enforces the same at /sign.
  external?: Req[];
};

export function readinessOf(i: ReadinessInput): Readiness {
  const counts: Record<Group, number> = { review: 0, clinical: 0, billing: 0, server: 0, state: 0 };
  const blockers: Req[] = [];
  const add = (r: Req) => { blockers.push(r); counts[r.group]++; };
  const state = (message: string) => add({ id: "state:" + message, group: "state", fix: "none", message });
  if (!i.open) return { ready: false, blockers: [], recheck: [], headline: "Signed. This record is read-only.", counts };
  for (const r of i.external ?? []) add(r);
  if (!i.provider) state("Only the provider can sign.");
  else if (!i.note) state("Dictate, then press “Make the note”.");
  else if (i.generating) state(i.adding ? "Your words are being added to the note." : "A draft is being made.");
  else if (i.stale) state("A newer draft exists. Load it first.");
  else if (i.conflict) state("A newer saved version exists. Choose which to keep.");
  else if (i.checking) state("Checking your latest edit with the server…");
  else if (i.saveBlocked) state(i.saveBlocked);
  for (const r of i.openReview) add({ id: "review:" + r.id, group: "review", fix: "review_item", field: r.field, message: r.message });
  if (i.note && i.assessmentMissing && !i.openReview.some((r) => r.field === "assessment_text")) add({ id: "clinical:assessment", group: "clinical", fix: "assessment", field: "assessment_text", message: "Write an assessment. A note cannot be signed without one." });
  const sp = serverProblemReqs(i.note, i.serverProblems, i.fulfilled);
  const asked = new Set(i.openReview.map((r) => askedSide(r.message)).filter(Boolean));
  for (const r of [...billingRequirements(i.note?.billing), ...sp.blockers]) if (!(r.id.startsWith("billing:side:") && asked.has(r.code!))) add(r);
  const ready = blockers.length === 0 && !!i.note && !i.submitting;
  return { ready, blockers, recheck: sp.recheck, headline: headlineOf(blockers, counts, ready), counts };
}

const plural = (n: number, one: string, many = one + "s") => `${n} ${n === 1 ? one : many}`;
function headlineOf(b: Req[], c: Record<Group, number>, ready: boolean): string {
  if (ready) return "Ready to sign.";
  const id = b.find((x) => x.fix === "identity");
  if (id) return id.message;
  const st = b.find((x) => x.group === "state");
  if (st) return st.message;
  const parts: string[] = [];
  if (c.review) parts.push(plural(c.review, "review item"));
  if (c.clinical) parts.push(plural(c.clinical, "clinical requirement"));
  if (c.billing) parts.push(plural(c.billing, "billing requirement"));
  if (c.server) parts.push(plural(c.server, "server problem"));
  // keeps the existing wording "N items to resolve before signing" (regression tests read it), then the breakdown
  return `${plural(b.length, "item")} to resolve before signing${parts.length > 1 || !c.review ? ": " + parts.join(", ") : ""}.`;
}
