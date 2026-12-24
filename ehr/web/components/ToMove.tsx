"use client";
// Patients who are booked at a time when the clinic is closed or their doctor away, because that was entered after they were booked (GET
// /appointments/to-move). Nobody else would notice before they stand at a locked door. Off the list once moved, cancelled, or kept on purpose.
import { useEffect, useState } from "react";
import { api, errText } from "@/lib/api";
import { clock } from "@/lib/time";
import { dayWords } from "@/components/BookingTime";
import { LanguageChip } from "@/components/Language";
import { Msg } from "@/components/Shell";
import { TryAgain } from "@/components/TryAgain";

export function ToMove({ again, busy, onMove }: { again: unknown; busy: boolean; onMove: (a: any) => void }) {
  const [rows, setRows] = useState<any[]>([]);
  const [all, setAll] = useState(false);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [failed, setFailed] = useState("");
  const load = (background: boolean) => api<any[]>("/appointments/to-move", { background }).then((r) => { setRows(r); setFailed(""); }).catch((x) => setFailed(errText(x)));   // tried again with the next refresh of the day
  useEffect(() => void load(true), [again]);
  const keep = async (a: any) => {
    if (!confirm(`Does ${a.first_name} ${a.last_name} come on ${dayWords(a.starts_at)} at ${clock(a.starts_at)} all the same? ${a.why} The appointment stays as it is and leaves this list.`)) return;
    setSaving(true); setMsg(null);
    try { await api(`/appointments/${a.appointment_id}/keep`, { body: { starts_at: a.starts_at, provider_id: a.provider_id, keys: a.why_keys } }); } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    await load(false);
    setSaving(false);
  };
  if (failed && !rows.length) return <TryAgain what="Could not check whether patients are booked on closed days." err={failed} again={() => load(false)} />;
  if (!rows.length && !msg) return null;
  const n = rows.length;
  return (
    <section className="qlist" data-testid="to-move" aria-label="Bookings to move" style={{ marginBottom: 14 }}>
      <div className="grp">{n} {n === 1 ? "patient is" : "patients are"} booked when nobody can see them: call and move</div>
      <Msg m={msg} />
      {rows.slice(0, all ? n : 5).map((a) => <div key={a.appointment_id} className="li"><div style={{ flex: 1, minWidth: 0 }}><b>{a.last_name}, {a.first_name}</b> <LanguageChip p={a} />
        <div className="m">{dayWords(a.starts_at)} {clock(a.starts_at)}{a.reason ? ` · ${a.reason}` : ""} · {a.phone ?? "no phone on file"}</div><div className="m warn">{a.why}</div></div>
        <div className="r"><button className="mini" disabled={busy || saving} onClick={() => onMove(a)}>Move</button>
          <button className="mini" disabled={busy || saving} title="The patient comes at this time all the same" onClick={() => keep(a)}>Keep this time</button></div></div>)}
      {n > 5 && !all && <div className="li"><button className="mini" onClick={() => setAll(true)}>Show all {n}</button></div>}
    </section>
  );
}
