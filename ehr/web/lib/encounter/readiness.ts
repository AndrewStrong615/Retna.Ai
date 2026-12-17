// Signing readiness: ONE answer to "can this note be signed, and if not, what is left?", shared by the review panel, the
// action bar and the Review & sign button, so they can never disagree (the bug this replaces: "Nothing flagged" + "Ready to
// sign" + "Fix before signing: at least one ICD-10 diagnosis is needed" on screen at once, with the button enabled).
//
// The server stays the final authority: it re-checks everything at Sign and its refusal is always shown. This file only
// gathers what is already KNOWN to block signing, from three places:
//   1. the review: the server's open items (or the draft's, on a server without working drafts) and "assessment missing";
//   2. billing requirements: a small mirror of the format rules in the backend's scribe.check() that need no coding
//      table (ICD-10 present, code formats, modifier counts, at most 12 diagnoses), re-evaluated on every edit;
//   3. problems the server itself reported (the draft's `problems` from /process, or a refused signature), each bound to
//      the content it was reported about: while that content is unchanged it blocks; once the physician changes it, it is
//      shown as "re-checked when you sign" and no longer blocks, so a corrected draft is never held back by a stale message.
// Pure functions, no React, no imports at run time (tested with plain node: e2e/readiness_unit.mjs).
import type { Note } from "./model";

export type Group = "review" | "clinical" | "billing" | "server" | "state";
export type Fix = "review_item" | "assessment" | "add_diagnosis" | "restore_diagnoses" | "codes" | "modifier" | "recheck" | "none";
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

export function serverProblemReqs(n: Note | null, problems: ServerProblem[], fulfilled: string[] = []): { blockers: Req[]; recheck: Req[] } {
  const blockers: Req[] = [], recheck: Req[] = [];
  if (!n) return { blockers, recheck };
  const seen = new Set<string>();
  for (const p of problems) {
    const text = p.text.trim();
    if (!text || seen.has(text) || COVERED.some((r) => r.test(text))) continue;
    seen.add(text);
    const side = SIDE.exec(text);
    const group: Group = p.from === "draft" || side ? "billing" : "server";
    if (side) {   // laterality modifier: re-checkable here (the procedure is gone, or has exactly one side modifier now)
      const proc = n.billing.procedures.find((x) => x.code === side[1]);
      if (!proc || proc.modifiers.filter((m) => m === "RT" || m === "LT" || m === "50").length === 1) continue;
      blockers.push({ id: `billing:side:${side[1]}`, group, fix: "modifier", code: side[1], message: `Procedure ${side[1]} needs exactly one of -RT, -LT or -50.` });
      continue;
    }
    const req: Req = { id: `server:${text}`, group, fix: "codes", message: text };
    if (snapshotOf(n, p.scope, fulfilled) === p.snapshot) blockers.push(req);
    else recheck.push({ ...req, fix: "recheck", message: text });
  }
  return { blockers, recheck };
}

export type ReadinessInput = {
  note: Note | null; provider: boolean; open: boolean;
  generating: boolean; checking: boolean; conflict: boolean; stale: boolean; submitting: boolean;
  saveBlocked: string | null;                               // e.g. "Saving your latest edit…" (server-draft mode only)
  openReview: { id: string; message: string; field: string | null; kind: string }[];   // review items still open
  assessmentMissing: boolean;
  serverProblems: ServerProblem[]; fulfilled: string[];
};

export function readinessOf(i: ReadinessInput): Readiness {
  const counts: Record<Group, number> = { review: 0, clinical: 0, billing: 0, server: 0, state: 0 };
  const blockers: Req[] = [];
  const add = (r: Req) => { blockers.push(r); counts[r.group]++; };
  const state = (message: string) => add({ id: "state:" + message, group: "state", fix: "none", message });
  if (!i.open) return { ready: false, blockers: [], recheck: [], headline: "Signed. This record is read-only.", counts };
  if (!i.provider) state("Only the provider can sign.");
  else if (!i.note) state("Dictate and press Finish to make a draft to review.");
  else if (i.generating) state("A draft is being made.");
  else if (i.stale) state("A newer draft exists. Load it first.");
  else if (i.conflict) state("A newer saved version exists. Choose which to keep.");
  else if (i.checking) state("Checking your latest edit with the server…");
  else if (i.saveBlocked) state(i.saveBlocked);
  for (const r of i.openReview) add({ id: "review:" + r.id, group: "review", fix: "review_item", field: r.field, message: r.message });
  if (i.note && i.assessmentMissing && !i.openReview.some((r) => r.field === "assessment_text")) add({ id: "clinical:assessment", group: "clinical", fix: "assessment", field: "assessment_text", message: "Write an assessment. A note cannot be signed without one." });
  const sp = serverProblemReqs(i.note, i.serverProblems, i.fulfilled);
  for (const r of [...billingRequirements(i.note?.billing), ...sp.blockers]) add(r);
  const ready = blockers.length === 0 && !!i.note && !i.submitting;
  return { ready, blockers, recheck: sp.recheck, headline: headlineOf(blockers, counts, ready), counts };
}

const plural = (n: number, one: string, many = one + "s") => `${n} ${n === 1 ? one : many}`;
function headlineOf(b: Req[], c: Record<Group, number>, ready: boolean): string {
  if (ready) return "Ready to sign.";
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
