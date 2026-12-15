"use client";
// One imaging study, full size: the patient banner first (so the study is never mistaken for another patient's), every
// stored fact about the study (missing ones said as missing), and each image with its own eye, date and source.
// /imaging?id=<study_id> (query string, not a path segment, as the static demo build has no [id] routes).
import { useEffect, useState } from "react";
import { api, DEMO, errText, link, qs, role } from "@/lib/api";
import { Msg, Shell } from "@/components/Shell";
import { EyeTag, ImageTile, KINDS, ReadPill, studyDate, useLinks, when } from "@/components/Imaging";

export default function Viewer() {
  const [s, setS] = useState<any>(null);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [text, setText] = useState("");
  const { urls, get } = useLinks();
  const load = () => api(`/imaging/${qs("id")}`).then(setS).catch((x) => setMsg({ text: errText(x), cls: "bad" }));
  useEffect(() => {
    if (DEMO) { setMsg({ text: "Imaging needs the real server; it is not part of this browser demo.", cls: "warn" }); return; }
    load();
  }, []);
  async function saveRead() {
    try { await api(`/imaging/${s.study_id}`, { method: "PUT", body: { interpretation: text.trim() } }); setText(""); setMsg({ text: "Read recorded.", cls: "ok" }); load(); }
    catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
  }
  if (!s) return <Shell><Msg m={msg} />{!msg && <p className="muted">Loading...</p>}</Shell>;
  const p = s.patient;
  const nr = (v: any) => (v === null || v === undefined || v === "" ? <span className="muted">not recorded</span> : v);
  const rows: [string, any][] = [
    ["Study date", studyDate(s)], ["Type", KINDS[s.kind] ?? s.kind], ["Modality", nr(s.modality)], ["Study eye", <EyeTag key="e" eye={s.eye} />],
    ["Visit", s.encounter_id ? <a href={link(`/visit?id=${s.encounter_id}`)}>{s.date_of_service} ({s.encounter_status})</a> : "none (filed under the patient)"],
    ["Accession", nr(s.accession_number)], ["Study Instance UID", nr(s.study_instance_uid)], ["Body part", nr(s.body_part)],
    ["Ordering provider", nr(s.ordering_provider)], ["Performing organization", nr(s.performing_organization)], ["Device", nr(s.source_device)],
    ["Description", nr(s.description)], ["Filed by", `${s.created_by_name ?? "unknown"} · ${when(s.created_at)} (${s.provenance?.created_via ?? "unknown"})`],
    ["Read", s.read_status === "current" ? `${s.interpretation} (${s.reviewed_by_name ?? "provider"}, ${when(s.reviewed_at)})`
      : s.read_status === "outdated" ? <span key="r"><ReadPill s={s} /> {s.read_outdated_reason} ({when(s.read_outdated_at)}). The last read is in the history below and is not current.</span>
        : <span className="chip warn">not read</span>],
  ];
  const signed = s.encounter_status === "signed" || s.encounter_status === "billed";
  const canRead = role() === "provider" && s.read_status !== "current" && !signed && s.instances.some((i: any) => i.status === "stored");
  return (
    <Shell wide>
      <div className="card banner">
        <h1 style={{ margin: 0 }}>{p.last_name}, {p.first_name}</h1>
        <span className="muted">DOB {p.dob} · ID {String(p.patient_id).slice(0, 8)} · <a href={link(`/patient?id=${p.patient_id}`)}>Chart</a></span>
        <div className="row" style={{ marginTop: 8 }}><EyeTag eye={s.eye} big /> <b>{KINDS[s.kind]}</b> · {studyDate(s)}</div>
      </div>
      <Msg m={msg} />
      {!s.storage.production_ready && <p className="chip warn">Development image storage ({s.storage.backend}): not for real patients</p>}
      <div className="split">
        <aside className="card"><table><tbody>{rows.map(([k, v]) => <tr key={k}><td className="muted">{k}</td><td>{v}</td></tr>)}</tbody></table>
          {canRead && <div><h3>{s.read_status === "outdated" ? "Re-review: record a new read" : "Record the read"}</h3>
            <p className="muted">Covers the {s.instances.filter((i: any) => i.status === "stored").length} image(s) stored now. A recorded read cannot be edited.</p>
            <textarea value={text} onChange={(e) => setText(e.target.value)} maxLength={2000} rows={3} aria-label="Read" />
            <button className="primary" onClick={saveRead} disabled={!text.trim()}>Save read</button></div>}
          {s.reads?.length > 0 && <details open={s.read_status === "outdated"}><summary className="muted">Read history ({s.reads.length})</summary>
            <ol>{s.reads.map((r: any) => <li key={r.read_id}>{r.interpretation} <span className="src">({r.reviewed_by_name ?? "provider"}, {when(r.reviewed_at)}; {r.instance_ids ? `${r.instance_ids.length} image(s)` : "images not recorded (before this version)"})</span></li>)}</ol></details>}
        </aside>
        <div className="card">
          <h2>Images</h2>
          {s.instances.length === 0 && <p className="muted">No images in this study yet.</p>}
          <div className="tiles big">{s.instances.map((i: any) => (
            <div key={i.instance_id}>
              <ImageTile i={i} urls={urls} get={get} big />
              {i.format === "dicom" && <details><summary className="muted">File metadata</summary>
                <table><tbody>{Object.entries(i.metadata).filter(([k]) => k !== "missing").map(([k, v]) => <tr key={k}><td className="muted">{k}</td><td>{v === null ? <span className="muted">not in the file</span> : String(v)}</td></tr>)}</tbody></table>
                {i.metadata.missing?.length > 0 && <p className="warn">Not in the file: {i.metadata.missing.join(", ")}</p>}</details>}
              <div className="src">Uploaded by {i.created_by_name} · {when(i.created_at)} · {(i.size_bytes / 1024).toFixed(0)} KB · sha256 {i.sha256.slice(0, 12)}...</div>
            </div>))}</div>
        </div>
      </div>
    </Shell>);
}
