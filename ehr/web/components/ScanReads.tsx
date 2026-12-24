"use client";
// Today's scans that nobody has read: each beside the last one of the same kind and eye, with what the physician already said about it
// standing in the box, and one button that saves them all. Used on the visit (components/encounter/Imaging.tsx) and on /imaging?visit=<id>
// (opened from Tasks and from the classic visit screen).
// Nothing is a read before that button is pressed. A scan can only be saved here once its pictures are really on the screen, and only for the
// set of pictures its words were chosen for: when the technician adds or removes one, the physician looks again first. One whose pictures
// cannot be shown (a PDF, a DICOM file without a preview), or whose read went out of date, is read in its own viewer.
import { useEffect, useReducer, useRef, useState } from "react";
import { api, errText, link } from "@/lib/api";
import { askBeforeLeaving } from "@/lib/keys";
import { inOrder, lastTime, offer, type ScanWords } from "@/lib/encounter/scans";
import { useReturn } from "@/lib/useReturn";
import { EyeTag, ImageTile, KINDS, ReadPill, studyDate, useLinks } from "@/components/Imaging";
import "./scans.css";
import { TryAgain } from "@/components/TryAgain";

export type Scans = { encounter_id: string; transcript: string; note: number; mine: boolean; status: string; patient_id: string; date_of_service: string; treated: string[]; studies: ScanWords[] };
export const SCANS_CHANGED = "aetheris:scans";   // unreadScans has a new count: heard by components/encounter/ScanHint.tsx
/** p, or an error marked `late` after ms: a request nobody answers must not lock the page. */
const within = (ms: number, p: Promise<any>): Promise<any> => Promise.race([p, new Promise((_, no) => setTimeout(() => no(Object.assign(new Error("the server did not answer"), { late: true })), ms))]);
export const getScanWords = (encounterId: string) => api<Scans>(`/encounters/${encounterId}/scan-words`);
const stored = (s: any) => s.instances.filter((i: any) => i.status === "stored");
const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;
const kind = (k: string) => KINDS[k] ?? k;

// What the physician did in each box, kept outside the component: the panel may be closed and opened again (a narrow screen) and must not
// forget it. Gone with the page (every page of this app is its own load, sign-out included).
//   text = typed or picked (undefined: the offered words stand there); from = picked with a button, not edited since
//   revision = the set of pictures the words in the box were first shown for; old = the set the server said has changed since
//   beside = the note and the exam findings the words were picked beside: when these change, the words are chosen again
//   was = what was typed before a button replaced it: stays as a button; sent = the words of a save that was refused, typed or not; visit = the visit they belong to
type Kept = { text?: string; from?: string; revision?: number; old?: number; refused?: string; sent?: string; name?: string; visit?: string; was?: string; beside?: string };
const kept = new Map<string, Kept>();
const done = new Map<string, number>();          // saved here, for this set of pictures: gone from the list even when the list cannot be fetched again
let saving = false;
export const unreadScans = new Map<string, number>();       // visit -> its scans nobody has read, for the signing window
export const openReads = new Map<string, ReadsProps>();     // visit -> what the page's list of unread scans was drawn from, for the same window (encounter/SignScans.tsx)
export const loadingScans = new Set<string>();              // visits whose scans or dictated words are on their way to the page (encounter/Imaging.tsx)
export const unknownScans = new Set<string>();              // visits of which the page does not know yet whether a scan is unread
/** The page has its scans with the words of the newest note, or did not get them in time: the signing window draws its list once, so it waits for this. */
export const scansHere = (id: string, ms = 4000) => new Promise<void>((ok) => {
  const end = () => { clearTimeout(slow); window.removeEventListener(SCANS_CHANGED, look); ok(); }, look = () => { if (!loadingScans.has(id)) end(); }, slow = setTimeout(end, ms);
  window.addEventListener(SCANS_CHANGED, look); look();
});
export const readHere = (id: string) => done.has(id);
/** The words pressed by hand in the signing window and not saved yet: Sign, which says how many, saves them first (encounter/Actions.tsx). save: "" = all of them are on file, else why not; `still` = is that press still valid? */
export const chosenReads = { n: 0, save: async (still: () => boolean): Promise<string> => "" };
// Typed words that are not saved, or a save still on its way: every way off the page asks first, also while the panel is closed.
const typed = (k: Kept) => k.text !== undefined && k.from === undefined && !!k.text.trim();
const own = (k: Kept) => (typed(k) ? k.text : k.was);        // also what a button has replaced
export const unsaved = () => saving || [...kept.values()].some(own);
if (typeof window !== "undefined") {
  askBeforeLeaving(() => !unsaved() ? "" : saving ? "Your reads are still being saved. Leave anyway?" : "A read you typed for a scan is not saved. Leave without saving it?");
}

const same = (a: string, b: string) => a.replace(/\s+/g, " ").trim() === b.replace(/\s+/g, " ").trim();
/** Why the words of `w` are not what the physician said last ("" = they are). They count only while the dictation on the screen is, word for word,
 *  the one they were taken from: that one comparison also covers a note being made and a note that could not be made. Another window is the server's to
 *  notice (scan_reads.still_said). dictation = null: the note is known to come from the conversation on this page. wait = a reason the page knows. */
export function notCurrent(w: Scans | null, ready: boolean, err: string, dictation: string | null, open: boolean, wait: string): string {
  if (wait) return wait;
  if (!w || (!w.transcript && !dictation?.trim())) return "";
  if (dictation?.trim() && !same(dictation, w.transcript)) return open ? "The dictation on this page is not the one the note was made from. Make the note to use its words here, or type them." : "The dictation was changed after the note was made, so its words are not used here. Type your read.";
  if (open && dictation === "") return "What you said about these scans appears here with the note.";
  return err ? "What you said about these scans could not be loaded. Try again, or type it." : ready ? "" : "Loading what you said about these scans.";
}

/** words + the reload for the visit's unread scans; `again` = anything that should fetch them anew (a new draft). */
export function useScanWords(encounterId: string, on: boolean, again?: unknown) {
  const [w, setW] = useState<Scans | null>(null), [err, setErr] = useState(""), [got, setGot] = useState<unknown>(null), seq = useRef(0), key = useRef(again);
  key.current = again;
  const load = async () => {
    if (!on) return;
    setErr("");       // what is being fetched now has not failed: the signing window waits for it
    const mine = ++seq.current, at = key.current;
    try { const x = await within(20000, getScanWords(encounterId)); if (mine === seq.current) { setW(x); setGot(at); setErr(""); unreadScans.set(encounterId, x.studies.length); window.dispatchEvent(new Event(SCANS_CHANGED)); } }
    catch (x) { if (mine === seq.current) setErr(errText(x)); }
  };
  useEffect(() => { void load(); return () => { seq.current++; }; }, [encounterId, on, again]);   // eslint-disable-line react-hooks/exhaustive-deps
  return { w: w?.encounter_id === encounterId ? w : null, err, load, ready: got === again };
}

export type ReadsProps = { words: Scans; studies: any[]; encounterId: string; live?: Record<string, any>; treated?: string[]; reload: () => Promise<unknown>; late?: boolean; stale?: string };
/** The unread scans with their words, and the one save for all of them: the page (ScanReads) and the signing window (encounter/SignScans.tsx) show the same.
 *  stale = why the dictated words are not those of the note on the screen right now ("" = they are): then only what the physician typed may be saved. */
export function useReads({ words, studies, encounterId, live, treated, reload, stale }: ReadsProps, signing = false) {
  const { urls, get } = useLinks();
  const [, redraw] = useReducer((n: number) => n + 1, 0);
  const [seen, setSeen] = useState<Record<string, boolean>>({});        // instance id -> its picture is on the screen (false: it could not be loaded)
  const [busy, setBusy] = useState(false), [msg, setMsg] = useState("");
  useEffect(() => { window.addEventListener(SCANS_CHANGED, redraw); return () => window.removeEventListener(SCANS_CHANGED, redraw); }, []);     // a save begun elsewhere (the signing window, closed since) holds these buttons too
  const first = useRef(new Map<string, number>());      // signing window: the pictures each scan had when the window showed it
  const put = (id: string, x: Partial<Kept>) => { kept.set(id, { ...kept.get(id), visit: encounterId, ...x }); redraw(); };
  const rows = inOrder(words.studies.map((w) => ({ ...w, study: studies.find((s) => s.study_id === w.study_id) })).filter((r) => r.study && r.study.read_status === "none" && stored(r.study).length && done.get(r.study_id) !== r.study.image_revision), treated ?? words.treated)
    .map((r) => {
      const o = stale ? { text: "", from: "", chips: [], note: "" } : offer(r, live, words.mine), k = kept.get(r.study_id) ?? {}, chips = [...(o.text ? [{ from: o.from, text: o.text }] : []), ...o.chips, ...(k.was ? [{ from: "You typed", text: k.was }] : [])], imgs = stored(r.study);
      // a picked button whose words are no longer offered, or whose finding or note was corrected since: the box goes back to what is offered now
      const beside = JSON.stringify([words.note, r.exam.map((x) => (live ? live[x.field] || null : x.text))]);
      const gone = k.from !== undefined && (k.beside !== beside || k.text !== o.text && !chips.some((c) => c.text === k.text));
      const text = gone ? o.text : k.text ?? o.text;
      if (signing && !first.current.has(r.study_id)) first.current.set(r.study_id, r.study.image_revision);
      const eyes = [...new Set<string>(imgs.map((i: any) => i.laterality))].sort();
      return { ...r, beside, chips, key: r.study_id, name: `${kind(r.kind)} ${r.eye}`, o, k, imgs, gone, text, now: r.study.image_revision,
        pairs: eyes.map((eye) => ({ eye, imgs: imgs.filter((i: any) => i.laterality === eye), prior: lastTime<any>(studies, r.study, eye, words.date_of_service) })),
        more: ["failed", "uploading"].map((st) => [st, r.study.instances.filter((i: any) => i.status === st).length] as const).filter(([, n]) => n),
        viewer: imgs.some((i: any) => urls[i.instance_id] && !urls[i.instance_id].error && !urls[i.instance_id].view_url),
        moved: signing && first.current.get(r.study_id) !== r.study.image_revision || !!text.trim() && k.revision !== undefined && k.revision !== r.study.image_revision,
        shown: imgs.every((i: any) => seen[i.instance_id]), broken: imgs.some((i: any) => seen[i.instance_id] === false) };
    });
  // words now stand in a box: they belong to the pictures shown with them
  useEffect(() => { if (!signing) for (const r of rows) { const k = kept.get(r.key); if (r.text.trim() ? k?.revision === undefined : k?.revision === r.now && k?.text === undefined) kept.set(r.key, { ...k, name: r.name, visit: encounterId, revision: r.text.trim() ? r.now : undefined }); } });
  const ready = rows.filter((r) => !r.viewer && r.shown && r.text.trim() && !r.moved);
  const waiting = rows.filter((r) => !r.viewer && r.text.trim() && !r.moved && !r.shown), broken = waiting.filter((r) => r.broken).length, loading = waiting.length - broken;
  const empty = rows.filter((r) => r.viewer || !r.text.trim()).length;
  // typed or refused, and no longer in the list (someone else read it, its picture was taken away, the visit changed): said below, with the words, which would vanish with the box
  const lost = words.studies.length || studies.length ? [...kept.entries()].filter(([id, k]) => (k.refused || own(k)) && k.visit === encounterId && !rows.some((r) => r.key === id)).map(([id, k]) => ({ id, k, words: own(k) ?? k.text ?? k.sent ?? "", s: studies.find((s) => s.study_id === id) })) : [];
  const landed = lost.filter((x) => x.s?.read_status === "current" && (typed(x.k) ? [x.k.text] : [x.k.text, x.k.sent]).some((t) => t?.trim() === x.s.interpretation));      // the answer was lost, but the read on file is exactly these words
  useEffect(() => { for (const x of landed) kept.delete(x.id); if (landed.length) redraw(); });
  const Lost = lost.filter((x) => !landed.includes(x)).map(({ id, k, words, s }) => <p key={id} className="bad sm" role="alert" data-testid="scan-lost">{k.name}: {s && ["current", "outdated"].includes(s.read_status) ? "Not saved: a read was recorded meanwhile." : s && s.encounter_id === encounterId && !stored(s).length ? "Not saved: this scan has no picture any more." : k.refused || "Not saved: this scan is no longer on this visit."} Your words were: “{words}” <button onClick={() => { kept.delete(id); redraw(); }}>OK</button></p>);

  async function save(only = ready, still = () => true) {
    if (busy || saving || !only.length) return;
    setBusy(true); saving = true; setMsg(""); window.dispatchEvent(new Event(SCANS_CHANGED));
    let n = 0;
    const ok = (r: (typeof rows)[number]) => { n++; kept.delete(r.key); done.set(r.key, r.now); unreadScans.set(encounterId, Math.max(0, (unreadScans.get(encounterId) ?? 1) - 1)); };
    // one request per scan, each for exactly the pictures and the words on the screen when the button was pressed
    for (const r of only) {
      if (!still()) break;                                    // the window was closed meanwhile: a read is final, so what was not sent yet is not sent
      const text = r.text.trim();
      try { await within(20000, api(`/imaging/${r.key}`, { method: "PUT", body: { interpretation: text, image_revision: r.now, ...(typed(r.k) ? {} : { words: (r.k.text === undefined || r.gone) && r.text === r.o.text ? "filled" : "picked", note: JSON.parse(r.beside)[0], exam: JSON.parse(r.beside)[1] }) } })); ok(r); }
      catch (x: any) {
        // no answer, or a server fault: the read may have been saved all the same, so the server is asked before anything is said
        let refused = x?.detail?.code === "words_changed" ? "Not saved: the note says something else about this scan now, or your last change is not on file yet. Check the words, then save again." : `Not saved: ${errText(x)}`;
        const changed = x?.detail?.code === "images_changed", fault = !x?.status || x.status >= 500;
        if (!changed) {
          const now = await within(10000, api(`/imaging/${r.key}`)).catch(() => null);
          if (now?.read_status === "current" && now.interpretation === text) { ok(r); continue; }
          if (fault) refused = now && !x?.late ? "Not saved: the server had a problem. Press save again." : "No answer from the server, so it is not known whether this read was saved. Press save again: it is never saved twice.";
        }
        // the words stay in the box; the pictures that changed are looked at again (revision: the one these words were chosen for)
        // (the signing window keeps that by itself: opened again, it shows the new pictures and asks anew)
        // dictated words nobody typed stay dictated words: a newer dictation replaces them
        kept.set(r.key, { ...r.k, ...(r.gone ? { text: undefined, from: undefined } : {}), sent: text, visit: encounterId, revision: !changed ? r.now : signing ? r.k.revision : -1, old: changed && !signing ? r.now : undefined, name: r.name, refused: changed ? "" : refused });
        if (x?.late) break;                                   // a server that does not answer is not asked again for the other scans
      }
    }
    setMsg(n ? `${plural(n, "read")} saved.` : "");
    saving = false; window.dispatchEvent(new Event(SCANS_CHANGED));
    await Promise.race([reload(), new Promise((ok) => setTimeout(ok, 8000))]);      // a list that never answers must not keep the boxes closed
    setBusy(false);
  }
  return { rows, ready, waiting, broken, loading, empty, Lost, msg, busy: busy || saving, save, put, urls, get, saw: (id: string, ok: boolean) => setSeen((s) => (s[id] === ok ? s : { ...s, [id]: ok })) };
}
export const readsSaving = () => saving;

export function ScanReads(props: ReadsProps) {
  const { encounterId, words, studies, live, reload, late, stale } = props;
  useEffect(() => { openReads.set(encounterId, props); });
  useEffect(() => { window.dispatchEvent(new Event(SCANS_CHANGED)); }, [words, studies, live, stale]);
  useEffect(() => () => { openReads.delete(encounterId); }, [encounterId]);
  const { rows, ready, waiting, broken, loading, empty, Lost, msg, busy, save, put, urls, get, saw } = useReads(props);
  if (!rows.length) return msg || Lost.length ? <div className="scans">{msg && <p className="ok sm" role="status" data-testid="scan-msg">{msg}</p>}{Lost}</div> : null;
  return (
    <div className="scans" data-testid="scan-reads">
      {rows.map((r) => (
        <article key={r.key} className="scan" data-testid="scan" data-study={r.key} aria-label={r.name}>
          <header><EyeTag eye={r.eye} big /> <b>{kind(r.kind)}</b><a className="btn" href={link(`/imaging?id=${r.key}`)} target="_blank" rel="noreferrer" aria-label={`Open large: ${r.name}`}>Open large</a></header>
          {r.pairs.map(({ eye, imgs, prior }) => (
            <div key={eye} className={"pair" + (prior ? "" : " alone")}>
              {!["OD", "OS", "OU"].includes(eye) ? <div className="nopic">The eye of this picture is not recorded, so no earlier one is shown beside it.</div> : prior ? <div data-testid="scan-prior"><div className="cap">Last time · {studyDate(prior.s)}{eye !== r.eye && <> <EyeTag eye={eye} /></>}</div>{prior.imgs.slice(0, eye === "OU" ? 2 : Math.max(1, imgs.length)).map((i: any) => <div key={i.instance_id}>{i.laterality !== eye && <EyeTag eye={i.laterality} />}<ImageTile i={i} urls={urls} get={get} lean /></div>)}
                {prior.imgs.length > (eye === "OU" ? 2 : imgs.length) && prior.all.map((s: any) => <p key={s.study_id} className="then"><a className="btn" href={link(`/imaging?id=${s.study_id}`)} target="_blank" rel="noreferrer">All pictures of that day{prior.all.length > 1 ? ` (${s.eye})` : ""}</a></p>)}
                {prior.all.filter((s: any) => s.read_status === "current" && s.interpretation).map((s: any) => <p key={s.study_id} className="then">{(prior.all.length > 1 || s.eye !== eye) && <><EyeTag eye={s.eye} /> </>}{s.interpretation}</p>)}
                {prior.newer && <p className="then warn">A scan without a date was filed after this one.</p>}</div>
                : <div className="nopic">No earlier {kind(r.kind)} of {eye === "OD" || eye === "OS" ? "this eye" : "either eye"}.</div>}
              <div data-testid="scan-today"><div className="cap now">This visit · {studyDate(r.study)}{eye !== r.eye && <> <EyeTag eye={eye} /></>}</div>{imgs.map((i: any) => <ImageTile key={i.instance_id} i={i} urls={urls} get={get} lean onShown={(ok) => saw(i.instance_id, ok)} />)}</div>
            </div>))}
          {r.more.map(([st, n]) => <p key={st} className="warn sm">{st === "failed" ? `${plural(n, "more picture")} of this scan could not be uploaded.` : `${plural(n, "more picture")} of this scan ${n === 1 ? "is" : "are"} still being uploaded.`} <a className="btn" href={link(`/imaging?id=${r.key}`)} target="_blank" rel="noreferrer">Open the scan</a></p>)}
          {r.viewer ? <p className="sm">Not every file of this scan can be shown here. <a className="btn" href={link(`/imaging?id=${r.key}`)} target="_blank" rel="noreferrer">Open it to read it</a>{r.k.text?.trim() ? <> Your words: “{r.k.text}”</> : ""}</p> : <>
            <label className="sm">Your read{r.o.from && r.text === r.o.text ? <span className="from"> · {r.o.from}</span> : ""}
              <textarea rows={1} maxLength={2000} value={r.text} disabled={busy} aria-label={`Your read: ${r.name}`} onChange={(e) => put(r.key, { text: e.target.value, from: undefined, refused: "", name: r.name })} placeholder="Say it in your dictation, or type it here" data-testid="scan-text" /></label>
            {r.gone && !stale && <p className="warn sm">The note was changed after you picked these words. Choose again.</p>}
            {r.o.note && r.text === r.o.text && <p className="warn sm">{r.o.note}</p>}
            {r.chips.filter((c) => c.text !== r.text).map((c) => <button key={c.from + c.text} className="offer" disabled={busy} onClick={() => put(r.key, { text: c.text, from: c.from === "You typed" ? undefined : c.from, beside: r.beside, was: typed(r.k) ? r.k.text : r.k.was, refused: "", name: r.name })}><span className="from">{c.from}</span> {c.text}</button>)}</>}
          {r.moved && <p className="bad sm" role="alert">{r.k.revision === -1 ? "Not saved: the" : "The"} pictures of this scan changed while you were reading. {r.k.old === r.now ? <>The new ones could not be loaded. <button onClick={() => void reload()} disabled={busy}>Try again</button></>
            : <>These are the new ones. {r.shown && <button onClick={() => put(r.key, { revision: r.now })} disabled={busy}>I looked at the new pictures</button>}</>}</p>}
          {r.k.refused && <p className="bad sm" role="alert">{r.k.refused}</p>}
        </article>))}
      {Lost}
      <div className="savebar">
        <button className="primary" onClick={() => void save()} disabled={busy || !ready.length} data-testid="save-reads">{busy ? "Saving…" : ready.length ? `Save ${plural(ready.length, "read")}` : "Save reads"}</button>
        <span className="muted sm" role="status" data-testid="scan-msg">{msg && <b className="ok">{msg} </b>}{loading > 0 ? "Pictures are still loading. " : ""}{broken > 0 ? "A picture could not be loaded, so its scan cannot be saved here. " : ""}
          {stale ? stale + " " : ready.length || waiting.length ? "" : "Nothing to save yet. "}A saved read cannot be edited{late ? ", gets today's date and does not change the signed note" : ""}.
          {empty > 0 && ready.length > 0 ? ` ${plural(empty, "scan")} without words ${empty === 1 ? "stays" : "stay"} unread.` : ""}</span>
      </div>
    </div>);
}

/** /imaging?visit=<encounter id>: every unread scan of one visit on one page. */
export function VisitScans({ encounterId, onPatient }: { encounterId: string; onPatient: (p: any, s: Scans) => void }) {
  const [d, setD] = useState<any>(null), [err, setErr] = useState("");
  const { w, err: werr, load, ready } = useScanWords(encounterId, true);
  const pid = w?.patient_id;
  const images = async () => { if (!pid) return; try { const x = await api(`/patients/${pid}/imaging`); setD(x); setErr(""); if (w) onPatient(x.patient, w); } catch (x) { setErr(errText(x)); } };
  useEffect(() => { void images(); }, [pid]);   // eslint-disable-line react-hooks/exhaustive-deps
  const reload = () => Promise.all([load(), images()]);
  useReturn(() => void reload());
  // a failed refresh is said above the scans; the scans and what was typed stay
  const Err = <TryAgain what={w && d ? "The scans below may be out of date." : "The scans could not be loaded."} err={err || werr} again={reload} />;
  if (!w || !d) return err || werr ? Err : <p className="muted">Loading…</p>;
  const here = d.studies.filter((s: any) => s.encounter_id === encounterId), open = new Set(w.studies.map((s) => s.study_id));
  const other = here.filter((s: any) => !open.has(s.study_id) && !["current", "resolved_no_images"].includes(s.read_status));   // to be read again, or without a picture
  const read = here.length > 0 && here.every((s: any) => ["current", "resolved_no_images"].includes(s.read_status));
  return <>
    {Err}
    <ScanReads words={w} studies={d.studies} encounterId={encounterId} reload={reload} late={["signed", "billed"].includes(w.status)} stale={notCurrent(w, ready, werr, null, false, "")} />
    {other.map((s: any) => <p key={s.study_id} data-testid="scan-other"><EyeTag eye={s.eye} /> <b>{kind(s.kind)}</b> <ReadPill s={s} /> <a className="btn" href={link(`/imaging?id=${s.study_id}`)}>{s.read_status === "outdated" ? "Read it again" : "Open it"}</a>{stored(s).length ? "" : " (no picture yet)"}</p>)}
    {!w.studies.length && <p data-testid="scans-done">{w.status === "cancelled" ? "This visit was cancelled. Its scans are on the patient's chart." : read ? "Every scan of this visit is read." : here.length ? "Nothing more to read on this page." : "This visit has no scans."} <a className="btn" href={link("/tasks")}>Back to Tasks</a></p>}
  </>;
}
