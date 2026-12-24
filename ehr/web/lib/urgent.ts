// Who must not wait: the server decides (backend app/urgent.py) and says so on every visit as `urgent`: { reasons, first, noted_by, noted_at }. A reason is a measurement, or until the doctor
// has begun the words the patient came with ("said", "call ..."). `worry`: weaker words, only in colour. Here only who stands first. A patient who already left cannot be "next", but stays on top of the list: somebody has to call them.
export const say = (u?: { reasons: { text: string }[] } | null) => (u?.reasons ?? []).map((r) => r.text).join(" · ");
// For the technician only the words count (the numbers are theirs), until intake is done; a doctor's "Noted" does not send the patient back in that queue.
export const measured = (u: any): any[] => (u?.reasons ?? []).filter((r: any) => /^(iop|va)_/.test(r.field));
export const waitsFirst = (e: any, tech = false): boolean => (tech ? !e.intake_done_at && (e.urgent?.reasons.length ?? 0) > measured(e.urgent).length : !!e.urgent?.first);
// "Next" for a physician: their own urgent patient, wherever they are in the clinic; then whoever `usual` picks. Another doctor's urgent patient is not theirs
// to open next, but is shown on top with that doctor's name. me: null while unknown, then everybody counts as theirs, as they do for a technician.
export const nextUrgent = (rows: any[], me: string | null, tech = false) => rows.find((e) => waitsFirst(e, tech) && !e.left_unseen && (tech || !me || e.provider_id === me));
// The sidebar has read today's visits again (detail: the rows). An open visit listens for news about its own patient (components/UrgentLine.tsx).
export const VISITS = "aetheris:visits";
// Runs f now, or once the finger or mouse button is up: a line put in between press and release moves the button away, and the press is lost.
let down = false;
if (typeof window !== "undefined") { window.addEventListener("pointerdown", (e) => { down = e.button === 0; }, true); for (const up of ["pointerup", "pointercancel"]) addEventListener(up, () => { down = false; }, true); addEventListener("blur", () => { down = false; }); }
export const whenFree = (f: () => void) => { if (!down) f(); else { const t = setInterval(() => { if (!down) { clearInterval(t); f(); } }, 50); } };
