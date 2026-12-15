// The workspace's only door to the server. Existing endpoints only, through the existing api client (which keeps the
// session, refresh and 401 handling). Nothing here is cached outside React state: no localStorage, no sessionStorage
// (apart from the access token the api client already keeps), no logging of clinical content.
import { api } from "@/lib/api";
import type { Note } from "./model";

export const getEncounter = (id: string) => api(`/encounters/${id}`);
export const getImaging = (patientId: string) => api(`/patients/${patientId}/imaging`);
export const structure = (id: string, transcript: string) => api<Note>(`/encounters/${id}/process`, { body: { transcript } });
export const checkMeds = (id: string, medications: Note["medications"]) => api<any[]>(`/encounters/${id}/check-meds`, { body: { medications } });
export const sign = (id: string, body: unknown) => api(`/encounters/${id}/sign`, { body });
export const amend = (id: string, text: string) => api(`/encounters/${id}/amend`, { body: { text } });
export const nextReady = (not: string) => api<any[]>("/encounters").then((rs) => rs.find((e) => e.encounter_id !== not && e.intake_done_at && !["signed", "billed"].includes(e.status)) ?? null);

// ---- Pending: saving the physician's edits on the server -------------------------------------------------------------
// Edits are NOT stored anywhere until /sign (the same as the classic screen). The server-side draft is planned as
//   GET/PUT /encounters/{encounter_id}/physician-draft            (owned by the persistence work; schema not final)
// and is deliberately NOT called: its availability is not established. When it ships, this is the one place to wire it in
// (and then "Save & exit" can be enabled); until then the workspace shows "Not saved on the server" and warns before leaving.
export const physicianDraftAvailable = false as const;
