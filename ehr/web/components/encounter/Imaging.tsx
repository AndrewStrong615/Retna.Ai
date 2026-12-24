"use client";
// This patient's imaging from the Imaging Center (PR 72), through the same signed, audited image links as the full viewer.
// Grouped the way a retina physician reads it: one row per study type and eye (OD before OS), today's study first with its
// images, then the earlier studies of the same type and eye as a dated timeline, each with its recorded interpretation and read
// status. On top, today's scans nobody has read, each beside the last one, with the dictated words and one button for all (ScanReads).
// "Compare" puts today's image next to the chosen earlier one, without leaving the encounter. Nothing here reads or
// compares an image automatically; removal, revision and re-review rules stay in the Imaging Center and its viewer.
import { useEffect, useRef, useState } from "react";
import { DEMO, errText, link, role } from "@/lib/api";
import { getImaging } from "@/lib/encounter/adapter";
import { Modal } from "./Modal";
import { loadingScans, notCurrent, SCANS_CHANGED, ScanReads, unknownScans, useScanWords } from "@/components/ScanReads";
import type { Note } from "@/lib/encounter/model";
import { lastTime } from "@/lib/encounter/scans";
import { useReturn } from "@/lib/useReturn";
import { CLOSED } from "@/components/CancelVisit";
import { EyeTag, ImageTile, KINDS, ReadPill, studyDate, studyKey, useLinks } from "@/components/Imaging";
import { TryAgain } from "@/components/TryAgain";

const EYE_ORDER: Record<string, number> = { OD: 0, OS: 1, OU: 2 };

export function EncounterImaging({ patientId, encounterId, note, editable, open, transcript = "", wait = "", again }: { patientId: string; encounterId: string; note?: Note | null; editable?: boolean; open: boolean; transcript?: string | null; wait?: string; again?: string }) {
  const [d, setD] = useState<any>(null);
  const [err, setErr] = useState("");
  const [cmp, setCmp] = useState<any[] | null>(null);
  const [show, setShow] = useState<Record<string, boolean>>({});
  const [earlierOpen, setEarlierOpen] = useState(false);
  const { urls, get } = useLinks();
  const seq = useRef(0);
  const load = () => {
    const mine = ++seq.current; setErr("");
    return getImaging(patientId).then((x) => { if (mine !== seq.current) return; if (x.patient?.patient_id === patientId) { setD(x); setErr(""); } else setErr("Imaging answered for a different patient and was not shown."); })
      .catch((x) => { if (mine === seq.current) setErr(errText(x)); });
  };
  useEffect(() => {
    if (DEMO) return;
    setD(null); setErr(""); void load();
    return () => { seq.current++; };
  }, [patientId]);   // eslint-disable-line react-hooks/exhaustive-deps
  const { w, err: werr, load: loadWords, ready } = useScanWords(encounterId, !DEMO && role() === "provider", `${note?.draft_version ?? ""}${editable}${again}`);
  const stale = notCurrent(w, ready, werr, transcript, !!w && !CLOSED.includes(w.status), wait);
  const reload = () => Promise.all([load(), loadWords()]);
  // told to the signing window (scansHere), after the list below has been handed over: a parent's effect runs after its children's
  const mine = !DEMO && role() === "provider", loading = mine && !((d || err) && (ready || werr)), unknown = mine && !(w && ready);     // an answer from before this note may miss a scan filed since
  useEffect(() => {
    if (loading) loadingScans.add(encounterId);
    if (unknown) unknownScans.add(encounterId);
    window.dispatchEvent(new Event(SCANS_CHANGED));
    return () => { loadingScans.delete(encounterId); unknownScans.delete(encounterId); };
  }, [loading, unknown, encounterId]);
  useReturn(() => { if (!DEMO) void reload(); });   // the technician may have added a scan meanwhile
  if (DEMO) return <section className="imaging"><h2>Imaging</h2><p className="muted">Imaging needs the real server; it is not part of the browser demo.</p></section>;
  const unread = new Set((w?.studies ?? []).map((s) => s.study_id));      // shown on top, so not a second time in the list
  const treated = editable && note ? [...new Set(note.billing.procedures.flatMap((p) => (p.modifiers ?? []).flatMap((m) => ({ RT: ["OD"], LT: ["OS"], "50": ["OD", "OS"] } as Record<string, string[]>)[m] ?? [])))] : undefined;
  // a study whose pictures were all taken away is left out, unless its read at this visit went out of date: the server refuses to sign until that one is closed.
  // One of this visit without a picture yet is shown while the visit is open: its picture may be on the way.
  const studies: any[] = (d?.studies ?? []).filter((s: any) => (s.status !== "removed" || (s.read_status === "outdated" && s.encounter_id === encounterId) || s.instances.some((i: any) => i.status === "withdrawn")) && (s.status !== "no_images" || (s.encounter_id === encounterId && open)));
  const imgs = (s: any) => s.instances.filter((i: any) => i.status === "stored");
  const newest = (a: any, b: any) => +new Date(studyKey(b)) - +new Date(studyKey(a));
  // series = same study type + same eye, newest first
  const series = new Map<string, any[]>();
  for (const s of studies.filter((x) => !unread.has(x.study_id) || x.read_status !== "none").sort(newest)) { const k = `${s.kind}|${s.eye}`; series.set(k, [...(series.get(k) ?? []), s]); }
  const rows = [...series.values()].sort((a, b) => (EYE_ORDER[a[0].eye] ?? 9) - (EYE_ORDER[b[0].eye] ?? 9) || String(a[0].kind).localeCompare(String(b[0].kind)));
  const priorWithImages = (list: any[], s: any) => list.find((o) => o.study_id !== s.study_id && imgs(o).length && new Date(studyKey(o)) < new Date(studyKey(s)));
  const compare = (s: any, p: any) => setCmp([{ s: p, i: imgs(p)[0] }, { s, i: imgs(s)[0] }]);
  const today = studies.filter((s) => s.encounter_id === encounterId).length;
  // last time's pictures that ScanReads shows beside today's: a study is only folded when every one of its pictures stands there
  const beside = new Set((w ? studies : []).filter((s) => unread.has(s.study_id) && s.read_status === "none").flatMap((s) => { const eyes: string[] = imgs(s).map((i: any) => i.laterality);
    return [...new Set(eyes)].flatMap((eye) => lastTime<any>(d.studies, s, eye, w!.date_of_service)?.imgs.slice(0, eye === "OU" ? 2 : eyes.filter((x) => x === eye).length).map((i: any) => i.instance_id) ?? []); }));
  const past = (list: any[]) => unread.size > 0 && list.every((s) => s.encounter_id !== encounterId && (s.encounter_id && ["current", "resolved_no_images"].includes(s.read_status) || s.read_status === "none" && s.instances.length > 0 && s.instances.every((i: any) => beside.has(i.instance_id)))), now = rows.filter((l) => !past(l)), old = rows.filter(past), notRead = old.flat().filter((s) => s.read_status === "none").length;
  const one = (list: any[]) => { const cur = list[0], earlier = list.slice(1), p = imgs(cur).length ? priorWithImages(list, cur) : null;
        return (
          <div key={`${cur.kind}|${cur.eye}`} className="series" data-testid="series">
            <Study s={cur} here={cur.encounter_id === encounterId} open={show[cur.study_id] ?? true} toggle={() => setShow({ ...show, [cur.study_id]: !(show[cur.study_id] ?? true) })} imgs={imgs(cur)} urls={urls} get={get}
              action={p && <button className="link" onClick={() => compare(cur, p)} data-testid="compare">Compare with {studyShort(p)}</button>} />
            {earlier.length > 0 && <ol className="timeline" aria-label={`Earlier ${KINDS[cur.kind] ?? cur.kind} ${cur.eye}`}>
              {earlier.map((s) => <li key={s.study_id}><Study s={s} here={s.encounter_id === encounterId} small open={!!show[s.study_id]} toggle={() => setShow({ ...show, [s.study_id]: !show[s.study_id] })} imgs={imgs(s)} urls={urls} get={get}
                action={imgs(cur).length > 0 && imgs(s).length > 0 && s !== p && <button className="link" onClick={() => compare(cur, s)}>Compare</button>} /></li>)}
            </ol>}
          </div>); };
  return (
    <section className="imaging" id="scans" aria-label="Imaging" data-testid="imaging">
      <div className="sechead"><h2>Imaging</h2><span className="muted small">{d ? `${studies.length} stud${studies.length === 1 ? "y" : "ies"}${today ? ` · ${today} this visit` : ""}` : ""}
        {/* taking pictures is the technician's page; the physician who has no technician opens the same one, in a tab of its own, so nothing here is lost */}
        {open && role() === "provider" && <> <a className="btn" href={link(`/intake?id=${encounterId}#images`)} target="_blank" rel="noreferrer" data-testid="add-scans">Add scans</a></>}</span></div>
      <TryAgain what={d ? "The scans below may be out of date." : "The scans could not be loaded."} err={err} again={load} />
      <TryAgain what="Your dictated words could not be loaded for the scans." err={werr} again={loadWords} />
      {d && w && <ScanReads words={w} studies={d.studies} encounterId={encounterId} live={editable && note ? note.findings : undefined} treated={treated} reload={reload}
        stale={stale} late={["signed", "billed"].includes(w.status)} />}
      {!d && !err && <p className="muted">Loading…</p>}
      {d && studies.length === 0 && <p className="muted" data-testid="no-imaging">No imaging studies on file for this patient.</p>}
      {now.map(one)}
      {/* beside today's unread scans stands the last one already: older ones wait behind one line until today's are read */}
      {old.length > 0 && <details className="earlier" open={earlierOpen} onToggle={(e) => setEarlierOpen((e.target as HTMLDetailsElement).open)}><summary data-testid="earlier-scans">Earlier scans ({old.flat().length}){notRead > 0 && ` · ${notRead} not read`}</summary>{earlierOpen && old.map(one)}</details>}
      {cmp && (
        <Modal label="Side-by-side imaging" onClose={() => setCmp(null)} testId="compare-dialog">
          <div className="row between"><b>{d.patient.last_name}, {d.patient.first_name} · DOB {d.patient.dob}</b><button onClick={() => setCmp(null)} data-autofocus>Close</button></div>
          <p className="muted">Shown side by side only. There is no automated comparison or interpretation.</p>
          <div className="cmp">{cmp.map(({ s, i }) => (
            <div key={i.instance_id}><div className="cmphead"><EyeTag eye={s.eye} big /> <b>{studyDate(s)}</b> · {KINDS[s.kind]} {s.encounter_id === encounterId ? <span className="pill ok">this visit</span> : <span className="pill">prior</span>}</div>
              <ImageTile i={i} urls={urls} get={get} big />
              {s.read_status === "current" && s.interpretation && <p className="interp"><span className="lbl-inline">{s.read_after_signing ? "Read after signing" : "Read"}</span> {s.interpretation}</p>}</div>))}</div>
        </Modal>)}
    </section>
  );
}

const studyShort = (s: any) => { const k = studyKey(s); const t = new Date(k); return isNaN(+t) ? "prior" : t.toLocaleDateString([], { month: "short", year: "numeric" }); };

function Study({ s, here, small, open, toggle, imgs, urls, get, action }: { s: any; here: boolean; small?: boolean; open: boolean; toggle: () => void; imgs: any[]; urls: Record<string, any>; get: (iid: string) => void; action?: React.ReactNode }) {
  return (
    <div className={"study2" + (small ? " small" : "")} data-testid="study">
      <div className="shead"><EyeTag eye={s.eye} big={!small} /> <b>{KINDS[s.kind] ?? s.kind}</b> <span className={"pill" + (here ? " ok" : "")}>{here ? "This visit" : "Previous"}</span> <ReadPill s={s} /></div>
      <div className="studydate">{studyDate(s)}</div>
      {s.read_status === "current" && s.interpretation && <p className="interp"><span className="lbl-inline">{s.read_after_signing ? "Read after signing" : "Read"}</span> {s.interpretation}</p>}
      <div className="sacts">
        {imgs.length > 0 && <button className="link" aria-expanded={open} onClick={toggle}>{open ? "Hide" : "Show"} image{imgs.length > 1 ? "s" : ""}</button>}
        {imgs.length === 0 && <span className="muted" data-testid="no-image-state">{s.instances.some((i: any) => i.status === "uploading") ? "Upload in progress: not viewable yet." : s.instances.some((i: any) => i.status === "withdrawn") ? "Image withdrawn: it was filed in error."
          : s.read_status === "outdated" ? "Its images were taken away after it was read. The visit cannot be signed until the physician closes this study in the viewer." : s.instances.some((i: any) => i.status === "failed") ? "Image unavailable (upload failed)."
          : s.status === "no_images" ? "No picture has arrived yet." : "No stored images."}</span>}
        {action}
        <a className="btn" href={link(`/imaging?id=${s.study_id}`)} target="_blank" rel="noreferrer">Open viewer</a>
      </div>
      {open && imgs.length > 0 && <div className="tiles2">{imgs.map((i: any) => <ImageTile key={i.instance_id} i={i} urls={urls} get={get} />)}</div>}
    </div>);
}
