"use client";
// The signed record, read-only, exactly as the server holds it (re-read after Sign), with amendments.
import { useState } from "react";
import { EXAM, MEASURED } from "@/lib/encounter/model";
import { EYE } from "@/components/Shell";
import { SignedTreatments } from "@/components/Treatments";
import type { useEncounter } from "@/lib/encounter/useEncounter";

export function SignedView({ w }: { w: ReturnType<typeof useEncounter> }) {
  const { enc } = w, f = enc.findings ?? {};
  const [amend, setAmend] = useState(""), [err, setErr] = useState("");
  const note = [...(enc.notes ?? [])].reverse().find((n: any) => n.kind === "signed");
  return (
    <section className="card" aria-label="Signed note" data-testid="signed-note">
      <h2>Signed note {note && <span className="muted">version {note.version} · {new Date(note.created_at).toLocaleString()}</span>}</h2>
      <table><tbody>{[...MEASURED, ...EXAM].map(([k, label]) => ((f[`${k}_od`] ?? "") !== "" || (f[`${k}_os`] ?? "") !== "") && <tr key={k}><td>{label}</td><td>{f[`${k}_od`] ?? ""}</td><td>{f[`${k}_os`] ?? ""}</td></tr>)}</tbody></table>
      {f.assessment_text && <p><b>Assessment:</b> {f.assessment_text}</p>}
      {f.plan_text && <p><b>Plan:</b> {f.plan_text}</p>}
      <SignedTreatments list={note?.content?.treatments} rows={enc.context?.treatments} encounterId={enc.encounter_id} />
      {note?.content?.medications?.map((m: any, i: number) => <div key={i} className="item">Rx: {m.name} {EYE(m.eye)} {m.sig}</div>)}
      {note?.content?.orders?.map((o: any, i: number) => <div key={i} className="item">Order: {o.title}</div>)}
      {(enc.notes ?? []).filter((n: any) => n.kind === "amendment").map((n: any) => <div key={n.note_id} className="banner2 warn"><span><b>Amendment v{n.version}</b> {new Date(n.created_at).toLocaleString()}: {n.content.text}</span></div>)}
      {note?.transcript && <details><summary className="muted">Original dictation</summary><pre style={{ whiteSpace: "pre-wrap" }}>{note.transcript}</pre></details>}
      {w.provider && <div className="row" style={{ marginTop: 8 }}>
        <input style={{ flex: 1 }} value={amend} onChange={(e) => setAmend(e.target.value)} placeholder="Add an amendment (the signed version stays as it is)" aria-label="Amendment" />
        <button onClick={() => w.addAmendment(amend).then(() => setAmend("")).catch((x) => setErr(String(x.message ?? x)))} disabled={!amend.trim()}>Add amendment</button></div>}
      {err && <p className="bad" role="alert">{err}</p>}
    </section>
  );
}
