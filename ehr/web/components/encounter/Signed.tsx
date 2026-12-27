"use client";
// The signed record, read-only, exactly as the server holds it (re-read after Sign), with amendments.
import { useEffect, useState } from "react";
import { link } from "@/lib/api";
import { day } from "@/components/Shell";
import { askBeforeLeaving } from "@/lib/keys";
import { claimCodes, EXAM, isEmpty, MEASURED, toldSays } from "@/lib/encounter/model";
import { EYE } from "@/components/Shell";
import { SignedTreatments } from "@/components/Treatments";
import type { useEncounter } from "@/lib/encounter/useEncounter";
import { SignedGlasses } from "./Glasses";
import { dateWords } from "@/lib/time";
import { EyeB } from "./Header";
import "./signing.css";

export function SignedView({ w }: { w: ReturnType<typeof useEncounter> }) {
  const { enc } = w, f = enc.findings ?? {};
  const [amend, setAmend] = useState(""), [err, setErr] = useState(""), [saving, setSaving] = useState(false);
  // an amendment still being typed is not lost by a wrong press: leaving asks first
  useEffect(() => askBeforeLeaving(() => amend.trim() ? "Your amendment is not saved yet. Leave and lose it?" : ""), [amend]);
  const note = [...(enc.notes ?? [])].reverse().find((n: any) => n.kind === "signed");
  const c = note?.content, measured = new Set(MEASURED.map(([k]) => k));
  const val = (k: string, e: string) => isEmpty(f[`${k}_${e}`]) ? <span className="muted">{measured.has(k) ? "not recorded" : "not examined"}</span> : <>{f[`${k}_${e}`]}{k === "iop" && " mmHg"}{c?.unchanged?.[`${k}_${e}`] && <span className="muted small since">unchanged since {dateWords(c.unchanged[`${k}_${e}`])}</span>}</>;
  return (
    <section className="card" aria-label="Signed note" data-testid="signed-note">
      <h2>Signed note {note && <span className="muted">version {note.version} · {new Date(note.created_at).toLocaleString()}</span>}</h2>
      <table className="signedexam"><thead><tr><th scope="col"><span className="sr">Structure</span></th><th scope="col">Right · <EyeB eye="OD" /></th><th scope="col">Left · <EyeB eye="OS" /></th></tr></thead>
        <tbody>{[...MEASURED, ...EXAM].map(([k, label]) => (!isEmpty(f[`${k}_od`]) || !isEmpty(f[`${k}_os`])) && <tr key={k}><th scope="row">{label}</th><td>{val(k, "od")}</td><td>{val(k, "os")}</td></tr>)}</tbody></table>
      {f.eom && <p><b>Motility:</b> {f.eom}</p>}
      {f.test_results && <p data-testid="signed-tests"><b>Tests:</b> {f.test_results}</p>}
      {f.assessment_text && <p><b>Assessment:</b> {f.assessment_text}</p>}
      {f.plan_text && <p><b>Plan:</b> {f.plan_text}</p>}
      <SignedTreatments list={note?.content?.treatments} rows={enc.context?.treatments} encounterId={enc.encounter_id} />
      {note?.content?.medications?.map((m: any, i: number) => <div key={i} className="item">{m.refill ? "Refill" : "Rx"}: {m.name} {EYE(m.eye)} {m.sig}</div>)}
      {note?.content?.orders?.map((o: any, i: number) => <div key={i} className="item">Order: {o.title} {EYE(o.eye)}</div>)}
      <SignedGlasses w={w} />
      {c?.follow_up && <div className="item">Follow-up: {c.follow_up}</div>}
      {enc.letters?.map((l: any) => <div key={l.letter_id} className="item" data-testid="signed-letter">{l.corrects ? "Corrected letter" : "Letter"} to {l.label}{l.to_name ? ` (${l.to_name})` : ""}: {l.sent_on ? `${l.how} on ${day(l.sent_on)}` : l.ask ? `held, the front desk will ask you first. ${l.task_detail}` : l.task_status === "open" ? "with the front desk, not sent yet" : `not sent. ${l.resolution ?? ""}`} <a className="btn" href={link(`/letter?id=${l.letter_id}`)}>Open letter</a></div>)}
      {enc.papers?.map((p: any) => <div key={p.paper_id} className="item" data-testid="signed-paper">{p.corrects ? "Corrected: " : ""}{p.label}: {p.given_on ? `${p.how} on ${day(p.given_on)}` : p.ask ? "held, the front desk will ask you first" : p.task_status === "open" ? "with the front desk, not printed yet" : `not given. ${p.resolution ?? ""}`} <a className="btn" href={link(`/paper?id=${p.paper_id}`)}>Open paper</a></div>)}
      {c?.billing && <div className="item" data-testid="signed-codes">Codes: {[...claimCodes(c.billing), ...c.billing.icd10_codes.map((d: any) => d.code)].join(" · ")}</div>}
      {(enc.notes ?? []).filter((n: any) => n.kind === "amendment").map((n: any) => <div key={n.note_id} className="banner2 warn"><span><b>Amendment v{n.version}</b> {new Date(n.created_at).toLocaleString()}: {n.content.text}</span></div>)}
      {note?.transcript && <details><summary className="muted">Original dictation</summary><pre style={{ whiteSpace: "pre-wrap" }}>{note.transcript}</pre></details>}
      {!!note?.content?.told?.length && <p className="muted small" data-testid="signed-told">{toldSays(note.content.told, { findings: {}, orders: [], medications: [], ...note.content })}</p>}
      {w.provider && <div className="row" style={{ marginTop: 8 }}>
        <input style={{ flex: 1 }} value={amend} onChange={(e) => setAmend(e.target.value)} placeholder="Add an amendment (the signed version stays; the patient gets these words on paper)" aria-label="Amendment" />
        <button onClick={() => { setSaving(true); setErr(""); w.addAmendment(amend).then(() => setAmend("")).catch((x) => setErr(String(x.message ?? x))).finally(() => setSaving(false)); }} disabled={saving || !amend.trim()}>Add amendment</button></div>}
      {err && <p className="bad" role="alert">{err}</p>}
    </section>
  );
}
