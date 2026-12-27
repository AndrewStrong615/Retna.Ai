"use client";
// The caller's work queue: orders, referrals, prescriptions to send, claims to review; for the front desk also the follow-ups to book,
// for a physician the images nobody has read (GET /imaging/unread: each leaves the list only when it is read) and the orders the
// staff still have open past their time, return visits nobody booked included (GET /tasks/overlooked: each leaves when they close it,
// book it or choose a new day).
import { useEffect, useRef, useState } from "react";
import { api, DEMO, errText, go, link, role } from "@/lib/api";
import { day, EYE, Msg, Shell } from "@/components/Shell";
import { callsChanged, DoctorCalls, justMoved, MOVED, moved, NewsBar, TASKS, WaitingCalls } from "@/components/Calls";
import { FollowUps } from "@/components/FollowUps";
import { KINDS } from "@/components/Imaging";
import { LanguageChip } from "@/components/Language";
import { byPatient, sameWords } from "@/lib/late";
import { TryAgain } from "@/components/TryAgain";

// Answered on the Claims page, which closes the task. The title is ASK in backend/app/claims.py.
const toClaims = (t: any) => t.kind === "claim-review" || t.title === "Confirm codes for a corrected claim";
// The scans left unread by one signed visit are one row: they are read together (/imaging?visit=...). A read that went out of date, and
// whatever was filed outside a visit, is opened on its own.
const visits = (some: any[]) => some.reduce((out: any[], s) => {
  if (!s.signed_visit || !s.encounter_id || s.read_outdated_at) return [...out, { ...s, scans: [] }];
  const same = out.find((x) => x.scans.length && x.encounter_id === s.encounter_id);
  if (same) { same.scans.push(s); return out; }
  return [...out, { ...s, scans: [s] }];
}, []);
type How = "done" | "waiting" | "not-done";
const ymd = (d: Date) => d.toLocaleDateString("en-CA");   // YYYY-MM-DD, local
const ASKED = ["order", "referral", "rx", "clinical", "letter", "call"];   // a physician must hear if it was not done
// A referral ends when its report is back (a physician then gets the task to read it), not when it was sent: that is Waiting.
type Words = Record<"button" | "ask" | "hint" | "saved" | "save", Record<How, string>>;
const REF: Words = {
  button: { done: "Report is back", waiting: "Waiting", "not-done": "No report" },
  ask: { done: "Who sent the report, and what does it say?", waiting: "What are you waiting for?", "not-done": "Why will no report come?" },
  hint: { done: "e.g. Dr. Lee, faxed today: no tear, return in 6 weeks", waiting: "e.g. sent to Dr. Lee, visit on the 14th", "not-done": "e.g. patient declined, or did not go" },
  saved: { done: "Closed. The report is on the physicians' list to read.", waiting: "Kept here until the day you chose.", "not-done": "Closed. The physicians have a task about it." },
  save: { done: "Report is back", waiting: "Keep waiting", "not-done": "Close without a report" },
};
const ANY: Words = {
  button: { done: "Done", waiting: "Waiting", "not-done": "Not done" },
  ask: { done: "What was done?", waiting: "What are you waiting for?", "not-done": "Why was it not done?" },
  hint: { done: "e.g. OCT taken today, in the chart", waiting: "e.g. machine down, booked for the 14th", "not-done": "e.g. patient declined" },
  saved: { done: "Closed, with what was done.", waiting: "Kept here until the day you chose.", "not-done": "Closed as not done." },
  save: { done: "Mark done", waiting: "Keep waiting", "not-done": "Mark not done" },
};
// An order ends with a result (blood test, MRI, scan). A physician gets a task to read it, unless the box is unticked.
const ORD: Words = {
  ...ANY,
  ask: { ...ANY.ask, done: "What was done, and what is the result?" },
  hint: { ...ANY.hint, done: "e.g. ESR 80, CRP 40, report attached", waiting: "e.g. blood drawn today, result due on the 14th" },
};
// The doctor's answer to a patient's call: the desk tells the patient.
const TELL: Words = {
  button: { done: "Patient told", waiting: "Try again later", "not-done": "Not reached" },
  ask: { done: "What did you tell them?", waiting: "What are you waiting for?", "not-done": "What did you try, and why did it not work?" },
  hint: { done: "e.g. told the daughter, coming at 2", waiting: "e.g. left a message, trying again at noon", "not-done": "e.g. called three times, no answer" },
  saved: { done: "Closed: the patient knows.", waiting: "Kept here.", "not-done": "Closed here. The doctors see the call again, with what you wrote." },
  save: { done: "Patient told", waiting: "Keep it", "not-done": "Tell the doctors" },
};
const words = (kind?: string) => (kind === "call" ? TELL : kind === "referral" ? REF : kind === "order" ? ORD : ANY);

export default function Tasks() {
  const [rows, setRows] = useState<any[]>([]);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [desk, setDesk] = useState(false);
  const [doctor, setDoctor] = useState(false), [tech, setTech] = useState(false);
  const [unread, setUnread] = useState<any[]>([]);
  const [unreadErr, setUnreadErr] = useState("");
  const [late, setLate] = useState<any[]>([]);
  const [lateErr, setLateErr] = useState("");
  const [fresh, setFresh] = useState<any[] | null>(null);   // a newer list, while a form is open: it waits for "Show"
  const [known, setKnown] = useState(false), [looked, setLooked] = useState(false);   // the tasks have come at least once; the other lists have answered
  const roles = useRef(false);   // whose page this is, is known
  const [stale, setStale] = useState("");   // the list could not be read again: says nothing about what was just saved
  const put = (x: any[]) => { now.current.rows = x; setRows(x); setFresh(null); setStale(""); setKnown(true); return x; };
  const loadUnread = () => api("/imaging/unread").then((x) => { setUnread(x); setUnreadErr(""); }).catch((x) => setUnreadErr(errText(x)));
  const loadLate = () => api("/tasks/overlooked").then((x) => { setLate(x); setLateErr(""); }).catch((x) => setLateErr(errText(x)));
  const load = (): Promise<any[] | void> => api("/tasks").then(put).catch((x) => setStale(errText(x))).finally(() => {
    // the role is known only after a request has settled: a new tab has no token until the session is refreshed
    roles.current = !!role(); setDesk(["frontdesk", "admin"].includes(role() ?? ""));
    setDoctor(role() === "provider"); setTech(role() === "technician");
    if (role() === "provider") return Promise.all([loadUnread(), loadLate()]).then(() => setLooked(true));
  });
  useEffect(() => void load(), []);
  const read = useRef(0);   // when this page itself last asked: an older answer of the sidebar's must not bring a closed task back
  const [open, setOpen] = useState<{ id: string; kind: string; how: How; text: string; on: string; urgent: boolean; files: File[]; result: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const now = useRef({ open, busy, rows }); now.current = { open, busy, rows };   // rows: set by put() as well, or the sidebar's equal answer, coming before the page is drawn, counts as a changed list and the next press is refused
  useEffect(() => {   // the sidebar reads the tasks every 20 seconds: an answer to a call must not wait for a reload. While a form is open nothing moves
    const news = (e: Event) => {
      const x = (e as CustomEvent).detail, n = now.current;
      if (n.busy || Date.now() - read.current < 3000) return;
      if (!roles.current && role()) return void load();   // a new tab whose first request failed: the lists of this role were never asked for
      if (JSON.stringify(x) === JSON.stringify(n.rows)) return setFresh(null);
      if (n.open) return setFresh(x);
      moved(); put(x);
    };
    addEventListener(TASKS, news); return () => removeEventListener(TASKS, news);
  }, []);
  // the task of the open form is not in the list any more: closed or changed by somebody else. What was typed is not thrown away in silence
  const over = (x: any[], failed = false) => { if (!open || x.some((t) => t.task_id === open.id)) return ""; setOpen(null); return ` This task is not open any more${failed ? ": it was probably saved, look at the patient's chart" : ""}.${open.text.trim() && open.text !== "Patient told" ? ` You had written: “${open.text.trim()}”` : ""}`; };
  const show = () => { const x = fresh ?? rows, gone = over(x); if (gone) setMsg({ text: gone.trim(), cls: "bad" }); moved(); put(x); };
  // "Try again" while a form is open: the newer list waits for "Show", like the sidebar's
  const again = () => !now.current.open ? load() : api("/tasks").then((x) => { if (!now.current.open) return void put(x); setStale(""); setFresh(JSON.stringify(x) === JSON.stringify(now.current.rows) ? null : x); }).catch((x) => setStale(errText(x)));
  // Every ending says what happened, and it stays on file (who, when, what). Waiting keeps the task here until a chosen day.
  const save = async () => {
    if (!open || busy) return;
    setBusy(true);
    let failed = "";
    try {
      // page after page; one that is already stored is not stored twice, so after a failure the same form can simply be sent again
      if (open.how === "done") for (const f of open.files) await api(`/tasks/${open.id}/report`, { raw: f, type: f.type });
      const r = await api<any>(`/tasks/${open.id}/done`, { body: { outcome: open.how, resolution: open.text, check_on: open.how === "waiting" ? open.on : undefined, ...(open.kind === "order" && open.how === "done" && !open.result && !open.files.length && { result_to_read: false }) } });
      setOpen(null); setMsg({ text: r.note ?? words(open.kind).saved[open.how] + (open.kind === "order" && open.how === "done" && open.result && role() !== "provider" ? " The result is on the physicians' list to read." : "") + (open.urgent && open.how === "waiting" && ASKED.includes(open.kind) && open.kind !== "call" && role() !== "provider" ? " It is urgent, so the physicians have been told." : ""), cls: "ok" });
    } catch (x: any) { failed = x?.status ? errText(x) : "No answer from the server."; setMsg({ text: failed, cls: "bad" }); }
    const x = await load(), gone = failed && x ? over(x, failed === "No answer from the server.") : "";
    if (gone) setMsg({ text: failed + gone, cls: "bad" });
    read.current = Date.now(); setBusy(false);
    if (open.kind === "call") callsChanged();
  };
  const today = ymd(new Date());
  const ahead = (days: number) => ymd(new Date(Date.now() + days * 864e5));
  const isToday = (t: any) => t.title === "Call the patient: come today";   // the server allows "later today" only
  const start = (t: any, how: How) => justMoved() ? setMsg({ text: MOVED, cls: "bad" }) : setOpen({ id: t.task_id, kind: t.kind, how, text: open?.id === t.task_id && open!.text !== "Patient told" ? open!.text : t.kind === "call" && how === "done" ? "Patient told" : "", on: t.kind === "call" ? (isToday(t) ? today : ahead(1)) : ahead(t.urgent ? 1 : 7), urgent: t.urgent, files: open?.id === t.task_id && open!.how === how ? open!.files : [], result: open?.id === t.task_id ? open!.result : true });   // the same form keeps its file input
  const urgent = rows.some((t) => t.urgent);   // then the tasks come before the other lists: nobody should have to scroll to one
  const toRead = (some: any[], title: string) => some.length > 0 && <section aria-label={title} data-testid="unread-images" style={{ marginBottom: 26 }}>
        <h2>{title}</h2>
        <p className="muted sm">Taken, sent or filed outside a visit, or left unread when their visit was signed. Each stays here until a physician records a read.</p>
        <div className="qlist">{visits(some).map((s) => s.scans.length ? (
          <div key={s.encounter_id} className="li"><div style={{ flex: 1, minWidth: 0 }}><b>{s.scans.length === 1 ? "1 scan" : `${s.scans.length} scans`} of one visit</b> {[...new Set(s.scans.map((x: any) => `${KINDS[x.kind] ?? x.kind} ${x.eye}`))].join(", ")}
            <div className="m"><a className="nmlink" style={{ fontWeight: 500 }} href={link(`/patient?id=${s.patient_id}`)}>{s.last_name}, {s.first_name}</a> · visit of {day(s.signed_visit)}, signed without a read</div></div>
            <div className="r"><button className="primary mini" aria-label={`Read ${s.scans.length === 1 ? "the scan" : `the ${s.scans.length} scans`} of ${s.last_name}, ${s.first_name}`} onClick={() => go(`/imaging?visit=${s.encounter_id}`)}>Read {s.scans.length > 1 ? s.scans.length : ""}</button></div></div>) : (
          <div key={s.study_id} className="li"><div style={{ flex: 1, minWidth: 0 }}><b>{KINDS[s.kind] ?? s.kind}</b> {EYE(s.eye)}
            <div className="m"><a className="nmlink" style={{ fontWeight: 500 }} href={link(`/patient?id=${s.patient_id}`)}>{s.last_name}, {s.first_name}</a> · {s.signed_visit ? `visit of ${day(s.signed_visit)}${s.read_outdated_at ? "" : ", signed without a read"}` : `filed ${day(s.created_at)}`}{s.read_outdated_at ? " · images changed after the read" : ""}{s.description ? ` · ${s.description}` : ""}{s.note ? `: ${s.note}` : ""}</div></div>
            <div className="r">{s.urgent && <span className="pill bad">urgent</span>}<button className="primary mini" aria-label={`Read ${KINDS[s.kind] ?? s.kind} ${s.eye} of ${s.last_name}, ${s.first_name}`} onClick={() => go(`/imaging?id=${s.study_id}`)}>Read</button></div></div>))}</div>
      </section>;
  const people = byPatient(late);
  const silent = (some: any[][], title: string) => some.length > 0 && <section aria-label={title} data-testid="overlooked" style={{ marginBottom: 26 }}>
        <h2>{title}</h2>
        <p className="muted sm">Still open with your staff after the day it was wanted or put off to. Ask them, or call the patient. Each leaves this list when they close it, book it or choose a new day.</p>
        <div className="qlist">{some.map((of) => (
          <div key={of[0].patient_id} className="li"><div style={{ flex: 1, minWidth: 0 }}>{sameWords(of).map(([t, ...more], i) => (
            <div key={t.task_id ?? t.recall_id} style={i ? { marginTop: 8 } : undefined}><b>{t.title}</b> {EYE(t.eye, t.title)} {t.urgent && <span className="pill bad">urgent</span>}
              <div className="m" style={{ whiteSpace: "pre-line" }}>{i === 0 && <><a className="nmlink" style={{ fontWeight: 500 }} href={link(`/patient?id=${t.patient_id}`)}>{t.last_name}, {t.first_name}</a> <LanguageChip p={t} /> · </>}
                {t.role === "frontdesk" ? "front desk" : t.role}{t.kind === "referral" && " · referral"} · {[t, ...more].map((x) => (x.due_on ? `overdue since ${x.due_on}` : `open since ${day(x.created_at)}`)).join(", ")}{t.detail && t.kind !== "rx" ? ` · ${t.detail}` : ""}</div></div>))}</div></div>))}</div>
      </section>;
  const others = <>
      {desk && <FollowUps />}
      <TryAgain what="Could not check for unread images." err={unreadErr} again={loadUnread} />
      {toRead(unread.filter((s) => !s.urgent), "Images and reports to read")}
      <TryAgain what="Could not check for overdue orders and return visits." err={lateErr} again={loadLate} />
      {silent(people.filter((x) => !x.some((t) => t.urgent)), "Overdue with the staff")}
  </>;
  const list = (
      <div className="qlist">
        {rows.length === 0 && (known || !stale) && <p className="empty">{known ? "No tasks waiting. New ones appear here when a visit is signed." : "Loading…"}</p>}
        {rows.map((t) => (
          <div key={t.task_id} className="li" style={{ flexWrap: "wrap" }}>
            <i className="sdot ready" style={{ margin: "5px 0 0" }} aria-hidden="true" />
            <div style={{ flex: "1 1 260px", minWidth: 0 }}><b>{t.title}</b> {EYE(t.eye, t.title)}
              <div className="m" style={{ whiteSpace: "pre-line", overflowWrap: "anywhere" }}>{t.patient_id ? <a className="nmlink" style={{ fontWeight: 500 }} href={link(`/patient?id=${t.patient_id}`)}>{t.last_name}, {t.first_name}</a> : "System"} <LanguageChip p={t} /> · {t.due_on ? `${t.due_on < today ? "overdue since" : "due"} ${t.due_on}` : `since ${day(t.created_at)}`}{t.detail ? ` · ${t.detail}` : ""}</div>
              {t.wait && <p className="bad" role="alert" data-testid="wait" style={{ margin: "4px 0 0" }}><b>WAIT, ask the doctor before it is called in.</b> New on the chart since it was ordered: {t.wait}</p>}</div>
            <div className="r">
              {t.urgent && <span className="pill bad">urgent</span>}<span className="pill">{t.kind}</span>
              {(t.kind === "follow-up" || t.title.startsWith("Call the patient: come")) && <button className="mini" aria-label={`Book ${t.last_name}, ${t.first_name}`} onClick={() => go(t.call_id ? `/schedule?call=${t.call_id}&task=${t.task_id}` : "/schedule")}>Book</button>}
              {t.paper_id && <button className="primary mini" aria-label={`Open the paper of ${t.last_name}, ${t.first_name}`} onClick={() => go(`/paper?id=${t.paper_id}`)}>Open paper</button>}
              {t.letter_id && <button className="primary mini" aria-label={`Open the letter of ${t.last_name}, ${t.first_name}`} onClick={() => go(`/letter?id=${t.letter_id}`)}>Open letter</button>}
              {t.title.startsWith("Take-home page is out of date") && <button className="primary mini" aria-label={`Open the take-home page of ${t.last_name}, ${t.first_name}`} onClick={() => go(`/summary?id=${t.encounter_id}`)}>Open page</button>}
              {t.kind === "claim-rejected" && <button className="mini" onClick={() => go("/claims")}>Claims</button>}
              {toClaims(t) ? <button className="primary mini" onClick={() => go("/claims")}>{t.kind === "claim-review" ? "Review" : "Answer"}</button> : <>
                {(["not-done", "waiting", "done"] as How[]).filter((h) => h === "done" ? t.kind !== "letter" : h !== "not-done" || ASKED.includes(t.kind)).map((h) => (
                  <button key={h} className={(h === "done" ? "primary " : "") + "mini"} aria-label={`${words(t.kind).button[h]}… ${t.title}${t.kind === "call" ? `, ${t.first_name} ${t.last_name}` : ""}`} aria-expanded={open?.id === t.task_id && open!.how === h} onClick={() => start(t, h)}>{words(t.kind).button[h]}…</button>))}</>}
            </div>
            {open?.id === t.task_id && <form style={{ flexBasis: "100%" }} className="row" onSubmit={(e) => { e.preventDefault(); void save(); }}>
              <label style={{ flex: "1 1 240px" }}>{t.kind === "call" && <b>{t.first_name} {t.last_name}: </b>}{words(t.kind).ask[open!.how]}<input key={open!.how} autoFocus required minLength={2} maxLength={500} value={open!.text} placeholder={words(t.kind).hint[open!.how]} onChange={(e) => setOpen({ ...open!, text: e.target.value })} /></label>
              {open!.how === "waiting" && <label>Check again on{t.kind === "call" ? (isToday(t) ? " (today)" : " (within 3 days)") : open!.urgent ? " (within 7 days)" : ""}<input type="date" required min={today} max={t.kind === "call" ? (isToday(t) ? today : ahead(3)) : ahead(open!.urgent ? 7 : 180)} value={open!.on} onChange={(e) => setOpen({ ...open!, on: e.target.value })} /></label>}
              {open!.how === "done" && ["referral", "order"].includes(t.kind) && !DEMO && <label>The report itself (PDF or photos; check the name on it)<input type="file" multiple accept="application/pdf,image/jpeg,image/png" onChange={(e) => setOpen({ ...open!, files: Array.from(e.target.files ?? []) })} /></label>}
              {open!.how === "done" && t.kind === "order" && role() !== "provider" && <label className="row"><input type="checkbox" checked={open!.result} onChange={(e) => setOpen({ ...open!, result: e.target.checked })} /> A physician still has to read the result (untick only if there is no result)</label>}
              <button className="primary mini" disabled={busy}>{busy ? "Saving..." : words(t.kind).save[open!.how]}</button>
              <button type="button" className="mini" onClick={() => { setOpen(null); if (fresh) { moved(); put(fresh); } }}>Back</button>
            </form>}
          </div>))}
      </div>);
  return (
    <Shell crumb={<b>Tasks</b>}>
      <div className="ph"><div><h1>Tasks</h1><div className="sub">{desk || !(rows.length + unread.length + people.length) ? "Made" : `${rows.length + unread.length + people.length} task${rows.length + unread.length + people.length === 1 ? "" : "s"} for you · made`} by signed visits and the system</div></div></div>
      <Msg m={msg} />
      <TryAgain what="Could not refresh the tasks." err={stale} again={again} />
      {doctor && known && !looked && <p className="muted sm" role="status">Looking for unread images and overdue orders…</p>}
      {!DEMO && doctor && <DoctorCalls answered={load} hold={!!open} />}
      {fresh && open && (() => { const w = fresh.find((t) => t.task_id === open.id)?.wait, isNew = w && w !== rows.find((t) => t.task_id === open.id)?.wait;   // the open form is about a drug that the chart has just ruled out
        return <NewsBar up={doctor} hot={!!isNew} onShow={show}>{isNew ? <b>WAIT, ask the doctor before it is called in. {w}</b> : "The tasks have changed"}</NewsBar>; })()}
      {silent(people.filter((x) => x.some((t) => t.urgent)), "Urgent and overdue with the staff")}
      {toRead(unread.filter((s) => s.urgent), "Urgent: images and reports to read")}
      {/* keys: moving the lists keeps what is being typed in them */}
      {(urgent ? ["tasks", "calls", "others"] : ["calls", "others", "tasks"]).map((k) => k === "others" ? <div key={k}>{others}</div>
        : k === "calls" ? <div key={k}>{!DEMO && (desk || tech) && <WaitingCalls hold={!!open} />}</div>
        : <div key={k} style={{ marginBottom: 26 }}>{!urgent && (desk || unread.length + late.length > 0) && <h2>Other tasks</h2>}{list}</div>)}
    </Shell>
  );
}
