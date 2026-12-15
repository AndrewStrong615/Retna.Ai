// The local adapter: stands in for the real encounter API. It is deliberately dumb. It only knows the pre-authored
// scripts in fixtures.ts and refuses everything else, so the preview can never pretend to understand dictation.
// A future integration replaces this one file with calls to the real backend (see INTEGRATION.md).
import { getPatient } from "./fixtures";
import type { DraftSpec, PatientKey, Scenarios } from "./types";

export type GenResult =
  | { ok: true; draft: DraftSpec; revision: number }
  | { ok: false; kind: "failed" | "unsupported"; message: string };
export type SaveResult = { ok: true; at: string } | { ok: false; error: string };
export type SignResult = { ok: true } | { ok: false; kind: "rejected" | "stale"; message: string };

export interface EncounterAdapter {
  generateDraft(req: { patient: PatientKey; transcript: string; scenarios: Scenarios }): Promise<GenResult>;
  save(req: { patient: PatientKey; scenarios: Scenarios }): Promise<SaveResult>;
  sign(req: { patient: PatientKey; revision: number; serverRevision: number; scenarios: Scenarios }): Promise<SignResult>;
}

const wait = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

export const scriptText = (key: PatientKey): string => getPatient(key).script.map((s) => s.text).join(" ");

export function createMockAdapter(delayMs = 450): EncounterAdapter {
  return {
    async generateDraft({ patient, transcript, scenarios }) {
      await wait(delayMs);
      if (scenarios.genFailure) return { ok: false, kind: "failed", message: "The draft service did not answer. Your dictation is kept." };
      // Only the exact, complete demo script is supported. Anything else is refused, never improvised.
      if (transcript.trim() !== scriptText(patient)) {
        return { ok: false, kind: "unsupported", message: "This preview can only turn its own complete demo script into a draft. Resume dictation to finish the script, or restore the original transcript." };
      }
      return { ok: true, draft: getPatient(patient).draft, revision: 1 };
    },
    async save({ scenarios }) {
      await wait(delayMs / 2);
      if (scenarios.saveFailure) return { ok: false, error: "Could not reach the save service. Nothing was lost; your edits are still on this screen." };
      return { ok: true, at: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) };
    },
    async sign({ revision, serverRevision, scenarios }) {
      await wait(delayMs);
      if (serverRevision !== revision) return { ok: false, kind: "stale", message: `The chart has revision ${serverRevision} but this draft is revision ${revision}. Refresh to continue; your edits are kept.` };
      if (scenarios.signRejection) return { ok: false, kind: "rejected", message: "The server rejected the signature (simulated). The draft and your edits are unchanged. Retry when ready." };
      return { ok: true };
    },
  };
}
