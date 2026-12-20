// TEST-ONLY typed mock of the ambient service (contract 1.2), used by the browser tests until the backend mounts the ambient
// routes. Loaded only by adapter.ts `pick` in a build made with NEXT_PUBLIC_AMBIENT_ADAPTER=test-mock AND served from localhost.
// Every draft it returns says `processing.simulated: true` and `provider: "test-mock"`, which the screen shows as
// "Simulated test data" on everything derived from it. Scenarios are scripted, synthetic conversations; nothing here is clinical.
//
// What is real even in this mode: the microphone permission (getUserMedia), the encounter, durable physician drafts,
// revision conflicts and signing (the real backend). `adopt` sends the PHYSICIAN's final statements to the real
// /encounters/{id}/process, so the note, its review items and its signature come from the real server.
// Session state lives in localStorage (synthetic test data only) so two windows of one test browser share one session.
import { api } from "@/lib/api";
import type { Note } from "@/lib/encounter/model";
import { AmbientError, type AmbientDraft, type Capabilities, type ConsentBy, type ConsentMethod, type Fact, type FinalizeRequest, type IdentityHold, type IdentityResolutionRequest, type IdentityResolutionResult, type Issue, type Segment, type Session, type Speaker } from "./contract";
import type { AmbientAdapter, Finalized, SessionAction } from "./adapter";
import type { Transcriber } from "./transcriber";

type FactSpec = Partial<Fact> & { category: string; text: string };
type Line = { speaker: Speaker; text: string; facts?: FactSpec[]; issues?: Omit<Issue, "fact_ids" | "evidence">[]; hold?: string; affirms?: boolean; section?: string };
export type ScenarioName = "routine" | "complicated" | "wrong_patient" | "conflict";

const P = "physician" as const, PT = "patient" as const;
export const SCENARIOS: Record<ScenarioName, Line[]> = {
  routine: [
    { speaker: P, text: "Good morning, what brings you in today?" },
    { speaker: PT, text: "My reading vision is blurry in the left eye.", facts: [{ category: "chief_complaint", text: "blurry reading vision, left eye", source: "patient_reported", eye: "OS" }] },
    { speaker: P, text: "Lids OU normal.", facts: [{ category: "exam_finding", field: "lids_od", text: "Lids normal", eye: "OU" }] },
    { speaker: P, text: "Cornea OU clear.", facts: [{ category: "exam_finding", field: "cornea_od", text: "Cornea clear", eye: "OU" }] },
    { speaker: P, text: "Lens OS 2+ nuclear sclerosis.", facts: [{ category: "exam_finding", field: "lens_os", text: "2+ nuclear sclerosis", eye: "OS" }] },
    { speaker: P, text: "Macula OU flat.", facts: [{ category: "exam_finding", field: "macula_od", text: "Macula flat", eye: "OU" }] },
    { speaker: P, text: "Assessment: cataract OS.", facts: [{ category: "assessment", field: "assessment_text", text: "cataract OS", eye: "OS" }] },
    { speaker: P, text: "Plan: return 6 months.", facts: [{ category: "follow_up", text: "return 6 months" }] },
  ],
  complicated: [
    { speaker: P, text: "How has the right eye been since the last injection?" },
    { speaker: PT, text: "I had a shot in this eye last month at another clinic.", facts: [{ category: "ocular_history", text: "injection last month at another clinic", source: "patient_reported", temporality: "historical", eye: "OD" }],
      issues: [{ id: "iss-attr-1", kind: "attribution", blocking: false, field: null, message: "Patient-reported injection at another clinic: kept as history, not billed." }] },
    { speaker: "nurse", text: "Pressure was 26 when I checked.", section: "reported_for_confirmation", facts: [{ category: "measurement", field: "iop_od", text: "pressure 26", source: "nurse_reported", value: "26" }] },
    { speaker: P, text: "Lids OU normal.", facts: [{ category: "exam_finding", field: "lids_od", text: "Lids normal", eye: "OU" }] },
    { speaker: P, text: "Lens OS possibly early cataract.", facts: [{ category: "exam_finding", field: "lens_os", text: "possibly early cataract", eye: "OS", certainty: "uncertain" }],
      issues: [{ id: "iss-unc-lens", kind: "uncertain", blocking: true, field: "lens_os", message: "Hedged finding (“possibly”): confirm or correct the lens OS finding." }] },
    { speaker: P, text: "Macula OD subretinal fluid.", facts: [{ category: "exam_finding", field: "macula_od", text: "subretinal fluid", eye: "OD" }] },
    { speaker: P, text: "OCT macula OD shows subretinal fluid.", facts: [{ category: "imaging_interpretation", text: "OCT macula OD: subretinal fluid", eye: "OD" }] },
    { speaker: P, text: "Eylea injection OD today, went well.", facts: [{ category: "procedure", text: "Eylea injection OD", eye: "OD", temporality: "completed" }] },
    { speaker: P, text: "Assessment: wet AMD OD.", facts: [{ category: "assessment", field: "assessment_text", text: "wet AMD OD", eye: "OD" }] },
    { speaker: P, text: "Plan: start timolol 0.5% OD bid.", facts: [{ category: "prescription", text: "timolol 0.5% OD bid", eye: "OD", medication: { name: "timolol 0.5%", action: "start", sig: "bid" } }] },
    { speaker: P, text: "Order visual field OU.", facts: [{ category: "order", text: "visual field OU", eye: "OU" }] },
    { speaker: P, text: "Return 4 weeks.", facts: [{ category: "follow_up", text: "return 4 weeks" }] },
  ],
  wrong_patient: [
    { speaker: P, text: "Lids OU normal.", facts: [{ category: "exam_finding", field: "lids_od", text: "Lids normal", eye: "OU" }] },
    { speaker: P, text: "Hold on, is this the right patient? The schedule said Margaret.", hold: "Hold on, is this the right patient? The schedule said Margaret." },
    { speaker: P, text: "Lens OS 2+ nuclear sclerosis.", facts: [{ category: "exam_finding", field: "lens_os", text: "2+ nuclear sclerosis", eye: "OS" }] },
    { speaker: P, text: "Yes, it is the right patient.", affirms: true },
    { speaker: P, text: "Assessment: cataract OS.", facts: [{ category: "assessment", field: "assessment_text", text: "cataract OS", eye: "OS" }] },
    { speaker: P, text: "Plan: return 6 months.", facts: [{ category: "follow_up", text: "return 6 months" }] },
  ],
  conflict: [
    { speaker: P, text: "IOP OD 18.", facts: [{ category: "measurement", field: "iop_od", text: "IOP OD 18", value: "18", eye: "OD", status: "contradicted" }] },
    { speaker: P, text: "Lids OU normal.", facts: [{ category: "exam_finding", field: "lids_od", text: "Lids normal", eye: "OU" }] },
    { speaker: P, text: "IOP OD 31.", facts: [{ category: "measurement", field: "iop_od", text: "IOP OD 31", value: "31", eye: "OD", status: "contradicted" }],
      issues: [{ id: "iss-iop-conflict", kind: "contradiction", blocking: true, field: "iop_od", message: "Two different right-eye pressures were said (18 and 31) with no correction. Neither is in the draft until you choose." }] },
    { speaker: P, text: "Assessment: primary open angle glaucoma OD.", facts: [{ category: "assessment", field: "assessment_text", text: "primary open angle glaucoma OD", eye: "OD" }] },
    { speaker: P, text: "Plan: return 3 months.", facts: [{ category: "follow_up", text: "return 3 months" }] },
  ],
};

export const scenarioName = (): ScenarioName => { try { const s = localStorage.getItem("ambient-test-scenario") as ScenarioName | null; return s && s in SCENARIOS ? s : "routine"; } catch { return "routine"; } };
const failMode = () => { try { return localStorage.getItem("ambient-test-fail") ?? ""; } catch { return ""; } };

type Store = { encounter_id: string; state: Session["state"]; consent: Session["consent"]; segments: Record<string, Segment>; scenario: ScenarioName; request_id: string;
  resolutions: Record<string, { action: string; at: string; request_id: string }>; version: number; revision: number; row: number; rejected: number; finalized: Session["finalized"]; created_at: string };
const key = (sid: string) => "ambient-test-mock:" + sid;
const load = (sid: string): Store => { const s = localStorage.getItem(key(sid)); if (!s) throw new AmbientError("session_not_found", "The recording session is not on the server.", false, 404); return JSON.parse(s); };
const save = (sid: string, s: Store) => { s.row++; localStorage.setItem(key(sid), JSON.stringify(s)); };
const all = (): [string, Store][] => Object.keys(localStorage).filter((k) => k.startsWith("ambient-test-mock:")).map((k) => [k.slice(18), JSON.parse(localStorage.getItem(k)!)]);
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
// the mock answers like a network service: a little latency, offline when the browser is offline, and test-chosen failures
async function net() {
  await wait(40);
  if (typeof navigator !== "undefined" && !navigator.onLine) throw new AmbientError("network", "The server could not be reached.", true);
  if (failMode() === "signed_out") throw new AmbientError("signed_out", "Your sign-in ended.", false, 401);
}
const closed = (s: Store) => s.state === "discarded" || s.state === "withdrawn" || s.state === "closed";

export class MockAmbient implements AmbientAdapter {
  readonly kind = "test-mock" as const;
  constructor(private encounterId: string) {}
  async capabilities(): Promise<Capabilities | null> {
    await net();
    return failMode() === "unavailable" ? null : { api_version: "1.0", enabled: true, provider: "test-mock", simulated: true, draft_schema: "1.2", segment_schema_versions: ["1.2"], max_segments_per_request: 500, retention_hours: 12 };
  }
  private view(sid: string, s: Store): Session {
    const holds = build(sid, s).identity;
    return { api_version: "1.0", session_id: sid, encounter_id: s.encounter_id, state: s.state, recording: s.state === "recording", consented: !!s.consent && s.state !== "withdrawn", consent: s.consent,
      segments: Object.keys(s.segments).length, transcript_revision: s.revision, rejected_segments: s.rejected, row_version: s.row,
      identity: { version: holds.version, signing_blocked: holds.signing_blocked, holds: holds.holds.map((h) => ({ hold_id: h.id, status: h.status })) },
      finalized: s.finalized, provider: "test-mock", simulated: true, created_at: s.created_at, expires_at: null, end_reason: null };
  }
  async start(encounterId: string, requestId: string, consent: { given_by: ConsentBy; method: ConsentMethod }) {
    await net();
    const mine = all().filter(([, s]) => s.encounter_id === encounterId);
    const same = mine.find(([, s]) => s.request_id === requestId); if (same) return { ...this.view(same[0], same[1]), replayed: true };
    const live = mine.find(([, s]) => s.state === "recording" || s.state === "paused");
    if (live) throw new AmbientError("active_session_exists", "A recording already exists for this visit.", false, 409, { session_id: live[0] });
    const sid = "mock" + Math.random().toString(16).slice(2, 10);
    const s: Store = { encounter_id: encounterId, state: "recording", consent: { ...consent, recorded_at: new Date().toISOString() }, segments: {}, scenario: scenarioName(), request_id: requestId,
      resolutions: {}, version: 0, revision: 0, row: 0, rejected: 0, finalized: [], created_at: new Date().toISOString() };
    save(sid, s); return this.view(sid, s);
  }
  async sessions(encounterId: string) { await net(); return all().filter(([, s]) => s.encounter_id === encounterId).sort((a, b) => b[1].created_at.localeCompare(a[1].created_at)).map(([sid, s]) => this.view(sid, s)); }
  async send(sid: string, segs: Segment[]) {
    await net(); const s = load(sid);
    if (closed(s)) throw new AmbientError("consent", "The session is closed.", false, 409, { state: s.state });
    for (const g of segs) {
      const held = s.segments[g.id];
      if (s.state !== "recording" && !held) { s.rejected++; continue; }   // paused / stopped: only revisions of ids already received (CONTRACT.md)
      if (held && ((held.final && !g.final) || (held.revision ?? 0) >= g.revision)) continue;   // stale: never replace a final / newer text
      s.segments[g.id] = g; s.revision++;
    }
    save(sid, s); return this.view(sid, s);
  }
  async act(sid: string, action: SessionAction) {
    await net(); const s = load(sid);
    const next = ({ pause: "paused", resume: "recording", stop: "stopped", discard: "discarded", "withdraw-consent": "withdrawn" } as const)[action];
    if (s.state === next) return this.view(sid, s);   // repeating an action is a no-op (safe retry)
    if (closed(s) && !(action === "withdraw-consent" && s.state === "discarded")) throw new AmbientError("consent", "The session is closed.", false, 409, { state: s.state });
    if (action === "resume" && s.state !== "paused") throw new AmbientError("consent", "Not paused.", false, 409, { state: s.state });
    s.state = next;
    if (next === "discarded" || next === "withdrawn") s.segments = {};
    save(sid, s); return this.view(sid, s);
  }
  async session(sid: string) { await net(); return this.view(sid, load(sid)); }
  async draft(sid: string): Promise<AmbientDraft> { await net(); const s = load(sid); if (closed(s)) throw new AmbientError("consent", "The session is closed.", false, 409, { state: s.state }); return build(sid, s); }
  async resolveIdentity(sid: string, body: IdentityResolutionRequest): Promise<IdentityResolutionResult> {
    await net(); const s = load(sid);
    const d = build(sid, s);
    const h = d.identity.holds.find((x) => x.id === body.hold_id);
    if (!h || closed(s)) throw new AmbientError("identity_refused", "That identity question is no longer open in this session.", false, 422);
    if (body.expected_identity_version !== d.identity.version) throw new AmbientError("identity_conflict", "The identity question changed since you looked. Look again.", true, 409);
    if (h.status === "wrong_patient_confirmed" && body.action === "confirm_right_patient") throw new AmbientError("identity_refused", "A confirmed wrong patient cannot be reversed.", false, 422);
    if (s.resolutions[h.id]) return { result: "already_resolved", hold_id: h.id, session: this.view(sid, s) };
    s.resolutions[h.id] = { action: body.action, at: new Date().toISOString(), request_id: body.request_id }; s.version++; save(sid, s);
    return { result: body.action === "confirm_wrong_patient" ? "confirmed_wrong" : "released", hold_id: h.id, session: this.view(sid, s) };
  }
  // Stand-in for POST /ambient/v1/sessions/{sid}/finalize: the physician's statements go through the REAL /process, so the note,
  // its review and its signature are the real server's. What the real finalize adds (ambient review items, identity checks at
  // /sign) is NOT enforced by today's server: the screen blocks signing itself while a hold is open (see useAmbient).
  async finalize(encounterId: string, sid: string, body: FinalizeRequest, text: string): Promise<Finalized> {
    await net(); const s = load(sid);
    if (closed(s)) throw new AmbientError("consent", "The session is closed.", false, 409, { state: s.state });
    if (!text.trim()) throw new AmbientError("nothing_to_finalize", "Nothing the physician said was recorded, so there is nothing to structure.", false, 422);
    const n = await api<Note>(`/encounters/${encounterId}/process`, { body: { transcript: text } });
    s.finalized.unshift({ draft_version: n.draft_version ?? 0, transcript_revision: s.revision, identity_version: s.version, created_at: new Date().toISOString() }); save(sid, s);
    return { ...n, source: "ambient", session: this.view(sid, s), ambient: { session_id: sid, transcript_revision: s.revision, transcript_digest: String(s.revision), draft: build(sid, s) } };
  }
}

// A draft from the FINAL segments received so far, exactly as scripted for the scenario (line i = segment seq i).
function build(sid: string, s: Store): AmbientDraft {
  const lines = SCENARIOS[s.scenario];
  const finals = Object.values(s.segments).filter((g) => g.final).sort((a, b) => a.seq - b.seq);
  const facts: Fact[] = [], issues: Issue[] = [], sections: Record<string, string[]> = {}, holds: IdentityHold[] = [];
  const spoken: string[] = [];
  for (const g of finals) {
    const line = lines[g.seq]; if (!line) continue;
    const ev = [{ segment_id: g.id, quote: g.text, speaker: g.speaker, start_ms: g.start_ms, end_ms: g.end_ms }];
    (line.facts ?? []).forEach((f, k) => {
      const fact: Fact = { id: `f-${g.seq}-${k}`, field: null, value: null, eye: null, source: g.speaker === "physician" ? "physician_statement" : g.speaker === "nurse" ? "nurse_reported" : g.speaker === "patient" ? "patient_reported" : "unattributed",
        attribution_reliable: true, certainty: "asserted", temporality: "current", status: "active", superseded_by: null, evidence: ev, ...f } as Fact;
      facts.push(fact);
      const sec = line.section ?? ({ chief_complaint: "chief_complaint", exam_finding: "examination", measurement: "measurements", assessment: "assessment", follow_up: "follow_up", prescription: "proposed_prescriptions",
        order: "proposed_orders", procedure: "plan", imaging_interpretation: "imaging_interpretation", ocular_history: "ocular_history" } as Record<string, string>)[f.category] ?? "plan";
      (sections[sec] ??= []).push(fact.id);
    });
    for (const i of line.issues ?? []) issues.push({ ...i, fact_ids: facts.filter((f) => f.field && f.field === i.field).map((f) => f.id), evidence: ev });
    if (line.hold) {
      const id = "idh_" + sid.slice(-6) + "_" + g.seq, r = s.resolutions[id];
      holds.push({ id, status: r ? (r.action === "confirm_wrong_patient" ? "wrong_patient_confirmed" : "resolved") : "open", warning_quote: line.hold, spoken_evidence: [], fact_ids: [], required_action: "resolve_identity",
        explanation: "Someone questioned who the patient is. Spoken words never settle this: check the patient's name and date of birth against the chart, then choose.",
        resolution: r?.action ?? null, resolved_by: r ? "you" : null, resolved_at: r?.at ?? null, warning_in_transcript: true });
    }
    if (line.affirms) spoken.push(g.text);
  }
  for (const h of holds) h.spoken_evidence = spoken;
  // contradicted facts never reach the note: the scripted conflict holds both until the physician decides
  const blocked = holds.some((h) => h.status !== "resolved");
  const n: Note = { sent_to_llm: "", model: "test-mock", draft_version: null, simulated: true, findings: Object.fromEntries(facts.filter((f) => f.field && f.status === "active" && f.source === "physician_statement").map((f) => [f.field!, f.value ?? f.text])),
    problems: [], total_charges: 0, review: issues.filter((i) => i.blocking).map((i) => ({ kind: i.kind, field: i.field, message: i.message })), alerts: [], evidence: [], orders: [], medications: [], follow_up: null,
    billing: { visit_code: { code: "92012", description: "Eye exam, established patient", modifiers: [] }, procedures: [], diagnostics: [], icd10_codes: [], ncci_flags: [] } };
  return { schema_version: "1.2", encounter_id: s.encounter_id, draft_only: true, scribe_result: n, problems: [], facts, sections,
    uncertainties: issues.filter((i) => i.kind === "uncertain"), contradictions: issues.filter((i) => i.kind === "contradiction"), omissions: [], attribution: issues.filter((i) => i.kind === "attribution"), physician_entered_kept: [],
    identity: { version: s.version + holds.length, holds, signing_blocked: blocked && holds.length > 0 },

    processing: { provider: "test-mock", simulated: true, model: "test-mock", transcript_revision: s.revision, transcript_digest: String(s.revision), segments_received: Object.keys(s.segments).length, elapsed_ms: 1 } };
}

// Scripted "speech recognition" for the tests: plays the scenario's lines as provisional then final segments, a line every
// `ms` (default 450 ms; localStorage ambient-test-line-ms). It still needs the real microphone stream (permission is real), and
// stops taking lines while paused. ambient-test-fail=transcriber makes it fail after 2 lines, as a real engine failure would.
export class ScriptedTranscriber implements Transcriber {
  private i = 0; private timer: number | null = null; private emit: (s: Segment) => void = () => {}; private fail: (m: string) => void = () => {};
  private off = 0; private stream: MediaStream | null = null;
  constructor(private prefix: string, private lines = SCENARIOS[scenarioName()], first = 0) { this.i = first; }   // first: lines already recorded before a reload
  private ms() { try { return Number(localStorage.getItem("ambient-test-line-ms")) || 450; } catch { return 450; } }
  private seg(i: number, final: boolean, rev: number): Segment {
    const l = this.lines[i]; const text = final ? l.text : l.text.split(" ").slice(0, Math.max(1, Math.ceil(l.text.split(" ").length / 2))).join(" ");
    return { id: `${this.prefix}-${i}`, speaker: l.speaker, text, start_ms: this.off + i * 4000, end_ms: this.off + i * 4000 + 3500, final, revision: rev, seq: i };
  }
  private step = () => {
    if (failMode() === "transcriber" && this.i >= 2) { this.halt(); this.fail("Speech recognition failed on this device."); return; }
    if (this.i >= this.lines.length) return;
    const i = this.i++;
    this.emit(this.seg(i, false, 1));
    setTimeout(() => this.emit(this.seg(i, true, 2)), Math.round(this.ms() / 3));
  };
  private halt() { if (this.timer) clearInterval(this.timer); this.timer = null; this.stream?.getTracks().forEach((t) => t.stop()); this.stream = null; }
  async start(stream: MediaStream, emit: (s: Segment) => void, fail: (m: string) => void, offsetMs = 0) { this.emit = emit; this.fail = fail; this.stream = stream; this.off = offsetMs; this.timer = window.setInterval(this.step, this.ms()); }
  async flush() { this.halt(); await wait(Math.round(this.ms() / 3) + 20); }
  resume(stream: MediaStream) { this.stream = stream; this.timer = window.setInterval(this.step, this.ms()); }
  close() { this.halt(); }
  done() { return this.i >= this.lines.length; }
}
