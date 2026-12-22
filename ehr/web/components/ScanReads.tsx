"use client";
// Today's scans that nobody has read: each beside the last one of the same kind and eye, with what the physician already said about it
// standing in the box, and one button that saves them all. Used on the visit (components/encounter/Imaging.tsx) and on /imaging?visit=<id>
// (opened from Tasks and from the classic visit screen).
// Nothing is a read before that button is pressed. A scan can only be saved here once its pictures are really on the screen; one whose
// pictures cannot be shown (a PDF, a DICOM file without a preview), or whose read went out of date, is read in its own viewer.
import { useEffect, useRef, useState } from "react";
import { api, errText, link } from "@/lib/api";
import { inOrder, offer, type ScanWords } from "@/lib/encounter/scans";
import { useReturn } from "@/lib/useReturn";
import { EyeTag, ImageTile, KINDS, studyDate, studyKey, useLinks } from "@/components/Imaging";
import "./scans.css";

export type Scans = { draft_version: number | null; status: string; patient_id: string; date_of_service: string; treated: string[]; studies: ScanWords[] };
export const SCANS_CHANGED = "aetheris:scans";   // told to components/encounter/ScanHint.tsx
export const getScanWords = (encounterId: string) => api<Scans>(`/encounters/${encounterId}/scan-words`);
const stored = (s: any) => s.instances.filter((i: any) => i.status === "stored");
const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;

/** words + the reload for the visit's unread scans; `again` = anything that should fetch them anew (a new draft). */
export function useScanWords(encounterId: string, on: boolean, again?: unknown) {
  const [w, setW] = useState<Scans | null>(null), [err, setErr] = useState(""), seq = useRef(0);
  const load = async () => {
    if (!on) return;
    const mine = ++seq.current;
    try { const x = await getScanWords(encounterId); if (mine === seq.current) { setW(x); setErr(""); } }
    catch (x) { if (mine === seq.current) setErr(errText(x)); }
  };
  useEffect(() => { void load(); return () => { seq.current++; }; }, [encounterId, on, again]);   // eslint-disable-line react-hooks/exhaustive-deps
  return { w, err, load };
}

export function ScanReads({ words, studies, encounterId, live, treated, reload, late }: { words: Scans; studies: any[]; encounterId: string;
  live?: Record<string, any>; treated?: string[]; reload: () => Promise<unknown>; late?: boolean }) {
  const { urls, get } = useLinks();
  const [typed, setTyped] = useState<Record<string, string>>({});       // what the physician wrote or picked; never overwritten by anything
  const [seen, setSeen] = useState<Record<string, boolean>>({});        // instance id -> its picture is on the screen
  const [bad, setBad] = useState<Record<string, string>>({});           // study id -> why it was not saved
  const [moved, setMoved] = useState<Record<string, boolean>>({});      // study id -> its pictures changed while it was being read: look again first
  const [busy, setBusy] = useState(false), [msg, setMsg] = useState("");
  const rows = inOrder(words.studies.map((w) => ({ ...w, study: studies.find((s) => s.study_id === w.study_id) })).filter((r) => r.study && r.study.read_status === "none" && stored(r.study).length), treated ?? words.treated)
    .map((r) => {
      const o = offer(r, live), imgs = stored(r.study);
      const prior = studies.filter((s) => s.kind === r.kind && s.eye === r.eye && s.encounter_id !== encounterId && stored(s).length && new Date(studyKey(s)) < new Date(studyKey(r.study)))
        .sort((a, b) => +new Date(studyKey(b)) - +new Date(studyKey(a)))[0];
      const viewer = imgs.some((i: any) => urls[i.instance_id] && !urls[i.instance_id].error && !urls[i.instance_id].view_url);
      return { ...r, key: r.study_id, o, imgs, prior, viewer, text: typed[r.study_id] ?? o.text, shown: imgs.every((i: any) => seen[i.instance_id]) };
    });
  const ready = rows.filter((r) => r.shown && r.text.trim() && !moved[r.key]);
  const loading = rows.filter((r) => !r.shown && !r.viewer && r.text.trim() && !moved[r.key]).length;
  if (!rows.length) return msg ? <p className="ok sm" role="status" data-testid="scan-msg">{msg}</p> : null;

  async function save() {
    if (busy || !ready.length) return;
    setBusy(true); setMsg("");
    const failed: Record<string, string> = {}, changed: Record<string, boolean> = {}, taken: string[] = []; let n = 0;
    // one request per scan, each for exactly the pictures and the words on the screen when the button was pressed
    for (const r of ready) {
      try { await api(`/imaging/${r.study_id}`, { method: "PUT", body: { interpretation: r.text.trim(), image_revision: r.study.image_revision } }); n++; }
      catch (x: any) {
        const code = x?.detail?.code;
        if (code === "images_changed") { changed[r.key] = true; failed[r.key] = "Not saved: the pictures of this scan changed while you were reading. These are the new ones."; }
        else { failed[r.key] = `Not saved: ${errText(x)}`; if (x?.status === 409) taken.push(`${KINDS[r.kind]} ${r.eye}: ${errText(x)}`); }   // its row goes away, so it is said below
      }
    }
    setBad(failed); setMoved(changed);
    setMsg([n ? `${plural(n, "read")} saved.` : "", ...taken].filter(Boolean).join(" "));
    await reload();
    setBusy(false);
    window.dispatchEvent(new Event(SCANS_CHANGED));
  }
  const set = (key: string, text: string) => setTyped((t) => ({ ...t, [key]: text }));
  return (
    <div className="scans" data-testid="scan-reads">
      {rows.map((r) => (
        <article key={r.key} className="scan" data-testid="scan" data-study={r.study_id} aria-label={`${KINDS[r.kind] ?? r.kind} ${r.eye}`}>
          <header><EyeTag eye={r.eye} big /> <b>{KINDS[r.kind] ?? r.kind}</b><a href={link(`/imaging?id=${r.study_id}`)} target="_blank" rel="noreferrer">Open large</a></header>
          <div className="pair">
            {r.prior ? <div data-testid="scan-prior"><div className="cap">Last time · {studyDate(r.prior)}</div>{stored(r.prior).slice(0, Math.max(1, r.imgs.length)).map((i: any) => <ImageTile key={i.instance_id} i={i} urls={urls} get={get} lean />)}
              {stored(r.prior).length > Math.max(1, r.imgs.length) && <p className="then"><a href={link(`/imaging?id=${r.prior.study_id}`)} target="_blank" rel="noreferrer">All {stored(r.prior).length} pictures of that day</a></p>}
              {r.prior.read_status === "current" && r.prior.interpretation && <p className="then">{r.prior.interpretation}</p>}</div>
              : <div className="nopic">No earlier {KINDS[r.kind] ?? r.kind} of this eye.</div>}
            <div data-testid="scan-today"><div className="cap now">This visit · {studyDate(r.study)}</div>{r.imgs.map((i: any) => <ImageTile key={i.instance_id} i={i} urls={urls} get={get} lean onShown={() => setSeen((s) => (s[i.instance_id] ? s : { ...s, [i.instance_id]: true }))} />)}</div>
          </div>
          {r.viewer ? <p className="sm">This file has no picture to show here. <a href={link(`/imaging?id=${r.study_id}`)} target="_blank" rel="noreferrer">Open it to read it</a></p> : <>
            <label className="sm">Your read{r.o.from && r.text === r.o.text ? <span className="from"> · {r.o.from}</span> : ""}
              <textarea rows={1} maxLength={2000} value={r.text} disabled={busy} onChange={(e) => set(r.key, e.target.value)} placeholder="Say it in your dictation, or type it here" data-testid="scan-text" /></label>
            {r.o.note && r.text === r.o.text && <p className="warn sm">{r.o.note}</p>}
            {r.o.chips.filter((c) => c.text !== r.text).map((c) => <button key={c.from + c.text} className="offer" disabled={busy} onClick={() => set(r.key, c.text)}><span className="from">{c.from}</span> {c.text}</button>)}</>}
          {bad[r.key] && <p className="bad sm" role="alert">{bad[r.key]} {moved[r.key] && <button onClick={() => { setMoved((m) => ({ ...m, [r.key]: false })); setBad((b) => ({ ...b, [r.key]: "" })); }}>I looked at the new pictures</button>}</p>}
        </article>))}
      <div className="savebar">
        <button className="primary" onClick={save} disabled={busy || !ready.length} data-testid="save-reads">{busy ? "Saving…" : ready.length ? `Save ${plural(ready.length, "read")}` : "Save reads"}</button>
        <span className="muted sm" role="status" data-testid="scan-msg">{msg && <b className="ok">{msg} </b>}{loading > 0 ? "Pictures are still loading. " : ""}
          {ready.length ? `Look at the pictures, then save. A saved read cannot be edited${late ? ", gets today's date and does not change the signed note" : ""}.` : loading ? "" : "Nothing to save yet."}
          {rows.length > ready.length + loading && ready.length > 0 ? ` ${plural(rows.length - ready.length - loading, "scan")} without words ${rows.length - ready.length - loading === 1 ? "stays" : "stay"} unread.` : ""}</span>
      </div>
    </div>);
}

/** /imaging?visit=<encounter id>: every unread scan of one visit on one page. */
export function VisitScans({ encounterId, onPatient }: { encounterId: string; onPatient: (p: any, s: Scans) => void }) {
  const [d, setD] = useState<any>(null), [err, setErr] = useState("");
  const { w, err: werr, load } = useScanWords(encounterId, true);
  const pid = w?.patient_id;
  const images = async () => { if (!pid) return; try { const x = await api(`/patients/${pid}/imaging`); setD(x); setErr(""); if (w) onPatient(x.patient, w); } catch (x) { setErr(errText(x)); } };
  useEffect(() => { void images(); }, [pid]);   // eslint-disable-line react-hooks/exhaustive-deps
  const reload = () => Promise.all([load(), images()]);
  useReturn(() => void reload());
  if (err || werr) return <p className="bad" role="alert">{err || werr} <button onClick={() => void reload()}>Try again</button></p>;
  if (!w || !d) return <p className="muted">Loading…</p>;
  const late = ["signed", "billed"].includes(w.status);
  return <>
    <ScanReads words={w} studies={d.studies} encounterId={encounterId} reload={reload} late={late} />
    {!w.studies.length && <p data-testid="scans-done">Every scan of this visit is read. <a href={link("/tasks")}>Back to Tasks</a></p>}
  </>;
}
