"use client";
// The caller's work queue: orders, referrals, prescriptions to send, claims to review; for the front desk also the follow-ups to book,
// for a physician the images nobody has read (GET /imaging/unread: each leaves the list only when it is read).
import { useEffect, useState } from "react";
import { api, DEMO, errText, go, link, role } from "@/lib/api";
import { day, EYE, Msg, Shell } from "@/components/Shell";
import { FollowUps } from "@/components/FollowUps";
import { KINDS } from "@/components/Imaging";

// Answered on the Claims page, which closes the task. The title is ASK in backend/app/claims.py.
const toClaims = (t: any) => t.kind === "claim-review" || t.title === "Confirm codes for a corrected claim";
type How = "done" | "waiting" | "not-done";
const ymd = (d: Date) => d.toLocaleDateString("en-CA");   // YYYY-MM-DD, local
const ASKED = ["order", "referral", "rx", "clinical"];   // a physician must hear if it was not done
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
const words = (kind?: string) => (kind === "referral" ? REF : ANY);

export default function Tasks() {
  const [rows, setRows] = useState<any[]>([]);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [desk, setDesk] = useState(false);
  const [unread, setUnread] = useState<any[]>([]);
  const [unreadErr, setUnreadErr] = useState("");
  const load = () => api("/tasks").then(setRows).catch((x) => setMsg({ text: errText(x), cls: "bad" })).finally(() => {
    // the role is known only after a request has settled: a new tab has no token until the session is refreshed
    setDesk(["frontdesk", "admin"].includes(role() ?? ""));
    if (role() === "provider") return api("/imaging/unread").then((x) => { setUnread(x); setUnreadErr(""); }).catch((x) => setUnreadErr(errText(x)));
  });
  useEffect(() => void load(), []);
  const [open, setOpen] = useState<{ id: string; kind: string; how: How; text: string; on: string; urgent: boolean; files: File[] } | null>(null);
  const [busy, setBusy] = useState(false);
  // Every ending says what happened, and it stays on file (who, when, what). Waiting keeps the task here until a chosen day.
  const save = async () => {
    if (!open || busy) return;
    setBusy(true);
    try {
      // page after page; one that is already stored is not stored twice, so after a failure the same form can simply be sent again
      if (open.how === "done") for (const f of open.files) await api(`/tasks/${open.id}/report`, { raw: f, type: f.type });
      await api(`/tasks/${open.id}/done`, { body: { outcome: open.how, resolution: open.text, check_on: open.how === "waiting" ? open.on : undefined } });
      setOpen(null); setMsg({ text: words(open.kind).saved[open.how] + (open.urgent && open.how === "waiting" && ASKED.includes(open.kind) && role() !== "provider" ? " It is urgent, so the physicians have been told." : ""), cls: "ok" });
    } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    await load();
    setBusy(false);
  };
  const today = ymd(new Date());
  const ahead = (days: number) => ymd(new Date(Date.now() + days * 864e5));
  const start = (t: any, how: How) => setOpen({ id: t.task_id, kind: t.kind, how, text: open?.id === t.task_id ? open!.text : "", on: ahead(t.urgent ? 1 : 7), urgent: t.urgent, files: open?.id === t.task_id && open!.how === how ? open!.files : [] });   // the same form keeps its file input
  const urgent = rows.some((t) => t.urgent);   // then the tasks come before the other lists: nobody should have to scroll to one
  const others = <>
      {desk && <FollowUps />}
      {unreadErr && <p className="bad" role="alert">Could not check for unread images: {unreadErr}</p>}
      {unread.length > 0 && <section aria-labelledby="ur-h" data-testid="unread-images" style={{ marginBottom: 26 }}>
        <h2 id="ur-h">Images and reports to read</h2>
        <p className="muted sm">Taken, sent or filed outside a visit, or left unread when their visit was signed. Each stays here until a physician records a read.</p>
        <div className="qlist">{unread.map((s) => (
          <div key={s.study_id} className="li"><div style={{ flex: 1, minWidth: 0 }}><b>{KINDS[s.kind] ?? s.kind}</b> {EYE(s.eye)}
            <div className="m"><a className="nmlink" style={{ fontWeight: 500 }} href={link(`/patient?id=${s.patient_id}`)}>{s.last_name}, {s.first_name}</a> · {s.signed_visit ? `visit of ${day(s.signed_visit)}, signed without a read` : `filed ${day(s.created_at)}`}{s.read_outdated_at ? " · images changed after the read" : ""}{s.description ? ` · ${s.description}` : ""}{s.note ? `: ${s.note}` : ""}</div></div>
            <div className="r"><button className="primary mini" aria-label={`Read ${KINDS[s.kind] ?? s.kind} ${s.eye} of ${s.last_name}, ${s.first_name}`} onClick={() => go(`/imaging?id=${s.study_id}`)}>Read</button></div></div>))}</div>
      </section>}
  </>;
  const list = (
      <div className="qlist">
        {rows.length === 0 && <p className="empty">Nothing waiting. New items appear here when a visit is signed.</p>}
        {rows.map((t) => (
          <div key={t.task_id} className="li" style={{ flexWrap: "wrap" }}>
            <i className="sdot ready" style={{ margin: "5px 0 0" }} aria-hidden="true" />
            <div style={{ flex: "1 1 260px", minWidth: 0 }}><b>{t.title}</b> {EYE(t.eye)}
              <div className="m" style={{ whiteSpace: "pre-line" }}>{t.patient_id ? <a className="nmlink" style={{ fontWeight: 500 }} href={link(`/patient?id=${t.patient_id}`)}>{t.last_name}, {t.first_name}</a> : "System"} · {t.due_on ? `${t.due_on < today ? "overdue since" : "due"} ${t.due_on}` : `since ${day(t.created_at)}`}{t.detail ? ` · ${t.detail}` : ""}</div></div>
            <div className="r">
              {t.urgent && <span className="pill bad">urgent</span>}<span className="pill">{t.kind}</span>
              {t.kind === "follow-up" && <button className="mini" onClick={() => go("/schedule")}>Book</button>}
              {toClaims(t) ? <button className="primary mini" onClick={() => go("/claims")}>{t.kind === "claim-review" ? "Review" : "Answer"}</button> : <>
                {(["not-done", "waiting", "done"] as How[]).filter((h) => h !== "not-done" || ASKED.includes(t.kind)).map((h) => (
                  <button key={h} className={(h === "done" ? "primary " : "") + "mini"} aria-label={`${words(t.kind).button[h]}… ${t.title}`} aria-expanded={open?.id === t.task_id && open!.how === h} onClick={() => start(t, h)}>{words(t.kind).button[h]}…</button>))}</>}
            </div>
            {open?.id === t.task_id && <form style={{ flexBasis: "100%" }} className="row" onSubmit={(e) => { e.preventDefault(); void save(); }}>
              <label style={{ flex: "1 1 240px" }}>{words(t.kind).ask[open!.how]}<input key={open!.how} autoFocus required minLength={2} maxLength={500} value={open!.text} placeholder={words(t.kind).hint[open!.how]} onChange={(e) => setOpen({ ...open!, text: e.target.value })} /></label>
              {open!.how === "waiting" && <label>Check again on{open!.urgent ? " (within 7 days)" : ""}<input type="date" required min={today} max={ahead(open!.urgent ? 7 : 180)} value={open!.on} onChange={(e) => setOpen({ ...open!, on: e.target.value })} /></label>}
              {open!.how === "done" && t.kind === "referral" && !DEMO && <label>The report itself (PDF or photos; check the name on it)<input type="file" multiple accept="application/pdf,image/jpeg,image/png" onChange={(e) => setOpen({ ...open!, files: Array.from(e.target.files ?? []) })} /></label>}
              <button className="primary mini" disabled={busy}>{busy ? "Saving..." : words(t.kind).save[open!.how]}</button>
              <button type="button" className="mini" onClick={() => setOpen(null)}>Back</button>
            </form>}
          </div>))}
      </div>);
  return (
    <Shell crumb={<b>Tasks</b>}>
      <div className="ph"><div><h1>Tasks</h1><div className="sub">{desk ? "Made" : `${rows.length + unread.length} for you · made`} by signed visits and the system</div></div></div>
      <Msg m={msg} />
      {/* keys: moving the lists keeps what is being typed in them */}
      {(urgent ? ["tasks", "others"] : ["others", "tasks"]).map((k) => k === "others" ? <div key={k}>{others}</div>
        : <div key={k} style={{ marginBottom: 26 }}>{!urgent && (desk || unread.length > 0) && <h2>Other tasks</h2>}{list}</div>)}
    </Shell>
  );
}
