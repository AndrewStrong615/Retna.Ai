// The workspace's only door to the server. Existing endpoints only, through the existing api client (which keeps the
// session, refresh and 401 handling). Nothing here is cached outside React state: no localStorage, no sessionStorage
// (apart from the access token the api client already keeps), no logging of clinical content.
import { api } from "@/lib/api";
import { diffContent, type Content } from "./drafts";
import type { Note } from "./model";

export const getEncounter = (id: string) => api(`/encounters/${id}`);
export const getImaging = (patientId: string) => api(`/patients/${patientId}/imaging`);
export const structure = (id: string, transcript: string) => api<Note>(`/encounters/${id}/process`, { body: { transcript } });
export const checkMeds = (id: string, medications: Note["medications"]) => api<any[]>(`/encounters/${id}/check-meds`, { body: { medications } });
export const sign = (id: string, body: unknown) => api(`/encounters/${id}/sign`, { body });
// A signature whose answer never arrived (no connection, or a gateway or server error) may still have been stored. Ask, giving a slow server a
// moment: "signed", "cancelled", "open" (nothing signed) or "unknown" (the server does not answer). A visit can only be signed once, so signing again is safe.
export const lostAnswer = (x: any) => !x?.status || x.status >= 500;
export async function afterLostAnswer(id: string, tries = 3): Promise<"signed" | "cancelled" | "open" | "unknown"> {
  let seen: "open" | "unknown" = "unknown";
  for (let k = 0; k < tries; k++) {
    if (k) await new Promise((r) => setTimeout(r, 1500));
    try { const { status } = await getEncounter(id); if (["signed", "billed"].includes(status)) return "signed"; if (status === "cancelled") return "cancelled"; seen = "open"; } catch { seen = "unknown"; }
  }
  return seen;
}
export const LOST = {
  signed: "The connection dropped before the answer arrived, but the server has the signed note: it is shown on this page.",
  cancelled: "This visit was cancelled meanwhile, so it cannot be signed. Your note is still on this screen.",
  open: "No signature on the server so far: the visit is still open there. Your note is still on this screen. Sign again: a visit can only be signed once.",
  unknown: "The connection was lost while signing, so it is not known yet whether this visit was signed. Your note is still on this screen. Signing again is safe: a visit can only be signed once." };
// The signed note holds what was sent. Whatever was changed on the screen after that is named, never dropped silently.
export const signedText = (sent: Content | null, now: Content | null) => {
  const later = sent && now ? diffContent(now, sent) : [];
  return LOST.signed + (later.length ? ` It does NOT hold what you changed afterwards: ${later.map((d) => `${d.field} (“${d.mine || "removed"}”)`).join("; ")}. Add it as an amendment.` : "");
};
export const amend = (id: string, text: string) => api(`/encounters/${id}/amend`, { body: { text } });
export const nextReady = (not: string) => api<any[]>("/encounters").then((rs) => rs.find((e) => e.encounter_id !== not && !e.left_unseen && e.intake_done_at && !["signed", "billed"].includes(e.status)) ?? null);

// Saving the physician's edits on the server (physician-draft routes) lives in ./drafts.ts; it is detected at run time, not assumed.
