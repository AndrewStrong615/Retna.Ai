"use client";
// The caller's work queue: orders, referrals, prescriptions to send, claims to review; for the front desk also the follow-ups to book.
import { useEffect, useState } from "react";
import { api, errText, go, link, role } from "@/lib/api";
import { day, EYE, Msg, Shell } from "@/components/Shell";
import { FollowUps } from "@/components/FollowUps";

// Answered on the Claims page, which closes the task. The title is ASK in backend/app/claims.py.
const toClaims = (t: any) => t.kind === "claim-review" || t.title === "Confirm codes for a corrected claim";
type How = "done" | "waiting" | "not-done";
const ymd = (d: Date) => d.toLocaleDateString("en-CA");   // YYYY-MM-DD, local
const ASKED = ["order", "referral", "rx", "clinical"];   // a physician must hear if it was not done
const ASK: Record<How, string> = { done: "What was done?", waiting: "What are you waiting for?", "not-done": "Why was it not done?" };
const HINT: Record<How, string> = { done: "e.g. OCT taken today, in the chart", waiting: "e.g. sent to Dr. Lee, visit on the 14th", "not-done": "e.g. patient declined" };
const SAVED: Record<How, string> = { done: "Closed, with what was done.", waiting: "Kept here until the day you chose.", "not-done": "Closed as not done." };

export default function Tasks() {
  const [rows, setRows] = useState<any[]>([]);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [desk, setDesk] = useState(false);
  const load = () => api("/tasks").then(setRows).catch((x) => setMsg({ text: errText(x), cls: "bad" })).finally(() => setDesk(["frontdesk", "admin"].includes(role() ?? "")));
  useEffect(() => void load(), []);
  const [open, setOpen] = useState<{ id: string; how: How; text: string; on: string } | null>(null);
  const [busy, setBusy] = useState(false);
  // Every ending says what happened, and it stays on file (who, when, what). Waiting keeps the task here until a chosen day.
  const save = async () => {
    if (!open || busy) return;
    setBusy(true);
    try {
      await api(`/tasks/${open.id}/done`, { body: { outcome: open.how, resolution: open.text, check_on: open.how === "waiting" ? open.on : undefined } });
      setOpen(null); setMsg({ text: SAVED[open.how], cls: "ok" });
    } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    await load();
    setBusy(false);
  };
  const today = ymd(new Date());
  const ahead = (days: number) => ymd(new Date(Date.now() + days * 864e5));
  const start = (id: string, how: How) => setOpen({ id, how, text: open?.id === id ? open.text : "", on: ahead(7) });
  return (
    <Shell crumb={<b>Tasks</b>}>
      <div className="ph"><div><h1>Tasks</h1><div className="sub">{desk ? "Made" : `${rows.length} for you · made`} by signed visits and the system</div></div></div>
      <Msg m={msg} />
      {desk && <><FollowUps /><h2>Other tasks</h2></>}
      <div className="qlist">
        {rows.length === 0 && <p className="empty">Nothing waiting. New items appear here when a visit is signed.</p>}
        {rows.map((t) => (
          <div key={t.task_id} className="li" style={{ flexWrap: "wrap" }}>
            <i className="sdot ready" style={{ margin: "5px 0 0" }} aria-hidden="true" />
            <div style={{ flex: "1 1 260px", minWidth: 0 }}><b>{t.title}</b> {EYE(t.eye)}
              <div className="m" style={{ whiteSpace: "pre-line" }}>{t.patient_id ? <a className="nmlink" style={{ fontWeight: 500 }} href={link(`/patient?id=${t.patient_id}`)}>{t.last_name}, {t.first_name}</a> : "System"} · {t.due_on ? `${t.due_on < today ? "overdue since" : "due"} ${t.due_on}` : `since ${day(t.created_at)}`}{t.detail ? ` · ${t.detail}` : ""}</div></div>
            <div className="r">
              <span className="pill">{t.kind}</span>
              {t.kind === "follow-up" && <button className="mini" onClick={() => go("/schedule")}>Book</button>}
              {toClaims(t) ? <button className="primary mini" onClick={() => go("/claims")}>{t.kind === "claim-review" ? "Review" : "Answer"}</button> : <>
                {ASKED.includes(t.kind) && <button className="mini" aria-label={`Not done… ${t.title}`} aria-expanded={open?.id === t.task_id && open!.how === "not-done"} onClick={() => start(t.task_id, "not-done")}>Not done…</button>}
                <button className="mini" aria-label={`Waiting… ${t.title}`} aria-expanded={open?.id === t.task_id && open!.how === "waiting"} onClick={() => start(t.task_id, "waiting")}>Waiting…</button>
                <button className="primary mini" aria-label={`Done… ${t.title}`} aria-expanded={open?.id === t.task_id && open!.how === "done"} onClick={() => start(t.task_id, "done")}>Done…</button></>}
            </div>
            {open?.id === t.task_id && <form style={{ flexBasis: "100%" }} className="row" onSubmit={(e) => { e.preventDefault(); void save(); }}>
              <label style={{ flex: "1 1 240px" }}>{ASK[open!.how]}<input key={open!.how} autoFocus required minLength={2} maxLength={500} value={open!.text} placeholder={HINT[open!.how]} onChange={(e) => setOpen({ ...open!, text: e.target.value })} /></label>
              {open!.how === "waiting" && <label>Check again on<input type="date" required min={today} max={ahead(180)} value={open!.on} onChange={(e) => setOpen({ ...open!, on: e.target.value })} /></label>}
              <button className="primary mini" disabled={busy}>{open!.how === "waiting" ? "Keep waiting" : open!.how === "done" ? "Mark done" : "Mark not done"}</button>
              <button type="button" className="mini" onClick={() => setOpen(null)}>Back</button>
            </form>}
          </div>))}
      </div>
    </Shell>
  );
}
