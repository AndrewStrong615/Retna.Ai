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
export const nextReady = (not: string) => api<any[]>("/encounters").then((rs) => rs.find((e) => e.encounter_id !== not && !e.left_unseen && e.intake_done_at && !["signed", "billed"].includes(e.status)) ?? null);

// Saving the physician's edits on the server (physician-draft routes) lives in ./drafts.ts; it is detected at run time, not assumed.
