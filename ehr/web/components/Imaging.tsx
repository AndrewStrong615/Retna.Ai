"use client";
// Imaging Center (Phase 2A): a patient's studies, newest first, with their images, upload, and side-by-side review.
// Used on the chart (full) and on the visit screen (compact, this visit's studies first). Everything comes from the
// server (GET /patients/{id}/imaging); images load through short-lived signed links (POST .../links), so each view is
// authorized and audited by the server. Nothing here interprets an image: "not read" stays until a provider reads it.
import { useEffect, useState } from "react";
import { api, DEMO, errText, link, role } from "@/lib/api";
import { useReturn } from "@/lib/useReturn";
import { Msg } from "@/components/Shell";
import { CLOSED } from "@/components/CancelVisit";
import { TryAgain } from "@/components/TryAgain";

export const KINDS: Record<string, string> = { fundus_photo: "Fundus photo", oct_macula: "OCT macula", oct_nerve: "OCT nerve", visual_field: "Visual field", outside_report: "Outside report" };
const EYE_WORDS: Record<string, string> = { OD: "OD · right eye", OS: "OS · left eye", OU: "OU · both eyes", unknown: "Eye unknown", NA: "Eye n/a" };
const SOURCE: Record<string, string> = { file: "from the file", uploader: "stated at upload", none: "not in the file" };
const STATUS: Record<string, [string, string]> = { available: ["available", "ok"], processing: ["processing", "warn"], failed: ["upload failed", "bad"], removed: ["images removed", ""], no_images: ["no images yet", ""] };

// Big, unmistakable eye label. Unknown is shown as a warning, never as a blank.
export const EyeTag = ({ eye, big }: { eye: string; big?: boolean }) => (
  <span className={"eyetag " + (eye === "OD" || eye === "OS" || eye === "OU" ? eye.toLowerCase() : "unk") + (big ? " big" : "")}>{EYE_WORDS[eye] ?? eye}</span>);

export const when = (s?: string | null) => (s ? new Date(s).toLocaleString([], { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : null);
// A time from a DICOM file has no time zone: shown as written, marked "device time", never converted.
export const deviceTime = (s?: string | null) => (s ? `${String(s).slice(0, 16).replace("T", " ")} (device time)` : null);
export const studyDate = (s: any) => when(s.study_at) ?? deviceTime(s.study_local) ?? <span className="chip warn">study date not recorded</span>;
export const studyKey = (s: any) => String(s.study_at ?? (s.study_local ? s.study_local + "Z" : null) ?? s.created_at);

// One signed link per image part, fetched when the image is shown (links last ~2 minutes; an expired one is refetched).
export function useLinks() {
  const [urls, setUrls] = useState<Record<string, any>>({});
  const get = async (iid: string) => {
    try { const l = await api(`/imaging/instances/${iid}/links`, { method: "POST" }); setUrls((u) => ({ ...u, [iid]: l })); }
    catch (x) { setUrls((u) => ({ ...u, [iid]: { error: errText(x) } })); }
  };
  return { urls, get };
}

// A PDF is only seen by opening it, maybe minutes after the page loaded: a fresh link each time (they last ~2 minutes).
async function openPdf(iid: string) {
  const w = window.open("", "_blank");   // before the wait, or the browser blocks it as a pop-up
  try { const l = await api(`/imaging/instances/${iid}/links`, { method: "POST" }); if (w) w.location.href = "/api" + l.original_url; else alert("The browser blocked the new tab. Allow pop-ups for this site, then open the PDF again."); }
  catch (x) { w?.close(); alert(errText(x)); }
}

const FIELD: Record<string, string> = { family_name: "family name", given_name: "given name", birth_date: "birth date" };
const fieldList = (xs?: string[]) => (xs ?? []).map((x) => FIELD[x] ?? x).join(", ");

// lean: the picture and its warnings, without the file facts (they are in the viewer). onShown: the picture itself is on the screen.
export function ImageTile({ i, urls, get, big, lean, onShown }: { i: any; urls: Record<string, any>; get: (iid: string) => unknown; big?: boolean; lean?: boolean; onShown?: (ok: boolean) => void }) {
  const l = urls[i.instance_id];
  const [tries, setTries] = useState(0);   // a link lasts ~2 minutes, so a failed picture asks for a new one, twice; then it says so instead of trying for ever
  const failed = l?.error || tries > 2;
  const again = async () => { if (tries < 2) await get(i.instance_id); setTries(tries < 2 ? tries + 1 : 3); };      // key={tries}: a new link may read the same as the old one, and is still tried
  useEffect(() => { if (failed) onShown?.(false); }, [!!failed]);
  useEffect(() => { if (!l && (i.status === "stored" || i.status === "replaced")) get(i.instance_id); }, [i.instance_id]);
  const fileGone = i.file_deletion === "done" ? "file deleted from storage" : i.file_deletion === "pending" ? "file deletion from storage pending (retried automatically)" : null;
  if (i.status === "deleted") return <div className="tile gone">Removed {when(i.removed_at)}: {i.removed_reason}{fileGone && <div className={i.file_deletion === "pending" ? "src warn" : "src"}>{fileGone}</div>}</div>;
  if (i.status === "withdrawn") return <div className="tile gone">Withdrawn {when(i.removed_at)}: {i.removed_reason}<div className="src">Filed in error on a signed visit. Nobody can open it; the file is kept with the visit.</div></div>;
  if (i.status === "failed") return <div className="tile gone bad">Upload failed: {i.failure}{i.file_deletion === "pending" && <div className="src warn">{fileGone}</div>}</div>;
  if (i.status === "uploading") return <div className="tile gone warn">Uploading...</div>;
  return (
    <figure className={"tile" + (big ? " big" : "")}>
      {failed ? <p className="bad">{l?.error ?? "This picture could not be loaded."} <button className="link" onClick={() => { setTries(0); get(i.instance_id); }}>Try again</button></p>
        : l?.view_url ? <img src={"/api" + l.view_url} alt={`${i.laterality} image`} key={tries} onLoad={() => onShown?.(true)} onError={again} />
          : l ? <p className="muted">No preview{i.preview_note ? `: ${i.preview_note}` : ""}.</p> : <p className="muted">Loading...</p>}
      <figcaption>
        {!lean && <><EyeTag eye={i.laterality} /> <span className="src">{SOURCE[i.laterality_source]}</span></>}
        {i.status === "replaced" && <span className="chip warn">replaced</span>}
        {i.identity_check === "mismatch_confirmed" && <span className="chip bad" title={`The file's ${fieldList([...(i.identity_detail?.conflict ?? []), ...(i.identity_detail?.uncertain ?? [])])} did not exactly match this chart; the uploader confirmed it is this patient${i.identity_detail?.confirmation?.reason ? `: "${i.identity_detail.confirmation.reason}"` : ""}`}>identity mismatch: confirmed by uploader</span>}
        {i.identity_check === "incomplete" && <span className="chip warn" title={`Agreed: ${fieldList(i.identity_detail?.agree) || "nothing"}. Not in the file: ${fieldList(i.identity_detail?.missing)}`}>identity partly checked ({fieldList(i.identity_detail?.missing)} not in file)</span>}
        {i.identity_check === "not_in_file" && <span className="chip warn" title="The file has no patient name or birth date to compare">identity not in file</span>}
        {lean && i.preview_note && l?.view_url && <span className="chip warn">{i.preview_note}</span>}
        {!lean && <div className="src">{i.format.toUpperCase()}{i.metadata?.Modality ? ` · ${i.metadata.Modality}` : ""} · acquired {deviceTime(i.acquired_local) ?? "not in the file"}{i.preview_note && l?.view_url ? ` · ${i.preview_note}` : ""}</div>}
        {i.format === "pdf" ? <button className="link" onClick={() => void openPdf(i.instance_id)}>Open the PDF</button> : !lean && l?.original_url && <a className="btn" href={"/api" + l.original_url} target="_blank" rel="noreferrer">{i.format === "dicom" ? "Download DICOM" : "Open original"}</a>}
      </figcaption>
    </figure>);
}

export function ImagingPanel({ pid, encounterId, canUpload, canRemove, compact, changed, onForm, visitDay }: { pid: string; encounterId?: string; visitDay?: string; changed?: () => void; onForm?: (open: boolean) => void; canUpload: boolean; canRemove?: boolean; compact?: boolean }) {
  const [d, setD] = useState<any>(null);
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [pick, setPick] = useState<string[]>([]);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [lost, setLost] = useState("");   // why it could not be loaded
  const [form, setForm] = useState<any>(null);
  const { urls, get } = useLinks();
  const load = () => api(`/patients/${pid}/imaging`).then((x) => { setD(x); setLost(""); return true; }).catch((x) => { setLost(errText(x)); return false; });
  useEffect(() => { if (pid && !DEMO) load(); }, [pid]);
  useReturn(() => { if (pid && !DEMO && d) load(); });   // scans may have been read or added in another tab
  useEffect(() => onForm?.(!!form), [!!form]);   // an upload not finished

  if (DEMO) return <><h3>Imaging</h3><p className="muted">Imaging needs the real server (image storage); it is not part of this browser demo.</p></>;
  const again = <TryAgain what={d ? "The images below may be out of date." : "The images could not be loaded."} err={lost} again={load} />;
  if (!d) return <><h3>Imaging</h3>{!lost && <p className="muted">Loading...</p>}{again}</>;

  const all = d.studies.flatMap((s: any) => s.instances.map((i: any) => ({ ...i, study: s })));
  const picked = pick.map((id) => all.find((x: any) => x.instance_id === id)).filter(Boolean);
  const toggle = (id: string) => setPick((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]));
  // On the visit screen: this visit's studies first, then the rest newest first (the server's order).
  const studies = encounterId ? [...d.studies.filter((s: any) => s.encounter_id === encounterId), ...d.studies.filter((s: any) => s.encounter_id !== encounterId)] : d.studies;

  async function remove(iid: string, signed: boolean) {
    const reason = prompt(signed ? "This visit is signed. Withdrawing hides the image from everyone for good; the file and your reason are kept, and the signed note does not change. Why is it being withdrawn? (e.g. wrong patient, wrong eye)" : "Why is this image being removed? (e.g. wrong patient, wrong eye, unusable). It stays in the history.");
    if (!reason) return;
    try {
      const r = await api(`/imaging/instances/${iid}/remove`, { body: { reason } });
      changed?.();   // the page around this panel shows reads too
      const fresh = await load();   // first the list without the picture, then the message that it is gone
      setMsg(fresh ? { text: r.message, cls: r.file_deletion === "pending" ? "warn" : "ok" } : { text: `${r.message} This page could not refresh.`, cls: "warn" });
    }
    catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
  }

  const unread = encounterId && role() === "provider" ? d.studies.filter((s: any) => s.encounter_id === encounterId && s.read_status === "none" && s.status === "available").length : 0;
  return (
    <div className="imaging">
      <div className="row between">
        <h3 style={{ margin: 0 }}>Imaging {encounterId ? "· this visit and prior" : ""}</h3>
        {canUpload && <button onClick={() => setForm(form ? null : { study: "", kind: "", eye: "", encounter: encounterId ? "yes" : "" })}>{form ? "Cancel upload" : "Add images"}</button>}
      </div>
      {!d.storage.production_ready && <p className="chip warn">Development image storage ({d.storage.backend}): not for real patients</p>}
      <Msg m={msg} />{again}
      {unread > 0 && <p className="callout"><a className="btn" href={link(`/imaging?visit=${encounterId}`)} target="_blank" rel="noreferrer">Read {unread === 1 ? "today's scan" : `today's ${unread} scans`} beside the last one</a></p>}
      {form && <Upload pid={pid} encounterId={encounterId} visitDay={visitDay} studies={d.studies} form={form} setForm={setForm} look={load}
        done={(text) => { setForm(null); setMsg({ text, cls: "ok" }); load(); }} />}
      {studies.length === 0 && <p className="muted">No imaging studies for this patient.</p>}
      {studies.map((s: any) => {
        const live = s.instances.filter((i: any) => !["deleted", "replaced", "withdrawn"].includes(i.status));
        const signed = ["signed", "billed"].includes(s.encounter_status), canWithdraw = signed && role() === "provider";
        const [st, cls] = STATUS[s.status];
        return (
          <div key={s.study_id} className={"study" + (s.encounter_id && s.encounter_id === encounterId ? " current" : "")}>
            <div className="row between">
              <div>
                <EyeTag eye={s.eye} big /> <b>{KINDS[s.kind] ?? s.kind}</b> {s.modality && <span className="src">{s.modality}</span>}
                <div className="studydate">{studyDate(s)}</div>
              </div>
              <div className="row" style={{ gap: 4 }}>
                {s.encounter_id && s.encounter_id === encounterId ? <span className="pill ok">this visit</span>
                  : s.encounter_id ? <a className="pill" href={link(`/visit?id=${s.encounter_id}`)}>visit {s.date_of_service}</a> : <span className="pill">no visit</span>}
                <span className={"pill " + cls}>{st}</span>
                <ReadPill s={s} />
              </div>
            </div>
            {!compact && <div className="src">{[s.accession_number && `Accession ${s.accession_number}`, s.source_device, s.performing_organization, s.ordering_provider && `ordered by ${s.ordering_provider}`, s.description].filter(Boolean).join(" · ")}</div>}
            <div className="row" style={{ gap: 6, marginTop: 6 }}>
              {s.instances.length > 0 && <button className="link" onClick={() => setOpen({ ...open, [s.study_id]: !open[s.study_id] })}>{open[s.study_id] ? "Hide" : "Show"} images ({live.length}{live.length < s.instances.length ? `, ${s.instances.length - live.length} removed or replaced` : ""})</button>}
              <a className="btn" href={link(`/imaging?id=${s.study_id}`)}>Open viewer</a>
            </div>
            {open[s.study_id] && <div className="tiles">
              {s.instances.filter((i: any) => i.status !== "replaced" || !compact).map((i: any) => (
                <div key={i.instance_id}>
                  <ImageTile i={i} urls={urls} get={get} />
                  {(i.status === "stored" || i.status === "replaced") && <div className="row" style={{ gap: 4 }}>
                    {i.status === "stored" && <label className="row" style={{ gap: 4 }}><input type="checkbox" checked={pick.includes(i.instance_id)} onChange={() => toggle(i.instance_id)} /> Compare</label>}
                    {canRemove && !CLOSED.includes(s.encounter_status) && <button className="link" onClick={() => remove(i.instance_id, false)}>Remove</button>}
                    {canRemove && canWithdraw && <button className="link" onClick={() => remove(i.instance_id, true)}>Withdraw: filed in error</button>}
                  </div>}
                </div>))}
            </div>}
          </div>);
      })}
      {/* One image ticked: a small bar, so the page (and the next Compare box) stays usable. */}
      {picked.length === 1 && (
        <div className="cmpbar" role="status">
          <span>1 image picked. Tick one more to see them side by side.</span>
          <button className="link" onClick={() => setPick([])}>Clear</button>
        </div>)}
      {picked.length > 1 && (
        <div className="compare" role="dialog" aria-label="Side-by-side review">
          <div className="row between"><b>Side by side: {d.patient.last_name}, {d.patient.first_name} · DOB {d.patient.dob}</b>
            <button onClick={() => setPick([])}>Close</button></div>
          <p className="muted">Shown side by side only. There is no automated comparison or interpretation.</p>
          <div className="cmp">
            {[...picked].sort((a: any, b: any) => new Date(studyKey(a.study)).getTime() - new Date(studyKey(b.study)).getTime()).map((i: any) => (
              <div key={i.instance_id}>
                <div className="cmphead"><EyeTag eye={i.laterality} big /> <b>{studyDate(i.study)}</b> · {KINDS[i.study.kind]}
                  {i.study.encounter_id === encounterId && encounterId ? <span className="pill ok">this visit</span> : <span className="pill">prior</span>}</div>
                <ImageTile i={i} urls={urls} get={get} big />
              </div>))}
          </div>
        </div>)}
    </div>);
}

// A read is shown as current only while it covers the images stored now. If they changed after it, the read is
// out of date (kept in the history, never shown as the current read) and a provider must re-review.
export const ReadPill = ({ s }: { s: any }) => s.read_status === "current" ? <span className="pill" title={s.interpretation}>read by {s.reviewed_by_name ?? "provider"}{s.read_after_signing && ` after signing, ${when(s.reviewed_at)}`}</span>
  : s.read_status === "outdated" ? <span className="pill bad" title={`${s.read_outdated_reason}. The earlier read is kept in the history.`}>read out of date: re-review needed</span>
    : s.read_status === "resolved_no_images" ? <span className="pill" title={s.no_images_reason}>no images left: closed without a read</span>
      : s.status === "removed" ? <span className="pill">no images left, never read</span> : <span className="pill warn">not read</span>;

function ctypeOf(f: File) {
  if (f.type === "image/jpeg" || f.type === "image/png" || f.type === "application/dicom" || f.type === "application/pdf") return f.type;
  return /\.(dcm|dicom)$/i.test(f.name) || !f.type ? "application/dicom" : f.type;   // the server checks the bytes
}

function Upload({ pid, encounterId, visitDay, studies, form, setForm, done, look }: { pid: string; encounterId?: string; visitDay?: string; studies: any[]; form: any; setForm: (f: any) => void; done: (t: string) => void; look: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<any>(null);
  const [reason, setReason] = useState("");
  // What an identity confirmation applies to. The server binds it to the file's checksum, patient, study, user and
  // finding; here, any change of file, study, eye or form clears the warning and the reason, so a confirmation is
  // never offered for something the user did not just see checked.
  const key = file ? [pid, file.name, file.size, file.lastModified, form.study, form.kind, form.eye, form.imgEye, form.encounter].join("|") : "";
  useEffect(() => { setErr(null); setReason(""); }, [key]);
  const set = (k: string, v: any) => setForm({ ...form, [k]: v });
  const type = file ? ctypeOf(file) : "";
  const choosable = studies.filter((s) => !CLOSED.includes(s.encounter_status));
  const report = (form.study ? studies.find((s) => s.study_id === form.study)?.kind ?? form.kind : form.kind) === "outside_report";   // a letter shows no eye
  const photo = (type === "image/jpeg" || type === "image/png") && !report;

  const today = !!encounterId && form.encounter === "yes" && photo && visitDay === new Date().toLocaleDateString("en-CA");   // en-CA: 2026-12-22, local day

  async function send(confirmation?: string) {
    if (!file) return;
    setBusy(true); setErr(null);
    let sentKey = key;
    try {
      let sid = form.study;
      if (!sid) {
        // a photo filed on today's visit was taken today unless a date says otherwise; a DICOM file brings its own date
        const tz = form.at ? new Date(form.at).toISOString() : today ? new Date().toISOString() : undefined;
        const s = await api(`/patients/${pid}/imaging`, { body: { kind: form.kind, eye: form.eye, ...(encounterId && form.encounter === "yes" && !report ? { encounter_id: encounterId } : {}),
          ...(tz ? { study_at: tz } : {}), ...(form.accession ? { accession_number: form.accession } : {}), ...(form.description ? { description: form.description } : {}) } });
        sid = s.study_id; setForm({ ...form, study: sid });   // a retry (e.g. after an identity check) goes to the same study
        sentKey = [pid, file.name, file.size, file.lastModified, sid, form.kind, form.eye, form.imgEye, form.encounter].join("|");
      }
      const q = new URLSearchParams({ ...(form.imgEye && !report ? { eye: form.imgEye } : {}) });
      await api(`/imaging/${sid}/instances?${q}`, { raw: file, type, headers: confirmation ? {
        "X-Identity-Confirmation": confirmation, "X-Identity-Confirmation-Reason": encodeURIComponent(reason.trim()) } : {} });
      done("Image stored. It is not read until a provider records a read.");
    } catch (x: any) { setErr(Object.assign(x, { key: sentKey })); look(); } finally { setBusy(false); }
  }
  const mismatch = err?.detail?.code === "identity_mismatch" && err.key === key;
  const ready = file && (form.study || (form.kind && form.eye)) && (!photo || form.imgEye);
  return (
    <div className="card inset">
      <div className="grid">
        <label>Study<select value={form.study} onChange={(e) => set("study", e.target.value)}>
          <option value="">New study</option>
          {choosable.map((s) => <option key={s.study_id} value={s.study_id}>{KINDS[s.kind]} {s.eye} · {String(s.study_at ?? s.study_local ?? "date not recorded").slice(0, 10)}</option>)}
        </select></label>
        {!form.study && <>
          <label>Type<select value={form.kind} onChange={(e) => set("kind", e.target.value)} required>
            <option value="">Choose type</option>{Object.entries(KINDS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
          <label>Study eye<select value={form.eye} onChange={(e) => set("eye", e.target.value)} required>
            <option value="">Choose eye</option>{Object.entries(EYE_WORDS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
          <label>Study date ({today ? "empty = now" : "optional"})<input type="datetime-local" value={form.at ?? ""} onChange={(e) => set("at", e.target.value)} /></label>
          <label>Accession (optional)<input value={form.accession ?? ""} onChange={(e) => set("accession", e.target.value)} /></label>
          {encounterId && !report && <label>Visit<select value={form.encounter} onChange={(e) => set("encounter", e.target.value)}>
            <option value="yes">This visit</option><option value="">Patient only (no visit)</option></select></label>}
        </>}
        <label>File ({report ? "PDF, JPEG or PNG" : "DICOM, JPEG or PNG"})<input type="file" accept={report ? "application/pdf,image/jpeg,image/png" : ".dcm,.dicom,application/dicom,image/jpeg,image/png"} onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></label>
        {file && !report && <label>{photo ? "Which eye is this photo? (required)" : "Eye, only if the file does not state it"}<select value={form.imgEye ?? ""} onChange={(e) => set("imgEye", e.target.value)}>
          <option value="">{photo ? "Choose eye" : "Use the file's laterality"}</option>{Object.entries(EYE_WORDS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>}
      </div>
      {err && err.key === key && !mismatch && <p className="bad" role="alert">{errText(err)}</p>}
      {mismatch && <div className="alert warn" role="alert">{err.detail.message}
        <label style={{ display: "block", marginTop: 8 }}>Why are you sure this file is this patient's? (required, kept in the audit history)
          <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} placeholder="e.g. checked with the device operator: name typed differently" /></label>
        <div className="row" style={{ marginTop: 8 }}><button onClick={() => send(err.detail.confirmation)} disabled={busy || reason.trim().length < 5}>I checked: it is this patient's, store this file</button></div></div>}
      <p />
      <button className="primary" onClick={() => send()} disabled={!ready || busy}>{busy ? "Uploading..." : "Upload"}</button>
    </div>);
}
