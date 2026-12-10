"use client";
// The physician's one screen: prepared context (left), measurements and alerts (header), dictation,
// the structured draft with every uncertain item flagged, and Review & Sign. Nothing is saved to the
// chart until Sign; the server re-checks every open item, so the browser cannot skip one.
import { useCallback, useEffect, useRef, useState } from "react";
import { api, DEMO, errText, go, link, qs, role, type Role } from "@/lib/api";
import { useDictation } from "@/lib/useDictation";
import { hasBrowserSpeech, useBrowserSpeech } from "@/lib/useBrowserSpeech";
import { useWave } from "@/lib/useWave";
import { day, EYE, Msg, Shell } from "@/components/Shell";

const EXAM: [string, string, string][] = [
  ["lids", "Lids", "Anterior"], ["conjunctiva", "Conjunctiva", "Anterior"], ["cornea", "Cornea", "Anterior"],
  ["anterior_chamber", "Anterior chamber", "Anterior"], ["iris", "Iris", "Anterior"], ["lens", "Lens", "Anterior"],
  ["vitreous", "Vitreous", "Posterior"], ["macula", "Macula", "Posterior"], ["optic_nerve", "Optic nerve", "Posterior"],
  ["vessels", "Vessels", "Posterior"], ["periphery", "Periphery", "Posterior"],
  ["pupils", "Pupils", "Other"], ["visual_fields", "Visual fields", "Other"],
];
type Code = { code: string; description: string; modifiers: string[] };
type Item = { kind: string; field: string | null; message: string };
type Alert = { id: string; severity: string; message: string; source: string };
type Note = {
  sent_to_llm: string; model: string; findings: Record<string, string | null>; problems: string[]; total_charges: number;
  review: Item[]; alerts: Alert[]; evidence: { field: string; quote: string }[];
  orders: { kind: string; title: string; eye: string }[]; medications: { name: string; eye: string; sig: string }[]; follow_up: string | null;
  billing: { visit_code: Code; procedures: Code[]; diagnostics: Code[]; icd10_codes: { code: string; description: string; eye: string }[]; ncci_flags: string[] };
};
const BLOCKING = ["uncertain", "contradiction", "unsupported", "laterality"];
const itemId = (i: Item) => `${i.kind}:${i.field ?? "-"}`;
const mmss = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;

export default function Visit() {
  const [id, setId] = useState("");
  const [me, setMe] = useState<Role | null>(null);
  const [enc, setEnc] = useState<any>(null);
  const [transcript, setTranscript] = useState("");
  const [note, setNote] = useState<Note | null>(null);
  const [ack, setAck] = useState<Set<string>>(new Set());
  const [edits, setEdits] = useState(0);
  const [showAll, setShowAll] = useState(false);
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [amend, setAmend] = useState("");
  // Physician time: counted while this page is visible, from opening the visit to signing (sent with the signature).
  const active = useRef(0);
  const [secs, setSecs] = useState(0);
  const [next, setNext] = useState<any>(null);
  const [recSecs, setRecSecs] = useState(0);

  useEffect(() => { setId(qs("id")); setMe(role()); }, []);
  const load = () => api(`/encounters/${id}`).then(setEnc).catch((x) => setMsg({ text: errText(x), cls: "bad" }));
  useEffect(() => void (id && load()), [id]);
  const open = enc && ["queued", "in-progress"].includes(enc.status);

  const onCommit = useCallback((t: string) => setTranscript((s) => (s ? s + " " : "") + t), []);
  // Demo: the browser's own speech recognition when present (Chrome sends audio to Google: demo only).
  // Real app: on-device Whisper, audio never leaves the device. Both hooks always run (fixed hook order).
  const whisper = useDictation(onCommit);
  const browser = useBrowserSpeech(onCommit);
  const [useBrowser, setUseBrowser] = useState(false);
  useEffect(() => setUseBrowser(DEMO && hasBrowserSpeech()), []);
  const dict = useBrowser ? browser : whisper;
  const listening = dict.status === "listening";
  const wave = useWave(listening);

  useEffect(() => {
    const t = setInterval(() => {
      if (open && me === "provider" && document.visibilityState === "visible") setSecs(++active.current);
      if (listening) setRecSecs((s) => s + 1);
    }, 1000);
    return () => clearInterval(t);
  }, [open, me, listening]);

  async function processNote() {
    if (listening || dict.status === "loading") dict.stop();
    if (!transcript.trim()) return;
    setBusy("Structuring the note...");
    try {
      const n = await api<Note>(`/encounters/${id}/process`, { body: { transcript } });
      setNote(n); setAck(new Set()); setMsg(null);
    } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    setBusy("");
  }

  async function sign() {
    if (!note) return;
    setBusy("Signing...");
    try {
      // An edited field resolves its review items: send those items' ids, as the server knows them.
      const acknowledged = [...[...ack].filter((k) => !k.startsWith("resolved:")), ...note.review.filter((i) => ack.has(`resolved:${i.field}`)).map(itemId)];
      const r = await api(`/encounters/${id}/sign`, { body: { acknowledged,
        findings: note.findings, billing: note.billing, orders: note.orders, medications: note.medications,
        follow_up: note.follow_up, metrics: { physician_seconds: active.current, edits } } });
      setMsg({ text: `Signed in ${mmss(active.current)}. Claim ${r.claim_review.length ? "sent to billing review (" + r.claim_review.join("; ") + ")" : "queued for submission"}` +
        (r.recall_due ? `; follow-up due ${r.recall_due}.` : "."), cls: "ok" });
      setNote(null); load();
      // Straight on to the next patient who is ready (no trip back to the list).
      api<any[]>("/encounters").then((rs) => setNext(rs.find((e) => e.encounter_id !== id && e.intake_done_at && !["signed", "billed"].includes(e.status)) ?? null)).catch(() => {});
    } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    setBusy("");
  }
  async function addAmendment() {
    try { await api(`/encounters/${id}/amend`, { body: { text: amend } }); setAmend(""); load(); }
    catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
  }

  // Medication drafts changed: re-run the allergy / drug-disease checks (same rules the server applies at Sign).
  const medKey = JSON.stringify(note?.medications ?? null);
  useEffect(() => {
    if (!note) return;
    const t = setTimeout(() => api<Alert[]>(`/encounters/${id}/check-meds`, { body: { medications: note.medications } })
      .then((stop) => setNote((n) => n && { ...n, alerts: [...n.alerts.filter((a) => a.severity !== "stop"), ...stop] })).catch(() => {}), 400);
    return () => clearTimeout(t);
  }, [medKey]);
  const touch = (f: string | null) => { setEdits((n) => n + 1); if (f) setAck((a) => new Set(a).add(`resolved:${f}`)); };
  const setField = (k: string, v: string) => { touch(k); setNote((n) => n && { ...n, findings: { ...n.findings, [k]: v || null } }); };
  const upd = (fn: (n: Note) => Note) => { touch(null); setNote((n) => n && fn(n)); };
  const toggle = (k: string) => setAck((a) => { const b = new Set(a); b.has(k) ? b.delete(k) : b.add(k); return b; });

  if (!enc) return <Shell><p className="muted">Loading...</p><Msg m={msg} /></Shell>;
  const f = enc.findings ?? {}, ctx = enc.context;
  const flagged = new Set((note?.review ?? []).filter((i) => BLOCKING.includes(i.kind)).map((i) => i.field));
  // An item is resolved when ticked, or when the physician edited that field.
  const openItems = note ? [...note.review.filter((i) => BLOCKING.includes(i.kind) && !ack.has(itemId(i)) && !ack.has(`resolved:${i.field}`)),
    ...note.alerts.filter((a) => a.severity === "stop" && !ack.has(a.id))] : [];
  const evidence = (k: string) => note?.evidence.filter((e) => e.field === k).map((e) => e.quote).join(" | ");
  const rows = EXAM.filter(([k]) => showAll || note?.findings[`${k}_od`] || note?.findings[`${k}_os`] || flagged.has(`${k}_od`) || flagged.has(`${k}_os`));
  const signedNote = [...(enc.notes ?? [])].reverse().find((n: any) => n.kind === "signed");
  const ackList = (k: string) => ack.has(k) || ack.has(`resolved:${k.split(":")[1]}`);

  return (
    <Shell wide>
      {/* A. Patient header: identity, status, allergies, alerts, technician measurements */}
      <div className="card banner">
        <div className="row between">
          <div>
            <h1 style={{ margin: 0 }}>{enc.last_name}, {enc.first_name}</h1>
            <span className="muted">DOB {enc.dob} · ID {String(enc.patient_id).slice(0, 8)} · {enc.date_of_service} · {enc.chief_complaint ?? "no reason given"} </span>
            <span className={"pill " + (open ? (enc.intake_done_at ? "ok" : "warn") : "")}>{open ? (enc.intake_done_at ? "intake complete" : "intake not finished") : enc.status}</span>
          </div>
          {open && me === "provider" && <div className={"timer " + (secs < 60 ? "ok" : "warn")} title="Your time on this visit (only while the page is visible)">{mmss(secs)}</div>}
        </div>
        <div className="row" style={{ marginTop: 8 }}>
          {ctx.allergies.length ? ctx.allergies.map((a: any) => <span key={a.allergy_id} className="chip bad">Allergy: {a.substance}</span>)
            : <span className="chip warn">No allergies recorded</span>}
          {ctx.alerts.map((a: Alert) => <span key={a.id} className={"chip " + (a.severity === "info" ? "" : "warn")} title={a.source}>{a.message}</span>)}
        </div>
      </div>
      <div className="card">
        <div className="meas">
          {[["VA sc", "va_sc"], ["VA cc", "va_cc"], ["IOP", "iop"]].map(([label, k]) => (
            <div key={k}><span>{label} OD / OS</span><b>{f[`${k}_od`] ?? "–"} / {f[`${k}_os`] ?? "–"}</b></div>))}
          {(f.pupils_od || f.pupils_os) && <div><span>Pupils</span><b style={{ fontSize: 15 }}>{f.pupils_od ?? "–"} / {f.pupils_os ?? "–"}</b></div>}
          {!enc.intake_done_at && open && <div className="warn" style={{ alignSelf: "center" }}>Technician has not finished intake</div>}
        </div>
      </div>
      <Msg m={msg} />
      {next && <div className="alert ok row between"><span>Next ready: <b>{next.last_name}, {next.first_name}</b> {next.chief_complaint ?? ""}</span>
        <button className="primary" onClick={() => go("/visit?id=" + next.encounter_id)}>Open next patient</button></div>}

      <div className="split">
        {/* Prepared context: from the chart, each item with its source and date */}
        <aside className="card">
          <h3>Problems</h3>
          {ctx.problems.length ? ctx.problems.map((p: any) => <div key={p.problem_id} className="item">{p.description} {EYE(p.eye)} <span className="src">{p.code} · {day(p.recorded_at)}</span></div>) : <p className="muted">None recorded.</p>}
          <h3 style={{ marginTop: 12 }}>Medications</h3>
          {ctx.medications.length ? ctx.medications.map((m: any) => <div key={m.med_id} className="item">{m.name} {EYE(m.eye)} {m.sig} <span className="src">{m.source} · {day(m.recorded_at)}</span></div>) : <p className="muted">None recorded.</p>}
          <h3 style={{ marginTop: 12 }}>Previous visits</h3>
          {ctx.previous.length ? ctx.previous.map((p: any) => (
            <div key={p.encounter_id} className="item"><b>{day(p.date_of_service)}</b> <span className="src">{p.provider}</span>
              <div>{p.assessment_text}</div>{p.plan_text && <div className="muted">Plan: {p.plan_text}</div>}
              {(p.iop_od != null || p.iop_os != null) && <div className="muted">IOP {p.iop_od ?? "–"} / {p.iop_os ?? "–"}</div>}</div>)) : <p className="muted">First visit here.</p>}
          {ctx.open_tasks.length > 0 && <><h3 style={{ marginTop: 12 }}>Open items</h3>
            {ctx.open_tasks.map((t: any) => <div key={t.task_id} className="item">{t.title} <span className="src">{t.role} · {day(t.created_at)}</span></div>)}</>}
          <h3 style={{ marginTop: 12 }}>Insurance</h3>
          {ctx.eligibility ? <div className="item">{ctx.eligibility.active ? "Active" : "Not active"} · {ctx.eligibility.plan_name} <span className="src">checked {day(ctx.eligibility.checked_at)}</span></div> : <p className="muted">Not checked.</p>}
          <p><a href={link(`/patient?id=${enc.patient_id}`)}>Full chart</a></p>
        </aside>

        <div>
          {/* B. Dictation */}
          {open && me === "provider" && (
            <section className="card">
              <div className="row">
                <button className={"big " + (listening ? "rec" : "primary")} onClick={() => (listening ? dict.stop() : dict.start())} disabled={dict.status === "loading"}>
                  {listening ? "Pause" : dict.status === "loading" ? `Loading speech ${dict.progress}%` : transcript ? "Resume dictation" : "Start dictation"}
                </button>
                {listening && <><span className="dot" aria-label="recording" /><canvas ref={wave} className="wave" width={160} height={40} /></>}
                <span className="timer" style={{ fontSize: 16 }}>{mmss(recSecs)}</span>
                <span style={{ flex: 1 }} />
                <button className="big" onClick={processNote} disabled={!transcript.trim() || !!busy}>{note ? "Re-structure" : "Done: structure note"}</button>
              </div>
              <p className="muted">{useBrowser ? "Demo: your browser's speech recognition (Chrome sends audio to Google; demo patients only)." : "Speech is transcribed on this device; only de-identified text goes to the structuring service."}</p>
              {dict.status === "error" && <p className="bad" role="alert">Dictation stopped: {dict.error || "microphone not available"}. Press the button to try again, or type below.</p>}
              {dict.status === "loading" && <p className="muted">First use downloads the speech model (~80 MB), then it is cached. Keep talking; audio is kept while it loads.</p>}
              <textarea value={transcript} onChange={(e) => setTranscript(e.target.value)} aria-label="Dictation"
                placeholder="Speak naturally, e.g. Lids OU normal. Lens OS 2+ NS. Macula OD drusen. Assessment: cataract OS. Plan: continue latanoprost OU qHS, return 6 months." />
              {dict.partial && <p className="partial">{dict.partial}</p>}
              {busy && <p className="muted">{busy}</p>}
            </section>
          )}

          {/* C/D. Structured draft, review items, codes */}
          {note && open && (
            <section className="card">
              <div className="row between"><h2>Draft note</h2><span className="muted">{note.model}</span></div>
              {[...note.review, ...note.alerts.map((a) => ({ kind: a.severity === "stop" ? "alert" : "info", field: a.id, message: a.message }))].map((i) => {
                const k = i.kind === "alert" || i.kind === "info" ? i.field! : itemId(i as Item);
                const blocking = BLOCKING.includes(i.kind) || i.kind === "alert";
                return (
                  <div key={k} className={"alert " + (blocking && !ackList(k) ? "warn" : "ok")}>
                    <label className="row" style={{ color: "var(--ink)", fontSize: 15 }}>
                      {blocking && <input type="checkbox" style={{ width: 24, minHeight: 24 }} checked={ackList(k)} onChange={() => toggle(k)} />}
                      <span style={{ flex: 1 }}><b>{i.kind}</b>: {i.message}</span>
                    </label>
                  </div>);
              })}
              <table>
                <thead><tr><th /><th>OD (right)</th><th>OS (left)</th></tr></thead>
                <tbody>
                  {rows.map(([k, label, seg], n) => (
                    <tr key={k}>
                      <td>{(n === 0 || rows[n - 1][2] !== seg) && <div className="src" style={{ margin: 0 }}>{seg}</div>}{label}</td>
                      {["od", "os"].map((e) => {
                        const key = `${k}_${e}`, hot = flagged.has(key) && !ack.has(`resolved:${key}`);
                        return <td key={e}><input value={note.findings[key] ?? ""} placeholder="not examined" title={evidence(key) ? "Dictated: " + evidence(key) : ""}
                          style={hot ? { borderColor: "var(--warn)", background: "var(--warn-bg)" } : undefined} aria-label={`${label} ${e.toUpperCase()}`}
                          onChange={(ev) => setField(key, ev.target.value)} /></td>;
                      })}
                    </tr>))}
                </tbody>
              </table>
              <button className="link" onClick={() => setShowAll(!showAll)}>{showAll ? "Show dictated fields only" : "Show all exam fields"}</button>
              {note.findings.eom && <p><b>Motility:</b> {note.findings.eom}</p>}
              <div className="grid" style={{ marginTop: 8 }}>
                <label>Assessment<textarea value={note.findings.assessment_text ?? ""} onChange={(e) => setField("assessment_text", e.target.value)} /></label>
                <label>Plan<textarea value={note.findings.plan_text ?? ""} onChange={(e) => setField("plan_text", e.target.value)} /></label>
              </div>

              <h3 style={{ marginTop: 14 }}>Prepared from the plan (created when you sign)</h3>
              {note.medications.map((m, i) => (
                <div key={"m" + i} className="row item">
                  <span className="chip">Rx</span>
                  <input style={{ flex: 2 }} value={m.name} aria-label="Medication" onChange={(e) => upd((n) => ({ ...n, medications: n.medications.map((x, j) => j === i ? { ...x, name: e.target.value } : x) }))} />
                  <select style={{ width: 90 }} value={m.eye} aria-label="Eye" onChange={(e) => upd((n) => ({ ...n, medications: n.medications.map((x, j) => j === i ? { ...x, eye: e.target.value } : x) }))}>
                    {["OD", "OS", "OU", "NA"].map((x) => <option key={x}>{x}</option>)}</select>
                  <input style={{ flex: 2 }} value={m.sig} aria-label="Directions" onChange={(e) => upd((n) => ({ ...n, medications: n.medications.map((x, j) => j === i ? { ...x, sig: e.target.value } : x) }))} />
                  <button className="link" onClick={() => upd((n) => ({ ...n, medications: n.medications.filter((_, j) => j !== i) }))}>Remove</button>
                </div>))}
              {note.orders.map((o, i) => (
                <div key={"o" + i} className="row item"><span className="chip">{o.kind}</span><span style={{ flex: 1 }}>{o.title}</span>{EYE(o.eye)}
                  <button className="link" onClick={() => upd((n) => ({ ...n, orders: n.orders.filter((_, j) => j !== i) }))}>Remove</button></div>))}
              <div className="row item"><span className="chip">Follow-up</span>
                <input style={{ flex: 1 }} value={note.follow_up ?? ""} placeholder="e.g. return 6 weeks" aria-label="Follow-up"
                  onChange={(e) => upd((n) => ({ ...n, follow_up: e.target.value || null }))} /></div>

              <h3 style={{ marginTop: 14 }}>Codes (suggested; checked by the coding rules)</h3>
              <table><tbody>
                <tr><td><b>{note.billing.visit_code.code}</b></td><td>{note.billing.visit_code.description}</td><td>visit</td><td /></tr>
                {note.billing.procedures.map((p, i) => (
                  <tr key={"p" + i}><td><b>{p.code}</b></td><td>{p.description}</td>
                    <td><select value={p.modifiers[0] ?? ""} aria-label="Laterality" onChange={(e) => upd((n) => ({ ...n, billing: { ...n.billing, procedures: n.billing.procedures.map((x, j) => j === i ? { ...x, modifiers: e.target.value ? [e.target.value] : [] } : x) } }))}>
                      <option value="">no modifier</option><option value="RT">-RT</option><option value="LT">-LT</option><option value="50">-50</option></select></td>
                    <td><button className="link" onClick={() => upd((n) => ({ ...n, billing: { ...n.billing, procedures: n.billing.procedures.filter((_, j) => j !== i) } }))}>Remove</button></td></tr>))}
                {note.billing.diagnostics.map((d, i) => (
                  <tr key={"d" + i}><td><b>{d.code}</b></td><td>{d.description}</td><td>imaging</td>
                    <td><button className="link" onClick={() => upd((n) => ({ ...n, billing: { ...n.billing, diagnostics: n.billing.diagnostics.filter((_, j) => j !== i) } }))}>Remove</button></td></tr>))}
                {note.billing.icd10_codes.map((d, i) => (
                  <tr key={"x" + i}><td><b>{d.code}</b></td><td>{d.description}</td><td>ICD-10 {d.eye}</td>
                    <td><button className="link" onClick={() => upd((n) => ({ ...n, billing: { ...n.billing, icd10_codes: n.billing.icd10_codes.filter((_, j) => j !== i) } }))}>Remove</button></td></tr>))}
              </tbody></table>
              {note.billing.ncci_flags.map((x) => <p key={x} className="warn">NCCI: {x} (the claim will go to billing review)</p>)}
              {note.problems.map((p) => <p key={p} className="bad">Fix before signing: {p}</p>)}
              <details><summary className="muted">What was sent for structuring (de-identified)</summary><pre>{note.sent_to_llm}</pre></details>
            </section>
          )}

          {/* Signed: the locked version, amendments, what happened next */}
          {!open && (
            <section className="card">
              <h2>Signed note {signedNote && <span className="muted">version {signedNote.version} · {new Date(signedNote.created_at).toLocaleString()}</span>}</h2>
              <table><tbody>
                {EXAM.map(([k, label]) => (f[`${k}_od`] || f[`${k}_os`]) && (
                  <tr key={k}><td>{label}</td><td>{f[`${k}_od`] ?? ""}</td><td>{f[`${k}_os`] ?? ""}</td></tr>))}
              </tbody></table>
              {f.assessment_text && <p><b>Assessment:</b> {f.assessment_text}</p>}
              {f.plan_text && <p><b>Plan:</b> {f.plan_text}</p>}
              {signedNote?.content?.medications?.map((m: any, i: number) => <div key={i} className="item">Rx: {m.name} {EYE(m.eye)} {m.sig}</div>)}
              {signedNote?.content?.orders?.map((o: any, i: number) => <div key={i} className="item">Order: {o.title}</div>)}
              {(enc.notes ?? []).filter((n: any) => n.kind === "amendment").map((n: any) => (
                <div key={n.note_id} className="alert warn"><b>Amendment v{n.version}</b> {new Date(n.created_at).toLocaleString()}: {n.content.text}</div>))}
              {signedNote?.transcript && <details><summary className="muted">Original dictation</summary><pre>{signedNote.transcript}</pre></details>}
              {me === "provider" && <div className="row" style={{ marginTop: 10 }}>
                <input style={{ flex: 1 }} value={amend} onChange={(e) => setAmend(e.target.value)} placeholder="Add an amendment (the signed version stays as it is)" aria-label="Amendment" />
                <button onClick={addAmendment} disabled={!amend.trim()}>Add amendment</button></div>}
            </section>
          )}
        </div>
      </div>

      {note && open && (
        <div className="signbar">
          <span className={openItems.length ? "warn" : "ok"}>{openItems.length ? `${openItems.length} item${openItems.length > 1 ? "s" : ""} to resolve` : note.problems.length ? note.problems[0] : "Ready to sign"}</span>
          <button className="primary big" onClick={sign} disabled={!!busy || openItems.length > 0}>Review &amp; Sign</button>
        </div>
      )}
    </Shell>
  );
}
