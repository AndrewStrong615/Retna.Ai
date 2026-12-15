"use client";
// Right column, bottom: this patient's imaging from the Imaging Center (PR 72), through the same signed, audited image
// links as the full viewer. Eyes are explicit; dates are the study's own (device time is marked as such); undated studies
// say so. Side-by-side puts images next to each other and nothing more: no automated comparison or reading.
import { useEffect, useRef, useState } from "react";
import { DEMO, errText, link } from "@/lib/api";
import { getImaging } from "@/lib/encounter/adapter";
import { Modal } from "./Modal";
import { EyeTag, ImageTile, KINDS, ReadPill, studyDate, studyKey, useLinks } from "@/components/Imaging";

export function EncounterImaging({ patientId, encounterId }: { patientId: string; encounterId: string }) {
  const [d, setD] = useState<any>(null);
  const [err, setErr] = useState("");
  const [cmp, setCmp] = useState<any[] | null>(null);
  const [show, setShow] = useState<Record<string, boolean>>({});
  const { urls, get } = useLinks();
  const seq = useRef(0);
  useEffect(() => {
    if (DEMO) return;
    const mine = ++seq.current; setD(null); setErr("");
    getImaging(patientId).then((x) => { if (mine === seq.current && x.patient?.patient_id === patientId) setD(x); else if (mine === seq.current) setErr("Imaging answered for a different patient and was not shown."); })
      .catch((x) => mine === seq.current && setErr(errText(x)));
    return () => { seq.current++; };
  }, [patientId]);
  if (DEMO) return <section className="card"><h2>Imaging</h2><p className="muted">Imaging needs the real server; it is not part of the browser demo.</p></section>;
  const studies: any[] = (d?.studies ?? []).filter((s: any) => s.status !== "removed" && s.status !== "no_images");
  const imgs = (s: any) => s.instances.filter((i: any) => i.status === "stored");
  // The most recent earlier study of the same kind and eye that has images, for "Compare with prior".
  const priorOf = (s: any) => studies.filter((o) => o.study_id !== s.study_id && o.kind === s.kind && o.eye === s.eye && imgs(o).length && new Date(studyKey(o)) < new Date(studyKey(s)))
    .sort((a, b) => +new Date(studyKey(b)) - +new Date(studyKey(a)))[0];
  const compare = (s: any, p: any) => setCmp([{ s: p, i: imgs(p)[0] }, { s, i: imgs(s)[0] }]);
  return (
    <section className="card" aria-label="Imaging" data-testid="imaging">
      <h2>Imaging</h2>
      {err && <p className="bad" role="alert">{err}</p>}
      {!d && !err && <p className="muted">Loading…</p>}
      {d && studies.length === 0 && <p className="muted" data-testid="no-imaging">No imaging studies on file for this patient.</p>}
      {studies.map((s, idx) => { const p = imgs(s).length ? priorOf(s) : null; const here = s.encounter_id === encounterId;
        return (
          <div key={s.study_id} className="study2" data-testid="study">
            <div className="row between" style={{ gap: 6 }}><div><EyeTag eye={s.eye} big /> <b>{KINDS[s.kind] ?? s.kind}</b> <span className={"pill" + (here ? " ok" : "")}>{here ? "This visit" : "Previous"}</span>
              <div className="studydate">{studyDate(s)}</div></div><ReadPill s={s} /></div>
            <div className="row" style={{ gap: 4 }}>
              {imgs(s).length > 0 && <button className="link" onClick={() => setShow({ ...show, [s.study_id]: !(show[s.study_id] ?? idx < 2) })}>{(show[s.study_id] ?? idx < 2) ? "Hide" : "Show"} image{imgs(s).length > 1 ? "s" : ""}</button>}
              {imgs(s).length === 0 && <span className="muted" data-testid="no-image-state">{s.instances.some((i: any) => i.status === "uploading") ? "Upload in progress: not viewable yet." : s.instances.some((i: any) => i.status === "failed") ? "Image unavailable (upload failed)." : "No stored images."}</span>}
              {p && <button className="link" onClick={() => compare(s, p)} data-testid="compare">Compare with prior</button>}
              <a href={link(`/imaging?id=${s.study_id}`)} target="_blank" rel="noreferrer">Open viewer</a>
            </div>
            {(show[s.study_id] ?? idx < 2) && <div className="tiles2">{imgs(s).map((i: any) => <ImageTile key={i.instance_id} i={i} urls={urls} get={get} />)}</div>}
          </div>); })}
      {cmp && (
        <Modal label="Side-by-side imaging" onClose={() => setCmp(null)} testId="compare-dialog">
          <div className="row between"><b>{d.patient.last_name}, {d.patient.first_name} · DOB {d.patient.dob}</b><button onClick={() => setCmp(null)} data-autofocus>Close</button></div>
          <p className="muted">Shown side by side only. There is no automated comparison or interpretation.</p>
          <div className="cmp">{cmp.map(({ s, i }) => (
            <div key={i.instance_id}><div className="cmphead"><EyeTag eye={s.eye} big /> <b>{studyDate(s)}</b> · {KINDS[s.kind]} {s.encounter_id === encounterId ? <span className="pill ok">this visit</span> : <span className="pill">prior</span>}</div>
              <ImageTile i={i} urls={urls} get={get} big /></div>))}</div>
        </Modal>)}
    </section>
  );
}
