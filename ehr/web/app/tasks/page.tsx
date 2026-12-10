"use client";
// The caller's work queue: orders, referrals, follow-ups to book, prescriptions to send, claims to review.
import { useEffect, useState } from "react";
import { api, errText, go, link } from "@/lib/api";
import { day, EYE, Msg, Shell } from "@/components/Shell";

export default function Tasks() {
  const [rows, setRows] = useState<any[]>([]);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const load = () => api("/tasks").then(setRows).catch((x) => setMsg({ text: errText(x), cls: "bad" }));
  useEffect(() => void load(), []);
  const [note, setNote] = useState<Record<string, string>>({});
  // Closing a task records what was done; it stays on file (status done, who, when, how).
  const done = async (id: string) => { try { await api(`/tasks/${id}/done`, { body: { resolution: note[id] || null } }); load(); } catch (x) { setMsg({ text: errText(x), cls: "bad" }); } };
  return (
    <Shell title="Tasks">
      <Msg m={msg} />
      <div className="card">
        {rows.length === 0 && <p className="muted">Nothing waiting. New items appear here when a visit is signed.</p>}
        {rows.map((t) => (
          <div key={t.task_id} className="row item">
            <span className="chip">{t.kind}</span>
            <span style={{ flex: 1 }}>{t.patient_id ? <a href={link(`/patient?id=${t.patient_id}`)}>{t.last_name}, {t.first_name}</a> : "System"} · {t.title} {EYE(t.eye)}
              <span className="src">{t.due_on ? `due ${t.due_on}` : `since ${day(t.created_at)}`}</span>
              {t.detail && <div className="muted">{t.detail}</div>}</span>
            {t.kind !== "claim-review" && <input style={{ maxWidth: 220 }} placeholder="What was done (optional)" aria-label="Resolution"
              value={note[t.task_id] ?? ""} onChange={(e) => setNote({ ...note, [t.task_id]: e.target.value })} />}
            {t.kind === "follow-up" && <button onClick={() => go("/schedule")}>Book</button>}
            {t.kind === "claim-review" ? <button onClick={() => go("/claims")}>Review</button> : <button className="ok" onClick={() => done(t.task_id)}>Done</button>}
          </div>))}
      </div>
    </Shell>
  );
}
