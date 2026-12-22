"use client";
// The caller's work queue: orders, referrals, prescriptions to send, claims to review; for the front desk also the follow-ups to book.
import { useEffect, useState } from "react";
import { api, errText, go, link, role } from "@/lib/api";
import { day, EYE, Msg, Shell } from "@/components/Shell";
import { FollowUps } from "@/components/FollowUps";

// Answered on the Claims page, which closes the task. The title is ASK in backend/app/claims.py.
const toClaims = (t: any) => t.kind === "claim-review" || t.title === "Confirm codes for a corrected claim";

export default function Tasks() {
  const [rows, setRows] = useState<any[]>([]);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [desk, setDesk] = useState(false);
  const load = () => api("/tasks").then(setRows).catch((x) => setMsg({ text: errText(x), cls: "bad" })).finally(() => setDesk(["frontdesk", "admin"].includes(role() ?? "")));
  useEffect(() => void load(), []);
  const [note, setNote] = useState<Record<string, string>>({});
  // Closing a task records what was done; it stays on file (status done, who, when, how).
  const done = async (id: string) => { try { await api(`/tasks/${id}/done`, { body: { resolution: note[id] || null } }); load(); } catch (x) { setMsg({ text: errText(x), cls: "bad" }); } };
  return (
    <Shell crumb={<b>Tasks</b>}>
      <div className="ph"><div><h1>Tasks</h1><div className="sub">{desk ? "Made" : `${rows.length} for you · made`} by signed visits and the system</div></div></div>
      <Msg m={msg} />
      {desk && <><FollowUps /><h2>Other tasks</h2></>}
      <div className="qlist">
        {rows.length === 0 && <p className="empty">Nothing waiting. New items appear here when a visit is signed.</p>}
        {rows.map((t) => (
          <div key={t.task_id} className="li">
            <i className="sdot ready" style={{ margin: "5px 0 0" }} aria-hidden="true" />
            <div style={{ flex: 1, minWidth: 0 }}><b>{t.title}</b> {EYE(t.eye)}
              <div className="m">{t.patient_id ? <a className="nmlink" style={{ fontWeight: 500 }} href={link(`/patient?id=${t.patient_id}`)}>{t.last_name}, {t.first_name}</a> : "System"} · {t.due_on ? `due ${t.due_on}` : `since ${day(t.created_at)}`}{t.detail ? ` · ${t.detail}` : ""}</div></div>
            <div className="r">
              <span className="pill">{t.kind}</span>
              {!toClaims(t) && <input className="resol" placeholder="What was done (optional)" aria-label="Resolution"
                value={note[t.task_id] ?? ""} onChange={(e) => setNote({ ...note, [t.task_id]: e.target.value })} />}
              {t.kind === "follow-up" && <button className="mini" onClick={() => go("/schedule")}>Book</button>}
              {toClaims(t) ? <button className="primary mini" onClick={() => go("/claims")}>{t.kind === "claim-review" ? "Review" : "Answer"}</button> : <button className="primary mini" onClick={() => done(t.task_id)}>Done</button>}
            </div>
          </div>))}
      </div>
    </Shell>
  );
}
