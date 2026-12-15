import { getPatient } from "./fixtures";
import type { Draft, ReviewItem, State } from "./types";

export const patientOf = (s: State) => getPatient(s.patient, s.scenarios.longText);

/** Transcript as the physician sees it: final text, or the provisional text still being corrected. */
export function transcriptParts(s: State) {
  const script = patientOf(s).script;
  return s.segs.map((g) => ({ id: g.id, final: g.state === "final", text: g.state === "final" ? script[g.id].text : script[g.id].provisional }));
}
export const finalText = (s: State) =>
  s.editedTranscript ?? transcriptParts(s).filter((p) => p.final).map((p) => p.text).join(" ");
export const pendingSegments = (s: State) => s.segs.filter((g) => g.state === "provisional").length;
export const scriptComplete = (s: State) => s.segs.length === patientOf(s).script.length;

export const reviewOpen = (d: Draft | null): ReviewItem[] => (d ? d.review.filter((r) => !r.resolution || d.fields[r.field]?.value !== r.resolution.value) : []);
export const draftUsable = (d: Draft | null) => !!d && (d.valid || d.reconciled);
export const manualMeasuresDone = (s: State) => !s.scenarios.missingIntake || s.manual.notObtained || (s.manual.iopOd.trim() !== "" && s.manual.iopOs.trim() !== "");

export interface Blocker { id: string; text: string; focus?: string }

/** Everything that currently stops a simulated signature, in the order a physician would clear it. */
export function blockers(s: State): Blocker[] {
  const b: Blocker[] = [];
  if (s.phase === "dictating") b.push({ id: "dictating", text: "Dictation is running. Pause or finish it first.", focus: "dictation" });
  else if (s.phase === "paused") b.push({ id: "paused", text: "Dictation is paused. Finish it to create the draft.", focus: "dictation" });
  else if (s.phase === "finalizing") b.push({ id: "pending", text: "Waiting for the last dictated words to be finalized.", focus: "dictation" });
  else if (s.phase === "start" || !s.draft) b.push({ id: "nodraft", text: "No draft yet. Dictate and finish to create one.", focus: "dictation" });
  if (s.gen.status === "failed") b.push({ id: "genfail", text: "Draft creation failed. Retry it.", focus: "gen-retry" });
  if (s.draft && !draftUsable(s.draft)) b.push({ id: "stale-transcript", text: "The transcript changed after the draft was made. Regenerate, restore or reconcile.", focus: "transcript-banner" });
  if (s.draft && s.serverRevision !== s.draft.revision) b.push({ id: "stale-rev", text: `Draft is revision ${s.draft.revision}; the chart is at ${s.serverRevision}. Refresh to continue.`, focus: "refresh-revision" });
  if (s.draft && !s.draft.fields.assessment?.value?.trim()) b.push({ id: "assessment", text: "An assessment is required. It cannot be skipped.", focus: "field-assessment" });
  for (const r of reviewOpen(s.draft)) b.push({ id: `review-${r.id}`, text: r.message, focus: `review-${r.id}` });
  if (!manualMeasuresDone(s)) b.push({ id: "intake", text: "Technician intake is missing. Enter IOP for both eyes or mark it not obtained.", focus: "measure-iop-od" });
  if (s.sync.conflict) b.unshift({ id: "conflict", text: s.sync.conflict === "signed" ? "This encounter was signed in another window. Load the signed record." : s.sync.conflict === "reset" ? "This encounter was reset in another window. Load the current one." : "This encounter was updated in another window. Review the latest version first.", focus: "conflict-load" });
  if (s.save.status === "failed" && !s.sync.conflict) b.push({ id: "savefail", text: "The last save failed. Retry saving.", focus: "save-retry" });
  if (s.save.status === "saving") b.push({ id: "saving", text: "Saving. Wait a moment." });
  if (s.sign.status === "submitting") b.push({ id: "submitting", text: "Signature in progress." });
  return b;
}
export const reviewCount = (s: State) => reviewOpen(s.draft).length + (s.draft && !s.draft.fields.assessment?.value?.trim() ? 1 : 0);
