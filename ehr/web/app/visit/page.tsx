"use client";
// The 45-second visit: tech vitals -> doctor dictates (in-browser Whisper) -> Process
// (de-identified text to the scribe model) -> review the note and codes -> Sign.
import { useCallback, useEffect, useRef, useState } from "react";
import { api, BASE, DEMO, role, type Role } from "@/lib/api";
import { useDictation } from "@/lib/useDictation";
import { hasBrowserSpeech, useBrowserSpeech } from "@/lib/useBrowserSpeech";

const EXAM: [string, string][] = [
  ["lids", "Lids"], ["conjunctiva", "Conjunctiva"], ["cornea", "Cornea"], ["anterior_chamber", "Anterior chamber"],
  ["lens", "Lens"], ["macula", "Macula"], ["optic_nerve", "Optic nerve"], ["periphery", "Periphery"],
];
const VITALS = ["va_sc_od", "va_sc_os", "iop_od", "iop_os"] as const;
type Code = { code: string; description: string; modifiers: string[] };
type Note = {
  sent_to_llm: string; findings: Record<string, string | null>; problems: string[]; total_charges: number;
  billing: { visit_code: Code; procedures: Code[]; diagnostics: Code[]; icd10_codes: { code: string; description: string; eye: string }[]; ncci_flags: string[] };
};

export default function Visit() {
  const [id, setId] = useState(""); // from ?id=, read after mount
  useEffect(() => setId(new URLSearchParams(location.search).get("id") ?? ""), []);
  const [me, setMe] = useState<Role | null>(null); // read after mount (sessionStorage is client-only)
  useEffect(() => setMe(role()), []);
  const [enc, setEnc] = useState<any>(null);
  const [vitals, setVitals] = useState<Record<string, string>>({});
  const [transcript, setTranscript] = useState("");
  const [note, setNote] = useState<Note | null>(null);
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [started, setStarted] = useState<number | null>(null);
  const [now, setNow] = useState(Date.now());
  const [done, setDone] = useState<number | null>(null);
  const box = useRef<HTMLTextAreaElement>(null);

  const load = () =>
    api(`/encounters/${id}`).then((e) => {
      setEnc(e);
      setVitals(Object.fromEntries(VITALS.map((k) => [k, e.findings?.[k]?.toString() ?? ""])));
    }).catch((x) => setMsg({ text: x.message, cls: "bad" }));
  useEffect(() => void (id && load()), [id]);
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(t);
  }, []);

  const onCommit = useCallback((t: string) => setTranscript((s) => (s ? s + " " : "") + t), []);
  // Demo: the browser's own speech recognition when it has one (instant, no download). Real app, or a
  // browser without it (Firefox): on-device Whisper. Both hooks are called so React's hook order never changes.
  const whisper = useDictation(onCommit);
  const browser = useBrowserSpeech(onCommit);
  const [useBrowser, setUseBrowser] = useState(false);
  useEffect(() => setUseBrowser(DEMO && hasBrowserSpeech()), []);
  const dict = useBrowser ? browser : whisper;
  const signed = enc && !["queued", "in-progress"].includes(enc.status);

  async function saveVitals() {
    const body: Record<string, string | number> = {};
    for (const k of VITALS) if (vitals[k]) body[k] = k.startsWith("iop") ? Number(vitals[k]) : vitals[k].toUpperCase();
    try {
      await api(`/encounters/${id}/findings`, { method: "PUT", body });
      setMsg({ text: "Vitals saved", cls: "ok" });
      load();
    } catch (x: any) {
      setMsg({ text: x.message, cls: "bad" });
    }
  }

  function toggleMic() {
    if (dict.status === "idle" || dict.status === "error") {
      setStarted((s) => s ?? Date.now());
      dict.start();
    } else dict.stop();
  }

  async function processNote() {
    if (dict.status === "listening" || dict.status === "loading") dict.stop();
    setBusy("Structuring note...");
    try {
      setNote(await api<Note>(`/encounters/${id}/process`, { body: { transcript } }));
      setMsg(null);
    } catch (x: any) {
      setMsg({ text: x.message, cls: "bad" });
    }
    setBusy("");
  }

  async function signNote() {
    if (!note) return;
    setBusy("Signing...");
    try {
      const r = await api(`/encounters/${id}/sign`, { body: { findings: note.findings, billing: note.billing } });
      setDone(Date.now());
      setMsg({ text: `Signed. Claim ${r.claim.claim_id.slice(0, 8)} queued for billing, $${r.claim.total_charges}.`, cls: "ok" });
      load();
    } catch (x: any) {
      setMsg({ text: x.message, cls: "bad" });
    }
    setBusy("");
  }

  const setField = (k: string, v: string) => setNote((n) => n && { ...n, findings: { ...n.findings, [k]: v || null } });
  const setProc = (i: number, mod: string) =>
    setNote((n) => n && { ...n, billing: { ...n.billing, procedures: n.billing.procedures.map((p, j) => (j === i ? { ...p, modifiers: mod ? [mod] : [] } : p)) } });
  const dropLine = (kind: "procedures" | "diagnostics", i: number) =>
    setNote((n) => n && { ...n, billing: { ...n.billing, [kind]: n.billing[kind].filter((_, j) => j !== i) } });

  if (!enc) return <main><p className="muted">Loading...</p>{msg && <p className={msg.cls}>{msg.text}</p>}</main>;
  const secs = started ? Math.round(((done ?? now) - started) / 1000) : 0;

  return (
    <main>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <div>
          <a href={BASE + "/worklist"} className="muted">Back to today</a>
          <h1 style={{ marginBottom: 0 }}>{enc.last_name}, {enc.first_name}</h1>
          <span className="muted">DOB {enc.dob} · {enc.date_of_service} · </span><span className="pill">{enc.status}</span>
        </div>
        {started && <div className={"timer " + (secs <= 45 ? "ok" : "warn")}>{secs}s</div>}
      </div>
      {msg && <p className={msg.cls}>{msg.text}</p>}

      <section className="card">
        <h2>1. Technician: vision and pressure</h2>
        <div className="grid">
          {VITALS.map((k) => (
            <label key={k}>{k.startsWith("va") ? "VA sc " : "IOP "}{k.endsWith("od") ? "OD (right)" : "OS (left)"}
              <input value={vitals[k] ?? ""} disabled={signed} inputMode={k.startsWith("iop") ? "numeric" : "text"}
                placeholder={k.startsWith("va") ? "20/20, CF, HM..." : "mmHg"} onChange={(e) => setVitals({ ...vitals, [k]: e.target.value })} />
            </label>
          ))}
        </div>
        <p />
        <button onClick={saveVitals} disabled={signed}>Save vitals</button>
      </section>

      {me === "provider" && !signed && (
        <section className="card">
          <h2>2. Dictate</h2>
          <div className="row">
            <button className={"big " + (dict.status === "listening" ? "rec" : "primary")} onClick={toggleMic}>
              {dict.status === "listening" ? "Stop" : dict.status === "loading" ? `Loading speech model ${dict.progress}%` : "Start"}
            </button>
            <button className="big" onClick={processNote} disabled={!transcript.trim() || !!busy}>Process</button>
            <span className="muted">{useBrowser ? "Demo: uses your browser's speech recognition. Press Start, talk, press Stop." : "Speech is transcribed on this device; only de-identified text is sent for structuring."}</span>
          </div>
          {dict.status === "error" && <p className="bad">Dictation stopped: {dict.error || "microphone not available"}. Press Start to try again, or type the dictation below.</p>}
          {dict.status === "loading" && <p className="muted">First use downloads the speech model (about 80 MB), then it is cached. Keep talking; audio is kept while it loads.</p>}
          <p />
          <textarea ref={box} value={transcript} onChange={(e) => setTranscript(e.target.value)}
            placeholder="e.g. Lids OU clear. Trace cell OD. Lens OS 2+ NS. OCT macula. Eylea injection OS. Plan: return 4 weeks." />
          {dict.partial && <p className="partial">{dict.partial}</p>}
          {busy && <p className="muted">{busy}</p>}
        </section>
      )}

      {note && !signed && (
        <section className="card">
          <h2>3. Review and sign</h2>
          <table>
            <thead><tr><th>Structure</th><th>OD (right)</th><th>OS (left)</th></tr></thead>
            <tbody>
              {EXAM.map(([k, label]) => (
                <tr key={k}>
                  <td>{label}</td>
                  {["od", "os"].map((e) => (
                    <td key={e}><input value={note.findings[`${k}_${e}`] ?? ""} placeholder="not examined" onChange={(ev) => setField(`${k}_${e}`, ev.target.value)} /></td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          <p />
          <div className="grid">
            <label>Assessment<textarea value={note.findings.assessment_text ?? ""} onChange={(e) => setField("assessment_text", e.target.value)} /></label>
            <label>Plan<textarea value={note.findings.plan_text ?? ""} onChange={(e) => setField("plan_text", e.target.value)} /></label>
          </div>
          <h2 style={{ marginTop: 18 }}>Codes</h2>
          <table>
            <tbody>
              <tr><td><b>{note.billing.visit_code.code}</b></td><td>{note.billing.visit_code.description}</td><td>visit</td><td /></tr>
              {note.billing.procedures.map((p, i) => (
                <tr key={"p" + i}>
                  <td><b>{p.code}</b></td><td>{p.description}</td>
                  <td>
                    <select value={p.modifiers[0] ?? ""} onChange={(e) => setProc(i, e.target.value)} aria-label="Laterality">
                      <option value="">no modifier</option><option value="RT">-RT</option><option value="LT">-LT</option><option value="50">-50</option>
                    </select>
                  </td>
                  <td><button onClick={() => dropLine("procedures", i)}>Remove</button></td>
                </tr>
              ))}
              {note.billing.diagnostics.map((d, i) => (
                <tr key={"d" + i}><td><b>{d.code}</b></td><td>{d.description}</td><td>imaging</td><td><button onClick={() => dropLine("diagnostics", i)}>Remove</button></td></tr>
              ))}
              {note.billing.icd10_codes.map((d, i) => (
                <tr key={"x" + i}><td><b>{d.code}</b></td><td>{d.description}</td><td>ICD-10 {d.eye}</td><td /></tr>
              ))}
            </tbody>
          </table>
          {note.billing.ncci_flags.map((f) => <p key={f} className="warn">NCCI: {f}</p>)}
          {note.problems.map((p) => <p key={p} className="bad">Fix before signing: {p}</p>)}
          <details><summary className="muted">What was sent to the AI (de-identified)</summary><pre>{note.sent_to_llm}</pre></details>
          <p />
          <button className="primary big" onClick={signNote} disabled={!!busy}>Sign</button>
        </section>
      )}

      {signed && enc.findings && (
        <section className="card">
          <h2>Signed note</h2>
          <table><tbody>
            {EXAM.map(([k, label]) => (enc.findings[`${k}_od`] || enc.findings[`${k}_os`]) && (
              <tr key={k}><td>{label}</td><td>{enc.findings[`${k}_od`] ?? ""}</td><td>{enc.findings[`${k}_os`] ?? ""}</td></tr>
            ))}
          </tbody></table>
          {enc.findings.assessment_text && <p><b>Assessment:</b> {enc.findings.assessment_text}</p>}
          {enc.findings.plan_text && <p><b>Plan:</b> {enc.findings.plan_text}</p>}
        </section>
      )}
    </main>
  );
}
