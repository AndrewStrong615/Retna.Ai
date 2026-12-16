"use client";
// One imaging study, full size: the patient banner first (so the study is never mistaken for another patient's), every
// stored fact about the study (missing ones said as missing), and each image with its own eye, date and source.
// /imaging?id=<study_id> (query string, not a path segment, as the static demo build has no [id] routes).
import { useEffect, useRef, useState } from "react";
import { api, DEMO, errText, link, qs, role } from "@/lib/api";
import { Msg, Shell } from "@/components/Shell";
import { EyeTag, ImageTile, KINDS, ReadPill, studyDate, useLinks, when } from "@/components/Imaging";

export default function Viewer() {
  const [s, setS] = useState<any>(null);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [text, setText] = useState("");
  // A save refused because the images changed meanwhile: what changed, and whether the provider has re-reviewed the
  // images now shown. The typed text is never cleared by a refused save.
  const [changed, setChanged] = useState<any>(null);
  const [ack, setAck] = useState(false);
  const [reason, setReason] = useState("");
  const { urls, get } = useLinks();
  // Every load is numbered: an answer that is not the newest request's is dropped, so a slow old answer can never replace newer state.
  // Resolves true only when THIS request's answer was shown.
  const loadSeq = useRef(0), busy = useRef(false);
  const load = (): Promise<boolean> => {
    const mine = ++loadSeq.current;
    return api(`/imaging/${qs("id")}`).then((v) => { if (mine !== loadSeq.current) return false; setS(v); return true; })
      .catch((x) => { if (mine === loadSeq.current) setMsg({ text: errText(x), cls: "bad" }); return false; });
  };
  useEffect(() => {
    if (DEMO) { setMsg({ text: "Imaging needs the real server; it is not part of this browser demo.", cls: "warn" }); return; }
    load();
  }, []);
  useEffect(() => setAck(false), [s?.image_revision]);   // a new image set needs a new explicit re-review
  async function review(path: string, method: string, body: any, done: string) {
    // image_revision = the image set on screen; the server refuses the save if it is no longer the current one
    if (busy.current) return;   // one save at a time
    busy.current = true;
    try {
      await api(path, { method, body: { ...body, image_revision: s.image_revision } });
      setText(""); setReason(""); setChanged(null); setMsg(null);
      // "recorded" is shown only once the page shows what the server now holds (new read, history, image revision). If the refresh fails,
      // the save is still reported as stored, but the page says it is out of date instead of looking finished.
      const fresh = await load();
      setMsg(fresh ? { text: done, cls: "ok" } : { text: done.replace(/\.$/, "") + " on the server, but this page could not refresh. Reload before saving again.", cls: "warn" });
    } catch (x: any) {
      if (x?.detail?.code === "images_changed") { setChanged(x.detail); setMsg(null); await load(); }   // refresh the images, keep the text
      else { setMsg({ text: errText(x), cls: "bad" }); if (x?.status === 409) await load(); }
    } finally { busy.current = false; }
  }
  const saveRead = () => review(`/imaging/${s.study_id}`, "PUT", { interpretation: text.trim() }, "Read recorded.");
  const resolve = () => review(`/imaging/${s.study_id}/resolve-no-images`, "POST", { reason: reason.trim() }, "Study closed without a read.");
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
        : s.read_status === "resolved_no_images" ? <span key="r"><ReadPill s={s} /> {s.no_images_reason} ({s.reviewed_by_name ?? "provider"}, {when(s.reviewed_at)})</span>
          : <span className="chip warn">not read</span>],
  ];
  const signed = s.encounter_status === "signed" || s.encounter_status === "billed";
  const stored = s.instances.filter((i: any) => i.status === "stored").length;
  const open = role() === "provider" && !signed && (s.read_status === "none" || s.read_status === "outdated");
  const canRead = open && stored > 0;
  // every image of a study that was read has been removed: the old read cannot be re-reviewed, so the provider closes
  // the study without a read, giving the reason (kept with the earlier reads and the removal reasons)
  const canResolve = open && s.read_status === "outdated" && !s.instances.some((i: any) => i.status === "stored" || i.status === "uploading");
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
          {changed && <div className="card inset" role="alert">
            <p className="bad"><b>{changed.message}</b></p>
            <ul>{changed.changes.map((c: any) => <li key={c.revision}>Image {c.change} ({when(c.changed_at)})</li>)}</ul>
            <p className="muted">The images on the right are now the current set.</p></div>}
          {canRead && <div><h3>{s.read_status === "outdated" ? "Re-review: record a new read" : "Record the read"}</h3>
            <p className="muted">Covers the {stored} image(s) shown now. A recorded read cannot be edited; the same words may be recorded again for a new image set.</p>
            <textarea value={text} onChange={(e) => setText(e.target.value)} maxLength={2000} rows={3} aria-label="Read" />
            {changed && <label className="row"><input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} /> I have reviewed the images as they are now</label>}
            <button className="primary" onClick={saveRead} disabled={!text.trim() || (changed && !ack)}>Save read</button></div>}
          {canResolve && <div><h3>No images left: close without a read</h3>
            <p className="muted">Every image this study was read on has been removed. The earlier read and the removal reasons stay in the record; no new read is made up. Give the reason (5 to 500 characters).</p>
            <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} aria-label="Reason for closing without a read" />
            <button className="primary" onClick={resolve} disabled={reason.trim().length < 5}>Close study without a read</button></div>}
          {s.reads?.length > 0 && <details open={s.read_status === "outdated"}><summary className="muted">Read history ({s.reads.length})</summary>
            <ol>{s.reads.map((r: any) => <li key={r.read_id}>{r.kind === "no_images" ? `Closed without a read: ${r.reason}` : r.interpretation} <span className="src">({r.reviewed_by_name ?? "provider"}, {when(r.reviewed_at)}; image set {r.image_revision}, {r.instance_ids ? `${r.instance_ids.length} image(s)` : "images not recorded (before this version)"})</span></li>)}</ol></details>}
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
