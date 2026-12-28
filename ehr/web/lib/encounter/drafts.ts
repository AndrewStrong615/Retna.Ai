// Adapter for the server's physician working drafts (PR 76: GET/PUT /encounters/{id}/physician-draft; contract in
// ehr/backend/docs/PHYSICIAN_DRAFT_API.md). The ONLY place that knows these routes. Capability is detected, not assumed:
// a server without the routes answers 404 with a plain "Not Found" (no `code`), and the workspace then runs without server
// persistence (honestly labelled) exactly as before. Nothing is stored in the browser.
import { api } from "@/lib/api";
import type { Findings, Item, Note } from "./model";
import { details, doneToday, type Detail } from "./treatments";

export type Content = { findings: Findings; billing: Note["billing"]; orders: Note["orders"]; medications: Note["medications"]; follow_up: string | null; fulfilled_recalls: string[]; treatments?: Detail[] | null; told?: string[] };
export type DecisionKind = "confirm" | "correct" | "remove";
export type SItem = Item & { item_id: string; fingerprint: string; blocking: boolean; actions: DecisionKind[]; category: string };
export type SDecision = { item_id: string; decision: DecisionKind; fingerprint: string; status?: "resolved" | "reopened" };
export type ServerReview = { items: SItem[]; decisions: SDecision[]; open_items: Item[]; assessment_missing: boolean; unchanged?: Record<string, string> };
export type Working = { revision: number; source_draft_version: number; content: Content; review_decisions: SDecision[]; updated_at: string; updated_by: string; request_id?: string };
export type DraftBody = { encounter_id: string; encounter_status: string; latest_source_draft_version: number | null; working: Working | null; stale_source: boolean; review: ServerReview | null; replayed?: boolean };
export type ConflictCode = "revision_conflict" | "source_draft_changed" | "already_signed" | "visit_cancelled" | "request_id_reused" | "invalid_review_decisions" | "working_revision_stale" | "review_required" | "forbidden" | "no_ai_draft" | "not_found";
export type DraftError = { code: ConflictCode | "network" | "server" | "unavailable"; message: string; retryable: boolean; current_revision?: number; working?: Working | null; latest_source_draft_version?: number; problems?: string[]; review?: { items: SItem[]; rejected_acknowledgements?: { item_id: string; reason: string }[] } };


export const uuid = () => {
  const b = crypto.getRandomValues(new Uint8Array(16)); b[6] = (b[6] & 15) | 64; b[8] = (b[8] & 63) | 128;
  const h = [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
};

// Turn whatever api() threw into the server's structured error. Only `detail.code` (a machine value) is read, never message text.
export function toError(x: any): DraftError {
  const d = x?.detail, status: number | undefined = x?.status;
  if (d && typeof d === "object" && typeof d.code === "string") {
    const map: Record<string, ConflictCode> = { revision_conflict: "revision_conflict", source_draft_changed: "source_draft_changed", already_signed: "already_signed", visit_cancelled: "visit_cancelled", request_id_reused: "request_id_reused",
      invalid_review_decisions: "invalid_review_decisions", review_required: "review_required", working_revision_stale: "working_revision_stale", not_encounter_provider: "forbidden", no_ai_draft: "no_ai_draft", encounter_not_found: "not_found" };
    return { code: map[d.code] ?? "server", message: d.message ?? "The server refused the request.", retryable: false, current_revision: d.current_revision, working: d.working, latest_source_draft_version: d.latest_source_draft_version, problems: d.problems, review: d.review };
  }
  if (status === 401 || status === 403) return { code: "forbidden", message: x?.message ?? "Not allowed.", retryable: false };
  if (status === 404 || status === 405) return { code: "unavailable", message: "The server has no physician-draft service.", retryable: false };
  if (status === 422) return { code: "server", message: "The server refused the content as invalid.", retryable: false, problems: Array.isArray(d) ? d.map((p: any) => p?.msg).filter(Boolean) : undefined };
  // no answer, a gateway error or a 5xx: the outcome is UNKNOWN (the save may or may not have been stored)
  return { code: status ? "server" : "network", message: x?.message ?? "The server could not be reached.", retryable: true };
}

export const getDraft = (id: string, background = false) => api<DraftBody>(`/encounters/${id}/physician-draft`, { background });
export const putDraft = (id: string, body: { source_draft_version: number; expected_revision: number; request_id: string; content: Content; review_decisions: { item_id: string; decision: DecisionKind; fingerprint: string }[] }, background = false) =>
  api<DraftBody>(`/encounters/${id}/physician-draft`, { method: "PUT", body, background, own: 15000 });

// Words said after the note was made ADD to it (backend/app/additions.py). An answer that got lost is asked for again: the server adds the same words once.
export const unknown = (x: any) => (!x?.status || x.status >= 500) && !x?.detail?.scribe_error;
export async function addWords(id: string, body: { transcript: string; draft_version: number; working_revision: number; chart_ok?: string[]; known?: number }): Promise<DraftBody & { draft: Note }> {
  for (let n = 0, lost = false; ; n++) {
    try { return await api(`/encounters/${id}/add-words`, { body, own: 60000 }); } catch (x: any) {
      lost ||= unknown(x);
      if (n >= 3 || !unknown(x) && !(lost && x?.detail?.code === "source_draft_changed")) throw x;   // "a newer draft exists" after a lost answer: that is the one with these words
      await new Promise((r) => setTimeout(r, 1000 * (n + 1)));
    }
  }
}

const sorted = (v: any): any => (Array.isArray(v) ? v.map(sorted) : v && typeof v === "object" ? Object.fromEntries(Object.keys(v).sort().map((k) => [k, sorted(v[k])])) : v);
export const sameJson = (a: unknown, b: unknown) => JSON.stringify(sorted(a)) === JSON.stringify(sorted(b));      // the database returns keys in its own order
// The part of a note a working draft keeps.
export const contentOf = (n: Note, fulfilled: string[]): Content => ({ findings: n.findings, billing: n.billing, orders: n.orders, medications: n.medications, follow_up: n.follow_up, fulfilled_recalls: fulfilled, treatments: details(doneToday(n)), ...(n.told?.length && { told: n.told }) });
/** The parts of a note contentOf reads, to put an earlier state back. */
export const noteOnly = (n: Note) => ({ findings: n.findings, billing: n.billing, orders: n.orders, medications: n.medications, follow_up: n.follow_up, treatments: n.treatments });
// Field-by-field difference between two contents, for showing a conflict without merging it.
export function diffContent(mine: Content, theirs: Content): { field: string; mine: string; theirs: string }[] {
  const out: { field: string; mine: string; theirs: string }[] = [];
  const s = (v: unknown) => (v == null || v === "" ? "" : typeof v === "string" ? v : JSON.stringify(v));
  for (const k of new Set([...Object.keys(mine.findings), ...Object.keys(theirs.findings)])) if (s(mine.findings[k]) !== s(theirs.findings[k])) out.push({ field: k.replace(/_/g, " "), mine: s(mine.findings[k]), theirs: s(theirs.findings[k]) });
  for (const k of ["follow_up", "medications", "orders", "billing"] as const) if (!sameJson(mine[k], theirs[k])) out.push({ field: k.replace(/_/g, " "), mine: s(mine[k]), theirs: s(theirs[k]) });
  if (!sameJson(mine.treatments ?? [], theirs.treatments ?? [])) out.push({ field: "done today", mine: s(mine.treatments), theirs: s(theirs.treatments) });
  // The follow-ups this visit completes are part of the working copy too: a difference there is a difference the physician must see.
  const fr = (c: Content) => [...(c.fulfilled_recalls ?? [])].sort();
  if (JSON.stringify(fr(mine)) !== JSON.stringify(fr(theirs))) out.push({ field: "follow-ups completed by this visit", mine: fr(mine).length ? fr(mine).length + " ticked" : "", theirs: fr(theirs).length ? fr(theirs).length + " ticked" : "" });
  return out;
}
