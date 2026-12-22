"use client";
// The signed record, read-only, exactly as the server holds it (re-read after Sign), with amendments.
import { useEffect, useState } from "react";
import { leaveAgreed } from "@/lib/keys";
import { claimCodes, EXAM, isEmpty, MEASURED } from "@/lib/encounter/model";
import { EYE } from "@/components/Shell";
import { SignedTreatments } from "@/components/Treatments";
import type { useEncounter } from "@/lib/encounter/useEncounter";
import { EyeB } from "./Header";
import "./signing.css";

export function SignedView({ w }: { w: ReturnType<typeof useEncounter> }) {
  const { enc } = w, f = enc.findings ?? {};
  const [amend, setAmend] = useState(""), [err, setErr] = useState("");
  // an amendment still being typed is not lost by a wrong press: the browser asks first
  useEffect(() => { if (!amend.trim()) return; const f = (e: BeforeUnloadEvent) => { if (!leaveAgreed()) e.preventDefault(); }; addEventListener("beforeunload", f); return () => removeEventListener("beforeunload", f); }, [amend]);
  const note = [...(enc.notes ?? [])].reverse().find((n: any) => n.kind === "signed");
  const c = note?.content, measured = new Set(MEASURED.map(([k]) => k));
  const val = (k: string, e: string) => isEmpty(f[`${k}_${e}`]) ? <span className="muted">{measured.has(k) ? "not recorded" : "not examined"}</span> : <>{f[`${k}_${e}`]}{k === "iop" && " mmHg"}</>;
  return (
    <section className="card" aria-label="Signed note" data-testid="signed-note">
      <h2>Signed note {note && <span className="muted">version {note.version} · {new Date(note.created_at).toLocaleString()}</span>}</h2>
      <table className="signedexam"><thead><tr><th scope="col"><span className="sr">Structure</span></th><th scope="col">Right · <EyeB eye="OD" /></th><th scope="col">Left · <EyeB eye="OS" /></th></tr></thead>
        <tbody>{[...MEASURED, ...EXAM].map(([k, label]) => (!isEmpty(f[`${k}_od`]) || !isEmpty(f[`${k}_os`])) && <tr key={k}><th scope="row">{label}</th><td>{val(k, "od")}</td><td>{val(k, "os")}</td></tr>)}</tbody></table>
      {f.eom && <p><b>Motility:</b> {f.eom}</p>}
      {f.assessment_text && <p><b>Assessment:</b> {f.assessment_text}</p>}
      {f.plan_text && <p><b>Plan:</b> {f.plan_text}</p>}
      <SignedTreatments list={note?.content?.treatments} rows={enc.context?.treatments} encounterId={enc.encounter_id} />
      {note?.content?.medications?.map((m: any, i: number) => <div key={i} className="item">Rx: {m.name} {EYE(m.eye)} {m.sig}</div>)}
      {note?.content?.orders?.map((o: any, i: number) => <div key={i} className="item">Order: {o.title} {EYE(o.eye)}</div>)}
      {c?.follow_up && <div className="item">Follow-up: {c.follow_up}</div>}
      {c?.billing && <div className="item" data-testid="signed-codes">Codes: {[...claimCodes(c.billing), ...c.billing.icd10_codes.map((d: any) => d.code)].join(" · ")}</div>}
      {(enc.notes ?? []).filter((n: any) => n.kind === "amendment").map((n: any) => <div key={n.note_id} className="banner2 warn"><span><b>Amendment v{n.version}</b> {new Date(n.created_at).toLocaleString()}: {n.content.text}</span></div>)}
      {note?.transcript && <details><summary className="muted">Original dictation</summary><pre style={{ whiteSpace: "pre-wrap" }}>{note.transcript}</pre></details>}
      {w.provider && <div className="row" style={{ marginTop: 8 }}>
        <input style={{ flex: 1 }} value={amend} onChange={(e) => setAmend(e.target.value)} placeholder="Add an amendment (the signed version stays as it is)" aria-label="Amendment" />
        <button onClick={() => w.addAmendment(amend).then(() => setAmend("")).catch((x) => setErr(String(x.message ?? x)))} disabled={!amend.trim()}>Add amendment</button></div>}
      {err && <p className="bad" role="alert">{err}</p>}
    </section>
  );
}
