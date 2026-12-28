"use client";
// A patient's phone call to the doctor and the answer back (backend app/calls.py, which decides everything: what goes first, whose patient, the drug check).
// TakeCall: the front desk's box on the patient's page. DoctorCalls: the doctor's cards, one press each, on Tasks and on the chart. WaitingCalls: the desk sees
// what nobody has answered yet. CallHistory: every call with its answers, on the chart.
import { useEffect, useRef, useState } from "react";
import { api, claim, errText, link, role } from "@/lib/api";
import { askBeforeLeaving } from "@/lib/keys";
import { clock, dateWords, minsSince, span } from "@/lib/time";
import { whenFree } from "@/lib/urgent";
import { AskChart } from "./encounter/AskChart";
import { LanguageChip } from "./Language";
import { TryAgain } from "@/components/TryAgain";

type Med = { med_id: string; line: string; use?: string; alerts: { severity: string; message: string }[] };
type Call = { given?: string[]; call_id: string; patient_id: string; first_name: string; last_name: string; said: string; words: string[]; urgent: boolean; first: boolean; state: string; taken_at: string; taken_by_name: string; call_back: string | null; whose: string | null; mine: boolean;
  ordered: { med_id: string; line: string; sent: boolean }[]; starts_at: string | null; booking: string | null; came: boolean; answer_id: string | null; answer: string | null; doctor: string | null; answered_by: string | null; answered_at: string | null; answer_words: string | null; not_told: string | null;
  beside?: { visit: { date_of_service: string; doctor: string; assessment: string | null } | null; next: { starts_at: string; reason: string | null; doctor: string } | null; treatments: { name: string; drug: string | null; eye: string; ago: string }[]; medicines: Med[]; allergies: string[]; problems: string[] } };
// The sidebar has read the open calls again; whoever changed one asks it to look at once.
export const CALLS = "aetheris:calls";
export const TASKS = "aetheris:tasks";   // the sidebar has read the open tasks again (detail: the rows)
export const callsChanged = () => dispatchEvent(new Event(CALLS));

export const ANSWER: Record<string, string> = { today: "come today", week: "come this week", refill: "refill ordered", line: "answered", callback: "will call the patient", spoke: "spoke with the patient", booked: "the booking is fine", mistake: "not this patient's call", again: "asked again" };
const age = (s: string) => { const m = minsSince(s) ?? 0; return m < 1 ? "just now" : m < 48 * 60 ? `${span(m)} ago` : `${Math.floor(m / 1440)} days ago`; };
const at = (s: string) => `${dateWords(new Date(s).toLocaleDateString("en-CA"))}, ${clock(s)}`;
// No answer, or the server stumbled: nobody knows whether it arrived. What is sent again carries the same id, so it is never two.
const unknown = (x: any) => !x?.status || x.status >= 500;
async function surely<T>(path: string, body: any): Promise<T> {
  for (let n = 0; ; n++) try { return await api<T>(path, { body, own: 6000 }); } catch (x) { if (n === 1 || !unknown(x)) throw x; await new Promise((r) => setTimeout(r, 1200)); }
}
const Why = ({ c }: { c: { words: string[]; urgent: boolean } }) => <>{c.urgent && !c.words.some((w) => !w.startsWith("treated ")) && <span className="chip bad">eye problem</span>}{c.words.map((w) => <span key={w} className="chip bad">{w}</span>)}</>;

/** The button that was pressed is gone or was disabled: the keyboard goes on from here, unless somebody is typing already. */
const focusOn = (e: HTMLElement | null) => { if (!document.activeElement || document.activeElement === document.body) e?.focus(); };
// A list changed on the screen a moment ago: a press that comes right after may have been meant for what stood there before (another patient, another button).
let changedAt = -Infinity;
export const moved = () => { changedAt = performance.now(); };
export const justMoved = () => performance.now() - changedAt < 700;
export const MOVED = "The list changed in this moment, so nothing was sent. Check the name and press again.";
/** What is new, at the bottom of the window: it pushes nothing away under a finger. */
export const NewsBar = ({ children, hot, up, onShow }: { children: React.ReactNode; hot?: boolean; up?: boolean; onShow?: () => void }) =>
  <div className={"news" + (hot ? " hot" : "") + (up ? " up" : "")} role="status" data-testid="new-calls"><span>{children}</span>{onShow && <button className="mini" onClick={onShow}>Show</button>}</div>;

// ---------- taking a call ----------

export function TakeCall({ pid, phone, calls, onSaved }: { pid: string; phone: string | null; calls: any[]; onSaved: () => unknown }) {
  const [said, setSaid] = useState(""), [other, setOther] = useState("");
  const [why, setWhy] = useState<string[]>([]), [treated, setTreated] = useState<string | null>(null), [busy, setBusy] = useState(false), [lost, setLost] = useState(false), [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const id = useRef(""), wait = useRef(false), text = useRef(""), box = useRef<HTMLInputElement>(null), held = useRef(new Set<string>()); text.current = said;
  const { rows, err, load } = useCalls(`/calls?brief=true&patient_id=${pid}`, () => held.current.size > 0);
  const known = useRef<string | null>(null);   // sent, answered or taken off, here or elsewhere: the chart is read again
  useEffect(() => { if (!rows) return; const now = String(rows.map((c) => [c.call_id, c.answer_id])); if (known.current !== null && known.current !== now) void onSaved(); known.current = now; }, [rows]);
  useEffect(() => askBeforeLeaving(() => (text.current.trim() ? "The patient's call is not sent to the doctor yet. Leave anyway?" : "")), []);
  useEffect(() => {
    if (!said.trim()) { setTreated(null); return setWhy([]); }
    let on = true;
    const t = setTimeout(() => api<{ first: string[]; treated: string | null }>(`/patients/${pid}/calls/check`, { body: { said: said.slice(0, 500) }, background: true }).then((r) => { if (on) { setWhy(r.first); setTreated(r.treated); } })
      .catch(() => { if (on) setWhy([]); }), 300);   // the server looks again when it is saved
    return () => { on = false; clearTimeout(t); };
  }, [said, pid]);
  const saved = (c: { urgent: boolean; words: string[] }) => {
    const over = c.urgent && wait.current ? ` Put first because of: ${c.words.join(", ")}.` : "";
    id.current = ""; setSaid(""); setOther(""); setWhy([]); setTreated(null); setLost(false);
    setMsg(c.urgent ? { cls: "bad", text: `On top of the doctors' lists now.${over} Tell a doctor yourself as well if nobody answers within a few minutes.` } : { cls: "ok", text: "On the doctors' list. Their answer comes back as a task for the front desk." });
  };
  const send = async (canWait: boolean) => {
    if (busy || said.trim().length < 3 || said.length > 500) return;
    if (!lost) { id.current = crypto.randomUUID(); wait.current = canWait; }   // not known whether it arrived: the same call again
    setBusy(true); setMsg(null);
    try { saved(await surely<Call>(`/patients/${pid}/calls`, { call_id: id.current, said, phone: other.trim() || null, can_wait: wait.current })); }
    catch (x) {
      setLost(unknown(x));   // the boxes stay as they were sent until it is known
      setMsg({ cls: "bad", text: unknown(x) ? "No answer from the server, so it is not known yet whether the doctors have this call. Press Send again: it is never sent twice. If it is urgent, tell a doctor yourself now." : `Not sent: ${errText(x)}` });
    }
    setBusy(false); callsChanged(); await load();
  };
  const arrived = lost && (calls.find((c) => c.call_id === id.current) ?? rows?.find((c) => c.call_id === id.current));   // it had been saved after all
  useEffect(() => { if (arrived) saved(arrived); }, [arrived]);
  const shut = busy || lost, was = useRef(false);
  useEffect(() => { if (was.current && !shut) focusOn(box.current); was.current = shut; }, [shut]);
  const off = busy || said.trim().length < 3 || said.length > 500;
  const waits = rows ?? calls.filter((c) => c.state !== "answered"), told = calls.filter((c) => c.state === "answered" && c.answer && c.answer !== "mistake" && !waits.some((w) => w.call_id === c.call_id) && (minsSince(c.answered_at) ?? 9e9) < 12 * 60);
  return (
    <section className="box takecall" aria-labelledby="tc-h" data-testid="take-call"><h3 id="tc-h">Patient called</h3>
      <form onSubmit={(e) => { e.preventDefault(); void send(false); }}>
        <label>What do they say?<input ref={box} value={said} autoComplete="off" placeholder="e.g. right eye hurts since last night" disabled={shut} onChange={(e) => { setSaid(e.target.value); setMsg(null); }} /></label>
        {said.length > 500 && <p className="bad" role="alert">Too long by {said.length - 500} letters: shorten it, so that nothing is cut off.</p>}
        {why.length > 0 ? <p className="tellnow" role="alert" data-testid="tell-now"><b>Tell the doctor now:</b> {[...why, ...(treated ? [treated] : [])].join(", ")}</p>
          : treated && <p className="m" data-testid="treated-lately">This patient was {treated}: anything about the eye goes first.</p>}
        <div className="row"><label className="num">Call back at<input type="tel" value={other} maxLength={40} autoComplete="off" placeholder={phone ?? "no number on the chart"} disabled={shut} onChange={(e) => setOther(e.target.value)} /></label>
          <span className="row sendas">{lost ? <button className="primary" disabled={busy}>{busy ? "Sending…" : "Send again"}</button> : <>
            {!why.length && <button type="button" disabled={off} onClick={() => void send(true)}>Can wait (refill, booking, papers)</button>}
            <button className="primary" disabled={off}>{busy ? "Sending…" : why.length ? "Send to the doctor" : "Eye problem: put it first"}</button></>}</span></div>
      </form>
      {msg && <p className={"msg " + msg.cls} role="status">{msg.text}</p>}
      <TryAgain what="Could not check what became of the calls below." err={err} again={() => load()} />
      {waits.map((c) => <Waiting key={c.call_id} c={c} say={(text) => setMsg({ cls: "bad", text })} hold={(on) => { if (on) held.current.add(c.call_id); else held.current.delete(c.call_id); }} done={() => load(false, c.call_id)} />)}
      {told.map((c) => <div key={c.call_id} className="waitcall" data-testid="told-call"><div>“{c.said}”</div><div className="m"><b>{c.doctor} has answered: {[c.answer !== "line" && ANSWER[c.answer], c.answer_words && `“${c.answer_words}”`].filter(Boolean).join(", ")}</b> ({age(c.answered_at)})</div></div>)}
    </section>);
}

/** One open call as the staff see it: who has it and for how long. Written on the wrong chart, it can be taken off until a doctor has answered. */
function Waiting({ c, name, done, hold, say }: { c: any; name?: React.ReactNode; done: () => unknown; hold: (on: boolean) => void; say: (why: string) => void }) {
  const [why, show] = useState<string | null>(null), setWhy = (w: string | null) => { hold(w !== null); show(w); }, [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const off = async () => { setBusy(true); try { await api(`/calls/${c.call_id}/mistake`, { body: { reason: why } }); setWhy(null); setErr(""); callsChanged(); } catch (x) { setErr(errText(x)); if (!unknown(x)) say(`${c.first_name} ${c.last_name}: this call was not taken off. ${errText(x)}`); } setBusy(false); await done(); };   // the row itself may go: a doctor has just answered
  useEffect(() => () => hold(false), []);
  return <div className={"waitcall" + (c.first ? " first" : "")} data-testid="waiting-call">
    <div>{name && <>{name} · </>}“{c.said}” <Why c={c} /></div>
    <div className="m">{c.state === "told" ? <b>{c.doctor}: {ANSWER[c.answer]}. The patient has not been told: it stands in the front desk&apos;s tasks.</b> : c.state === "callback" ? <>{c.doctor} will call the patient ({age(c.answered_at)})</> : c.answer === "again" ? <><b>Asked again.</b> {c.answer_words}</> : <b>No doctor has answered yet</b>} · called {age(c.taken_at)}
      {!c.answer && why === null && <> <button className="link" onClick={() => setWhy("")}>Not this patient…</button></>}</div>
    {why !== null && <form className="row" onSubmit={(e) => { e.preventDefault(); void off(); }}><label style={{ flex: "1 1 200px" }}>Why does this call not belong here?<input autoFocus required minLength={3} maxLength={300} value={why} onChange={(e) => setWhy(e.target.value)} /></label>
      <button className="mini" disabled={busy}>Take it off</button><button type="button" className="mini" onClick={() => setWhy(null)}>Back</button></form>}
    {err && <p className="bad" role="alert">{err}</p>}
  </div>;
}

const same = (a: Call[] | null, b: Call[] | null) => JSON.stringify(a) === JSON.stringify(b);
/** The open calls, read again every 20 seconds. busy(): somebody is in the middle of an answer. Then nothing on the screen moves or changes: the newer list waits as `fresh` until show(). */
function useCalls(path: string, busy = () => false) {
  const [rows, setRows] = useState<Call[] | null>(null), [fresh, setFresh] = useState<Call[] | null>(null), [err, setErr] = useState(""), sent = useRef(0), running = useRef(0), shown = useRef<Call[] | null>(null);
  const put = (got: Call[]) => { if (shown.current && !same(shown.current, got)) moved(); shown.current = got; setRows(got); };
  const hold = useRef(busy); hold.current = busy;
  // own: the call this page has just changed. Its card changes or goes, whatever else is held
  const load = async (background = false, own?: string) => {
    const n = ++sent.current;
    running.current++;
    try {
      const got = await api<Call[]>(path, { background });
      if (n !== sent.current) return;
      await new Promise<void>((go) => whenFree(() => { go(); if (n !== sent.current) return; setErr("");
        if (own && shown.current) put(shown.current.flatMap((c) => (c.call_id === own ? got.filter((x) => x.call_id === own) : [c])));
        if (!shown.current || !hold.current() || same(shown.current, got)) { setFresh(null); return put(got); }
        setFresh(got); }));
    } catch (x) { if (n === sent.current) setErr(errText(x)); }
    finally { running.current--; }
  };
  const show = () => { if (fresh) put(fresh); setFresh(null); };
  // an answer that was saved counts at once, also when the list cannot be read right now
  const patch = (id: string, now: any) => { sent.current++; if (shown.current) put(shown.current.flatMap((c) => (c.call_id !== id ? [c] : now.state === "answered" ? [] : [{ ...c, ...now }]))); };
  useEffect(() => {
    void load();
    const t = setInterval(() => { if (!running.current) void load(true); }, 20000), back = () => { if (document.visibilityState === "visible") void load(true); };
    addEventListener("focus", back);
    return () => { sent.current++; clearInterval(t); removeEventListener("focus", back); };
  }, [path]);
  return { rows, fresh, show, err, load, patch, shown };
}

/** The front desk's Tasks page: what no doctor has answered. */
export function WaitingCalls({ hold }: { hold: boolean }) {   // hold: a form is open below, nothing may push it away
  const own = useRef(new Set<string>()), { rows, err, load } = useCalls("/calls?brief=true", () => hold || own.current.size > 0);
  useEffect(() => { if (!hold && rows) void load(true); }, [hold]);
  const [said, say] = useState("");
  const bad = <><TryAgain what="Could not check for calls that wait for a doctor." err={err} again={() => load()} />{said && <p className="bad" role="alert">{said}</p>}</>;
  if (!rows?.length) return bad;
  return <section aria-label="Calls that wait for a doctor" className="calls" style={{ marginBottom: 26 }}><h2>Calls that wait for a doctor</h2>{bad}
    {rows.map((c) => <Waiting key={c.call_id} c={c} say={say} hold={(on) => { if (on) own.current.add(c.call_id); else own.current.delete(c.call_id); }} done={() => load(false, c.call_id)} name={<><a className="nmlink" href={link(`/patient?id=${c.patient_id}`)}>{c.last_name}, {c.first_name}</a> <LanguageChip p={c as any} /></>} />)}</section>;
}

// ---------- the doctor's answer ----------

type Sent = { answer_id: string; answer: string; answer_words: string | null; refills?: { med_id: string; line: string }[] };
/** again: an answered call of this chart, to be answered anew (from the history below). */
export function DoctorCalls({ patient, answered, hold, again }: { patient?: string; answered?: () => unknown; hold?: boolean; again?: Call | null }) {
  const text = useRef<Record<string, string>>({});   // what is typed and not sent, by call
  const at = useRef<Record<string, "pick" | "sent" | "ask" | undefined>>({});    // cards in the middle of something: a refill being chosen; an answer on its way or not known to have arrived
  const busy = () => !!hold || Object.values(at.current).some(Boolean) || Object.values(text.current).some((t) => t.trim());
  const { rows, fresh, show, err, load, patch, shown } = useCalls("/calls" + (patient ? `?patient_id=${patient}` : ""), busy);
  const lostIds = useRef<Record<string, string[]>>({});    // answers of this page that got no reply, by call
  const all = useRef<HTMLElement>(null);
  const [mine, setMine] = useState<Record<string, { c: Call; now: Sent; change?: boolean }>>({});   // answered here: stays as one line with "Change", so that a slip of the finger can be put right
  const [note, setNote] = useState<{ id: string; text: string } | null>(null);   // why a press did nothing, when its card is gone (another doctor was faster)
  const [fold, setFold] = useState<boolean | null>(null);
  const unsure = useRef(false);   // a refill was taken back and no reply came: until the list has been read again
  const epochs = useRef<Record<string, number>>({});   // a card whose old message is over is drawn anew
  useEffect(() => { unsure.current = false; }, [rows]);
  useEffect(() => askBeforeLeaving(() => (Object.values(at.current).includes("sent") ? "It is not known yet whether your answer to a patient's call has arrived. Leave anyway?" : unsure.current ? "It is not known yet whether the refill was taken back. Leave anyway?" : Object.values(text.current).some((t) => t.trim()) ? "Your answer to a patient's call is not sent yet. Leave anyway?" : "")), []);
  const one = async (id: string) => (await api<Call[]>(`/calls?call_id=${id}`))[0];   // one call as it stands now, answered or not
  const [opening, setOpening] = useState("");
  /** An answered call becomes a card again, as it stands NOW: another doctor may have answered it since. */
  const reopen = async (id: string) => { setOpening(id); try { const c = await one(id); if (c?.answer) { moved(); setNote(null); setMine((m) => ({ ...m, [id]: { c, now: c as any, change: true } })); } } catch (x) { setNote({ id, text: `Could not open that call: ${errText(x)}` }); } setOpening(""); };
  useEffect(() => { if (again) void reopen(again.call_id); }, [again]);
  const shut = (id: string) => { delete text.current[id]; delete at.current[id]; delete lostIds.current[id]; };
  const stood = useRef((_: string): string | null | undefined => null);   // the answer a card was drawn with
  stood.current = (id) => (mine[id]?.change ? mine[id].now.answer_id : shown.current?.find((c) => c.call_id === id)?.answer_id);
  /** With every new list the green lines are read again too: the call may have been asked again, or answered by somebody else, and a refill may have ended. */
  const lines = useRef(mine); lines.current = mine;
  useEffect(() => {
    const asked = Object.fromEntries(Object.values(lines.current).filter((x) => !x.change).slice(0, 50).map((x) => [x.c.call_id, x.now.answer_id])), ids = Object.keys(asked);
    if (rows && ids.length) void api<Call[]>(`/calls?${ids.map((id) => `call_id=${id}`).join("&")}`, { background: true }).then((got) => whenFree(() => setMine((m) => {
      const over = ids.filter((id) => m[id] && !m[id].change && m[id].now.answer_id === asked[id] && got.find((c) => c.call_id === id)?.answer_id !== m[id].now.answer_id);
      if (over.length && busy()) return m;      // nothing moves while something is typed
      if (over.length) moved();
      return Object.fromEntries(Object.entries(m).filter(([id]) => !over.includes(id)).map(([id, x]) => { const c = got.find((g) => g.call_id === id); return [id, c && !x.change && c.answer_id === x.now.answer_id ? { ...x, c } : x]; }));
    })), () => { /* the next look tries again */ });
  }, [rows]);
  /** The call has changed on the server while it was not known whether an answer of this page had arrived: it had, or somebody else was faster. */
  const settle = async (id: string) => {
    try {
      const c = await one(id), ours = lostIds.current[id];
      if (!c || !ours || at.current[id] !== "sent" || c.answer_id === stood.current(id)) return;   // nothing has arrived yet: the card and its message stay
      const came = c.given?.some((g) => ours.includes(g));
      if (c.answer_id && ours.includes(c.answer_id)) { shut(id); setNote(null); if (c.state === "answered") { moved(); setMine((m) => ({ ...m, [id]: { c, now: c as any } })); } patch(id, c); }
      else if (c.state === "answered" || came) { const t = text.current[id]?.trim(); shut(id); if (c.state !== "answered" && t) text.current[id] = t; epochs.current[id] = (epochs.current[id] ?? 0) + 1; setNote({ id, text: `${c.first_name} ${c.last_name}: ${came ? "your answer did arrive, but" : "your answer did not arrive."} ${c.answer === "again" ? "the call was asked again since" : `${c.doctor} has answered this call meanwhile (${ANSWER[c.answer!] ?? ""})`}.${c.ordered?.length ? ` Refill ordered: ${c.ordered.map((o) => o.line).join("; ")}.` : ""}${t && !came && c.state === "answered" ? ` You had written: “${t}”` : ""}` }); patch(id, c); }
      else return;
      void load(true);
    } catch { /* the next look tries again */ }
  };
  useEffect(() => { const t = setInterval(() => Object.keys(lostIds.current).forEach((id) => void settle(id)), 8000); return () => clearInterval(t); }, []);
  if (err && !rows) return <TryAgain what="Could not check for patients' calls." err={err} again={() => load()} />;
  const open = rows ?? [], gone = Object.values(mine).filter((x) => !open.some((c) => c.call_id === x.c.call_id));
  const lost = note && !open.some((c) => c.call_id === note.id) ? note.text : "";
  const news = (fresh ?? []).filter((c) => !open.some((o) => o.call_id === c.call_id)), hot = news.find((c) => c.first);
  const bar = fresh ? <NewsBar hot={!!hot} onShow={() => showAll()}>{hot ? <b>New urgent call: {hot.last_name}, {hot.first_name}</b> : news.length ? `${news.length} new call${news.length > 1 ? "s" : ""}` : "The calls have changed"}</NewsBar>
    : err ? <NewsBar hot>Could not refresh the calls: {err}</NewsBar> : null;
  if (!open.length && !gone.length && !lost) return bar;
  const name = (c: Call) => `${c.first_name} ${c.last_name}`;
  const showAll = () => {
    const off = open.filter((c) => (text.current[c.call_id]?.trim() || at.current[c.call_id]) && !fresh!.some((x) => x.call_id === c.call_id));   // answered elsewhere while something was going on here
    const sure = off.filter((c) => at.current[c.call_id] !== "sent"), t = (c: Call) => text.current[c.call_id]?.trim();
    off.filter((c) => at.current[c.call_id] === "sent").forEach((c) => void settle(c.call_id));   // was it this page's own answer? The server knows
    if (sure.length) setNote({ id: sure[0].call_id, text: sure.map((c) => `${name(c)}'s call is not open any more${t(c) ? `, so “${t(c)}” was not sent` : ": nothing was sent"}.`).join(" ") });
    sure.forEach((c) => shut(c.call_id)); if (sure.length === off.length) show(); setTimeout(() => focusOn(all.current));
  };
  const card = (c: Call, was?: Sent) => <Card key={`${c.call_id} ${epochs.current[c.call_id] ?? 0}`} unsure={() => { unsure.current = true; }} c={c} was={was} chart={!!patient} twin={open.some((x) => x !== c && x.patient_id === c.patient_id)} text={text.current} at={at.current} lostIds={lostIds.current}
    keep={was && (() => { shut(c.call_id); moved(); setMine((m) => ({ ...m, [c.call_id]: { ...m[c.call_id], change: false } })); })}
    done={async (now, what) => {
      const id = c.call_id;
      setNote(what?.failed ? { id, text: what.failed } : null);
      if (now) {
        if (what?.only === "refill") setMine((m) => (m[id] ? { ...m, [id]: { ...m[id], c: { ...m[id].c, ordered: now.ordered } } } : m));   // an order taken back: the call itself stands as it is
        else { shut(id); setMine(({ [id]: _, ...rest }) => (now.state === "answered" ? { [id]: { c: { ...c, ...now }, now }, ...rest } : rest)); }   // "I will call": the call is still open
        patch(id, now);
      }
      callsChanged(); await load(false, id);
      if ((what?.failed || what?.only && !now) && was) { try { const n = await one(id); if (n) setMine((m) => (m[id] ? { ...m, [id]: { ...m[id], c: n, now: n as any } } : m)); } catch { /* the message on the card stands */ } }   // the next press answers what stands there now
      else if (what?.failed && !shown.current?.some((x) => x.call_id === id)) shut(id);   // its card is gone, and what was typed stands in the note
      if (now) await answered?.();
    }} />;
  const line = (x: (typeof gone)[0]) => <Answered key={x.c.call_id} c={x.c} now={x.now} busy={opening === x.c.call_id} change={() => void reopen(x.c.call_id)} />;
  const changing = gone.filter((x) => x.change), told = gone.filter((x) => !x.change);
  const near = (c: Call) => !!patient || c.first || c.mine, ours = open.filter(near), others = open.filter((c) => !near(c));
  return (
    <section ref={all} tabIndex={-1} aria-label="Patients' calls" className="calls" data-testid="calls"><h2>{patient ? "The patient called" : "Patients' calls"}</h2>
      {bar}
      {lost && <p className="msg bad" role="alert">{lost}</p>}
      {changing.map((x) => card({ ...x.c, first: false, state: "answered" }, x.now))}
      {told.slice(0, 2).map(line)}
      {told.length > 2 && <details><summary>{told.length - 2} more answered just now</summary>{told.slice(2).map(line)}</details>}
      {ours.map((c) => card(c))}
      {others.length > 0 && <details open={fold ?? !ours.length} onToggle={(e) => setFold(e.currentTarget.open)}><summary>{others.length} of other doctors&apos; patients</summary>{others.map((c) => card(c))}</details>}
    </section>);
}

function Answered({ c, now, change, busy }: { c: Call; now: Sent; change: () => void; busy: boolean }) {
  const line = useRef<HTMLDivElement>(null);
  useEffect(() => focusOn(line.current), []);
  // stands: every refill that goes out, also one of an earlier answer whose reply was lost
  const stands = c.ordered ?? [], off = (now.refills ?? []).filter((r) => !stands.some((o) => o.med_id === r.med_id || o.line === r.line)), list = (r: { line: string }[]) => r.map((x) => x.line).join("; ");
  const what = [now.answer !== "refill" && ANSWER[now.answer], stands.length > 0 && `refill ordered: ${list(stands)}`, off.length > 0 && `this refill does not go out any more: ${list(off)}`].filter(Boolean).join(", ") || ANSWER[now.answer];
  return <div ref={line} tabIndex={-1} className="answered" role="status" data-testid="answered-call"><span>✓ <b>{c.last_name}, {c.first_name}</b>: {what}{now.answer_words ? `, “${now.answer_words}”` : ""}.{now.answer === "spoke" || now.answer === "booked" && !now.answer_words ? "" : " The front desk tells the patient."}</span> <button className="link" disabled={busy} aria-label={`Change the answer for ${c.first_name} ${c.last_name}`} onClick={change}>Change</button></div>;
}

const first = (number: string) => (number.match(/\+?\d[\d\s().-]{5,}/)?.[0] ?? number).replace(/[^\d+]/g, "");   // "555-0142, after 5 555-0199": the first one is dialled
type Done = (now?: any, what?: { failed?: string; only?: "refill" }) => Promise<void>;
function Card({ c, was, unsure, keep, chart, twin, text, at: working, lostIds, done }: { unsure: () => void; lostIds: Record<string, string[]>; c: Call; was?: Sent; keep?: () => void; chart: boolean; twin: boolean; text: Record<string, string>; at: Record<string, "pick" | "sent" | "ask" | undefined>; done: Done }) {
  const [words, setWords] = useState(text[c.call_id] ?? ""), [pick, setPick] = useState<string[] | null>(null), [busy, setBusy] = useState(""), [err, setErr] = useState("");
  const last = useRef({ what: "", id: "" }), top = useRef<HTMLElement>(null), pressed = useRef(false);
  useEffect(() => { if (was) top.current?.focus(); }, []);
  useEffect(() => { if (pressed.current && !busy) focusOn(top.current); pressed.current = !!busy; }, [busy]);
  const asks = `ask ${c.call_id}`;      // the question box of this card is in use: nothing moves, as with a refill being chosen
  const b = c.beside, name = `${c.first_name} ${c.last_name}` + (twin ? `, “${c.said}”` : ""), stops = (m: Med) => m.alerts.filter((a) => a.severity === "stop").map((a) => a.message);
  const listed = b?.medicines ?? [], coming = (m: Med) => c.ordered?.some((o) => o.med_id === m.med_id || o.line === m.line), meds = listed.filter((m) => !coming(m));
  const choose = (p: string[] | null) => { if (!p !== !pick) moved(); setPick(p); if (working[c.call_id] !== "sent") working[c.call_id] = p ? "pick" : undefined; };      // an answer that may have arrived stays "sent" until that is known
  const chosen = meds.filter((m) => pick?.includes(m.med_id)), only = meds.length === 1 && !stops(meds[0]).length ? meds[0] : null;
  const send = async (answer: string, refill: Med[] = []) => {
    if (busy) return;
    if (justMoved()) return setErr(MOVED);
    const body = { answer, words: words.trim() || null, was: c.answer_id, refills: refill.map((m) => ({ med_id: m.med_id, line: m.line, despite: stops(m) })) }, what = JSON.stringify(body);
    if (last.current.what !== what) last.current = { what, id: crypto.randomUUID() };   // the same press again keeps its id
    setBusy(answer); setErr(""); working[c.call_id] = "sent";
    try { const now = await surely<any>(`/calls/${c.call_id}/answer`, { ...body, answer_id: last.current.id, lost: lostIds[c.call_id] ?? [] }); setWords(""); setPick(null); setBusy(""); last.current = { what: "", id: "" }; await done(now); }
    catch (x: any) {
      const m = unknown(x) ? "No answer from the server, so it is not known yet whether this arrived. Press the same button again (it is never sent twice), or another one to correct it." + (refill.length ? " If the refill has arrived, it stands until you take it back." : "") : x?.detail?.message ?? errText(x);
      if (unknown(x)) lostIds[c.call_id] = [...new Set([...(lostIds[c.call_id] ?? []), last.current.id])];
      setErr(m); setBusy(""); working[c.call_id] = unknown(x) ? "sent" : pick ? "pick" : undefined;
      if (!unknown(x)) await done(undefined, { failed: `${name}: ${m}${words.trim() ? ` You had written: “${words.trim()}”` : ""}` });   // answered by somebody else, or the chart has changed: the list is read again
    }
  };
  const back = async (med: string) => {
    if (busy) return;
    if (justMoved()) return setErr(MOVED);
    setBusy(med); setErr("");
    try { const now = await surely<any>(`/calls/${c.call_id}/refills/${med}/take-back`, {}); working[c.call_id] = lostIds[c.call_id]?.length ? "sent" : pick ? "pick" : undefined; await done(now, { only: "refill" }); } catch (x) { setErr(unknown(x) ? "No answer from the server. If the refill still stands here, press it again." : errText(x)); if (unknown(x)) unsure(); await done(undefined, { only: "refill" }); }
    setBusy("");
  };
  const press = (answer: string, label: string, more: { off?: boolean; refill?: Med[] } = {}) => <button key={answer} disabled={!!busy || more.off} aria-label={`${label}: ${name}`} onClick={() => void send(answer, more.refill)}>{busy === answer ? "Sending…" : label}</button>;
  const spite = chosen.some((m) => stops(m).length), these = chosen.map((m) => m.line).join(" + "), order = !chosen.length ? "Order the refill" : spite ? `Refill in spite of the warning: ${these}` : `Order ${these}`;
  return (
    <article ref={top} tabIndex={-1} className={"call" + (c.first ? " first" : "")} aria-label={`Call of ${name}`} data-testid="call">
      <header>{!chart && <a className="nmlink" href={link(`/patient?id=${c.patient_id}`)}>{c.last_name}, {c.first_name}</a>} <LanguageChip p={c as any} /> <span className="m">{c.call_back ? <a href={`tel:${first(c.call_back)}`}>{c.call_back}</a> : "no number on the chart"}</span>
        <span className={"when" + (c.first ? " bad" : "")}>called {age(c.taken_at)}</span></header>
      <p className="said">“{c.said}”</p>
      <p className="whyrow"><Why c={c} />{c.starts_at && <span className="chip">{c.booking === "cancelled" ? "was booked for " : c.booking === "no-show" ? "missed " : "booked for "}{at(c.starts_at)}{c.booking === "cancelled" ? ", cancelled" : ""}</span>}{c.came && <span className="chip">has come in since</span>}{!c.mine && c.whose && <span className="chip">{c.whose}&apos;s patient</span>}</p>
      {was && <p className="m">{c.answered_by === claim("sub") ? "Your" : `${c.doctor}'s`} answer until now: <b>{ANSWER[was.answer]}</b>{was.answer_words ? `, “${was.answer_words}”` : ""}. A new one takes its place.</p>}
      {c.answer === "again" && !was && <p className="bad" role="alert"><b>Asked again.</b> {c.answer_words}</p>}
      {c.state === "told" && <p className="bad" role="alert"><b>{c.doctor} said &quot;{ANSWER[c.answer!]}&quot; {age(c.answered_at!)}, and nobody has told the patient yet.</b></p>}
      {c.state === "callback" && <p className={c.first ? "bad" : "m"}>{c.doctor} wanted to call {age(c.answered_at!)}{c.answer_words ? `: “${c.answer_words}”` : ""}</p>}
      {b && <dl className="beside">
        <div><dt>Last visit</dt><dd>{b.visit ? <>{dateWords(b.visit.date_of_service)}, {b.visit.doctor}{b.visit.assessment ? `: ${b.visit.assessment}` : ""}</> : "none signed here"}</dd></div>
        {b.treatments.length > 0 && <div><dt>Last treated</dt><dd>{b.treatments.map((t, n) => <span key={n}>{n > 0 && "; "}<b>{t.ago}</b>: {t.name}{t.drug ? `, ${t.drug}` : ""} {t.eye}</span>)}</dd></div>}
        <div><dt>Medicines</dt><dd>{listed.map((m) => m.line + (m.use ? ` (${m.use})` : "")).join("; ") || "none on the list"}</dd></div>
        <div><dt>Allergies</dt><dd>{b.allergies.join(", ") || "none on the list"}</dd></div>
        {b.next && <div><dt>Next booking</dt><dd>{at(b.next.starts_at)}{b.next.reason ? `, ${b.next.reason}` : ""}</dd></div>}
      </dl>}
      {c.ordered?.length > 0 && <ul className="ordered" data-testid="ordered">{c.ordered.map((o) => <li key={o.med_id}><span>Refill ordered: <b>{o.line}</b>{o.sent ? ", called in" : ", not called in yet"}</span> <button className="mini" disabled={!!busy} aria-label={`Take it back: ${o.line}, ${name}`} onClick={() => void back(o.med_id)}>{busy === o.med_id ? "Sending…" : "Take it back"}</button>
        {!o.sent && listed.filter((m) => m.med_id === o.med_id || m.line === o.line).flatMap(stops).map((a) => <p key={a} className="bad">{a}</p>)}</li>)}</ul>}
      <label className="line">A line for the patient, if you like<input value={words} maxLength={500} disabled={!!busy} autoComplete="off" onChange={(e) => { setWords(e.target.value); text[c.call_id] = e.target.value; }} /></label>
      {pick && <fieldset className="refill"><legend>Refill, exactly as listed</legend>{meds.map((m) => <div key={m.med_id}><label className="row"><input type="checkbox" disabled={!!busy} checked={pick.includes(m.med_id)} onChange={(e) => choose(e.target.checked ? [...pick, m.med_id] : pick.filter((x) => x !== m.med_id))} /> <span>{m.line}{m.use && <span className="warn small"> · {m.use}</span>}</span></label>
        {m.alerts.map((a) => <p key={a.message} className={a.severity === "stop" ? "bad" : "m"}>{a.message}</p>)}</div>)}</fieldset>}
      <div className="acts">
        {pick ? <>{/* only a button that names the refill orders one */}
          {press("refill", order, { off: !chosen.length, refill: chosen })}
          {press("week", `${order}, and come this week`, { off: !chosen.length, refill: chosen })}
          <button disabled={!!busy} aria-label={`Back, no refill: ${name}`} onClick={() => choose(null)}>Back</button>
        </> : <>
          {press("today", "Come today")}{press("week", "Come this week")}
          {only ? press("refill", `Refill ${only.line}`, { refill: [only] }) : meds.length > 0 && <button aria-label={`Refill…: ${name}`} disabled={!!busy} onClick={() => choose([])}>Refill…</button>}
          {words.trim() && press("line", "Send only this line")}
          {(c.starts_at && ["scheduled", "checked-in"].includes(c.booking ?? "") || b?.next) && press("booked", "The booking is fine")}
          {(c.state !== "callback") && press("callback", "I will call")}
          {["callback", "told"].includes(c.state) && press("spoke", "I have spoken with them")}
          {keep && <button disabled={!!busy} aria-label={`Leave the answer as it is: ${name}`} onClick={keep}>Leave it as it is</button>}
        </>}
      </div>
      {err && <p className="bad" role="alert">{err}</p>}
      {/* last, so that an answer never moves the buttons above it */}
      {!chart && <AskChart patient={c.patient_id} name={c.first_name} busy={(b) => { if (!!working[asks] !== b) moved(); working[asks] = b ? "ask" : undefined; }} />}
    </article>);
}

// ---------- the chart ----------

/** change: a doctor may answer a call of the last days anew (a slip of the finger that was noticed after the page was left). */
export function CallHistory({ calls, change }: { calls: any[]; change?: (c: any) => void }) {
  calls = (calls ?? []).filter((c) => c.answers.length || c.state === "answered");   // one that waits stands above already
  if (!calls.length) return null;
  const may = (c: any) => change && c.state === "answered" && c.answer && c.answer !== "mistake" && (minsSince(c.answered_at) ?? 9e9) < 3 * 1440;
  const list = (some: any[]) => some.map((c) => <div key={c.call_id} className="pastcall"><span className="m">{at(c.taken_at)}</span> “{c.said}” <span className="m">{c.starts_at ? "reason of a booking by" : "taken by"} {c.taken_by_name}</span>
    {c.answers.map((a: any) => <div key={a.answer_id}>{a.answer === "mistake" ? <>Taken off by {a.doctor}: “{a.words}”</> : a.answer === "again" ? <><b>Asked again.</b> {a.words}</> : <><b>{a.doctor}: {ANSWER[a.answer]}</b>{a.words ? `, “${a.words}”` : ""}{a.refills.length > 0 && `. Refill: ${a.refills.map((r: any) => r.line).join("; ")}`}</>} <span className="m">{at(a.answered_at)}</span></div>)}
    {!c.answers.length && <div className="m">{c.seen_at_visit ? "Seen at the visit it was booked for." : "Checked in for the visit it was booked for."}</div>}
    {may(c) && <button className="mini" aria-label={`Change the answer to “${c.said}”`} onClick={() => change!(c)}>Change the answer</button>}
    {c.desk_said && <div className="m">Front desk: {c.desk_said}</div>}</div>);
  return <section data-testid="call-history"><h3>Phone calls</h3>{list(calls.slice(0, 3))}{calls.length > 3 && <details><summary>{calls.length - 3} earlier</summary>{list(calls.slice(3))}</details>}</section>;
}
export const takesCalls = () => ["frontdesk", "technician", "admin"].includes(role() ?? "");
