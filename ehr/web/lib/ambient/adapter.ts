// The ambient workspace's only door to the server. Two implementations of one typed interface:
//  - HttpAmbient: the backend's versioned EHR routes, contract ambient-ehr/1.0 (ehr/backend/docs/AMBIENT_EHR_API.md, PR 84;
//    routes under /ambient/v1). Capability is DETECTED: `GET /ambient/v1/capabilities` 404 = off, and the workspace keeps the
//    classic dictation flow exactly as before.
//  - the test mock (./mock.ts): only in a test build served from localhost (see `pick`); everything it returns is simulated.
// Requests carry the access token explicitly, so a 401 comes back HERE instead of navigating away mid-recording: the hook
// stops the microphone first and says what reached the server before the sign-in ended.
import { api, refreshSession, sessionEnded, token } from "@/lib/api";
import type { Note } from "@/lib/encounter/model";
import { AMBIENT_CONTRACT, AmbientError, INPUT_VERSION, type AmbientDraft, type Capabilities, type ConsentBy, type ConsentMethod, type FinalizeRequest, type IdentityResolutionRequest, type IdentityResolutionResult, type Segment, type Session } from "./contract";

export type Finalized = Note & { source?: "ambient"; replayed?: boolean; session?: Session; ambient?: { session_id: string; transcript_revision: number; transcript_digest: string; draft: AmbientDraft; review_items?: unknown[] } };
export type SessionAction = "pause" | "resume" | "stop" | "discard" | "withdraw-consent";

export interface AmbientAdapter {
  readonly kind: "http" | "test-mock";
  capabilities(): Promise<Capabilities | null>;   // null = the server has no ambient service (classic flow)
  start(encounterId: string, requestId: string, consent: { given_by: ConsentBy; method: ConsentMethod }): Promise<Session>;
  sessions(encounterId: string): Promise<Session[]>;
  send(sid: string, segments: Segment[]): Promise<Session>;
  act(sid: string, action: SessionAction): Promise<Session>;
  session(sid: string): Promise<Session>;
  draft(sid: string): Promise<AmbientDraft>;
  resolveIdentity(sid: string, body: IdentityResolutionRequest): Promise<IdentityResolutionResult>;
  // Store the session's draft as the encounter's next AI draft (same shape /process returns). `physicianText` is used only by the test mock.
  finalize(encounterId: string, sid: string, body: FinalizeRequest, physicianText: string): Promise<Finalized>;
}

// Map whatever api() threw to a typed error: the server's machine `detail.code`, else the HTTP status. Never message text.
export function toAmbientError(x: any): AmbientError {
  if (x instanceof AmbientError) return x;
  const st: number | undefined = x?.status, d = x?.detail;
  if (st === undefined) return new AmbientError("network", "The server could not be reached.", true);
  if (d && typeof d === "object" && typeof d.code === "string") { const { code, message, retryable, ...extra } = d; return new AmbientError(code, message ?? "The server refused the request.", !!retryable, st, extra); }
  if (st === 401) return new AmbientError("signed_out", "Your sign-in ended.", false, st);
  if (st === 404 || st === 405) return new AmbientError("unavailable", "Not available on this server.", false, st);
  if (st === 422) return new AmbientError("invalid", "The server refused the request as invalid.", false, st);
  return new AmbientError("server", "The ambient service failed.", st >= 500, st);
}

// One request with the explicit token; a 401 tries one refresh (shared with every other tab), then the session is over: the page leaves, as for every other request.
async function call<T>(path: string, opts: { method?: string; body?: unknown; background?: boolean } = {}): Promise<T> {
  for (let attempt = 0; attempt < 2; attempt++) {
    try { return await api<T>(path, { ...opts, auth: token() ?? "" }); }
    catch (x: any) {
      if (x?.status === 401 && attempt === 0) { const ok = await refreshSession(); if (ok) continue; if (ok === null) throw new AmbientError("network", "The server could not be reached.", true); return sessionEnded(); }
      throw toAmbientError(x);
    }
  }
  throw new AmbientError("signed_out", "Your sign-in ended.");
}

// A draft for another encounter, or of another engine contract major version, is refused rather than half-read.
export function checkDraft(d: AmbientDraft, encounterId: string): AmbientDraft {
  if (!d || d.encounter_id !== encounterId) throw new AmbientError("invalid", "The server answered for a different encounter. Nothing was shown.");
  if (String(d.schema_version).split(".")[0] !== AMBIENT_CONTRACT.split(".")[0]) throw new AmbientError("invalid", `Unsupported ambient draft version ${d.schema_version}.`);
  return d;
}
function checkSession(s: Session, encounterId: string): Session {
  if (!s || s.encounter_id !== encounterId) throw new AmbientError("invalid", "The server answered for a different encounter. Nothing was shown.");
  return s;
}

export class HttpAmbient implements AmbientAdapter {
  readonly kind = "http" as const;
  constructor(private encounterId: string) {}
  async capabilities() {
    try { const c = await call<Capabilities>("/ambient/v1/capabilities", { background: true }); return c?.enabled ? c : null; }
    catch (x) { if (x instanceof AmbientError && x.kind === "unavailable") return null; throw x; }
  }
  async start(encounterId: string, requestId: string, consent: { given_by: ConsentBy; method: ConsentMethod }) {
    return checkSession(await call<Session>(`/ambient/v1/encounters/${encounterId}/sessions`, { body: { request_id: requestId, consent } }), this.encounterId);
  }
  async sessions(encounterId: string) { return (await call<{ sessions: Session[] }>(`/ambient/v1/encounters/${encounterId}/sessions`, { background: true })).sessions.map((s) => checkSession(s, this.encounterId)); }
  async send(sid: string, segments: Segment[]) {
    return checkSession((await call<{ session: Session }>(`/ambient/v1/sessions/${sid}/segments`, { body: { schema_version: INPUT_VERSION, segments } })).session, this.encounterId);
  }
  async act(sid: string, action: SessionAction) { return checkSession(await call<Session>(`/ambient/v1/sessions/${sid}/${action}`, { method: "POST", body: {} }), this.encounterId); }
  async session(sid: string) { return checkSession(await call<Session>(`/ambient/v1/sessions/${sid}`, { background: true }), this.encounterId); }
  async draft(sid: string) { return checkDraft((await call<{ draft: AmbientDraft }>(`/ambient/v1/sessions/${sid}/draft`, { background: true })).draft, this.encounterId); }
  resolveIdentity(sid: string, body: IdentityResolutionRequest) { return call<IdentityResolutionResult>(`/ambient/v1/sessions/${sid}/identity-resolutions`, { body }); }
  finalize(_e: string, sid: string, body: FinalizeRequest) { return call<Finalized>(`/ambient/v1/sessions/${sid}/finalize`, { body }); }
}

// Which adapter: the HTTP one, unless this is a TEST build (NEXT_PUBLIC_AMBIENT_ADAPTER=test-mock) served from localhost.
// A test build served anywhere else refuses to start rather than show simulated output as if it were real.
export const MOCK_REQUESTED = process.env.NEXT_PUBLIC_AMBIENT_ADAPTER === "test-mock";
export const isTestHost = () => typeof location !== "undefined" && ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);
export async function pick(encounterId: string): Promise<AmbientAdapter> {
  if (!MOCK_REQUESTED) return new HttpAmbient(encounterId);
  if (!isTestHost()) throw new AmbientError("unavailable", "This build uses simulated test data and only runs on a test machine.");
  const { MockAmbient } = await import("./mock");
  return new MockAmbient(encounterId);
}
