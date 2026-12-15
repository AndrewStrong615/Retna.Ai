"use client";
// The longitudinal chart: demographics, allergies / medications / problems, and one timeline of everything
// that happened (appointments, visits with their signed note versions, imaging, prescriptions, claims).
import { useEffect, useState } from "react";
import { api, errText, link, qs, role } from "@/lib/api";
import { day, EYE, Msg, Shell } from "@/components/Shell";
import { ChartLists } from "@/components/ChartLists";
import { ImagingPanel, KINDS } from "@/components/Imaging";

type Ev = { at: string; kind: string; title: React.ReactNode; detail?: React.ReactNode };

export default function Chart() {
  const [id, setId] = useState("");
  const [p, setP] = useState<any>(null);
  const [edit, setEdit] = useState<Record<string, string> | null>(null);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  useEffect(() => setId(qs("id")), []);
  const load = () => api(`/patients/${id}`).then(setP).catch((x) => setMsg({ text: errText(x), cls: "bad" }));
  useEffect(() => void (id && load()), [id]);

  async function saveDemo() {
    try { await api(`/patients/${id}`, { method: "PATCH", body: Object.fromEntries(Object.entries(edit!).map(([k, v]) => [k, v || null])) }); setEdit(null); load(); }
    catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
  }
  if (!p) return <Shell><p className="muted">Loading...</p><Msg m={msg} /></Shell>;

  const notesBy = (eid: string) => p.notes.filter((n: any) => n.encounter_id === eid);
  const ev: Ev[] = [
    ...p.appointments.map((a: any) => ({ at: a.starts_at, kind: "appointment", title: <>Appointment · {a.reason ?? ""} <span className="pill">{a.status}</span></> })),
    ...p.encounters.map((e: any) => ({ at: e.signed_at ?? e.created_at, kind: "visit",
      title: <><a href={link(`/visit?id=${e.encounter_id}`)}>Visit {e.date_of_service}</a> <span className="pill">{e.status}</span></>,
      detail: notesBy(e.encounter_id).map((n: any) => <div key={n.note_id} className="muted">{n.kind} v{n.version} · {new Date(n.created_at).toLocaleString()}
        {n.kind === "signed" && n.content.findings?.assessment_text ? ` · ${n.content.findings.assessment_text}` : ""}{n.kind === "amendment" ? ` · ${n.content.text}` : ""}</div>) })),
    ...(p.imaging ?? []).map((i: any) => ({ at: i.study_at ?? i.created_at, kind: "imaging", title: <><a href={link(`/imaging?id=${i.study_id}`)}>{KINDS[i.kind] ?? i.kind}</a> {EYE(i.eye === "unknown" ? "eye unknown" : i.eye)} {i.read_outdated_at ? <span className="chip bad">read out of date: re-review needed</span> : i.interpretation ? `· read: ${i.interpretation}` : i.no_images_reason ? <span className="chip">no images left: closed without a read</span> : <span className="chip warn">not read</span>}</> })),
    ...p.prescriptions.map((r: any) => ({ at: r.created_at, kind: "glasses Rx", title: <>{r.kind} Rx, expires {r.expires_on}</> })),
    ...p.claims.map((c: any) => ({ at: c.created_at ?? "", kind: "claim", title: <>Claim ${c.total_charges} <span className="pill">{c.clearinghouse_status}</span> {c.denial_code ?? ""}</> })),
  ].filter((x) => x.at).sort((a, b) => String(b.at).localeCompare(String(a.at)));

  const F: [string, string][] = [["phone", "Phone"], ["email", "Email"], ["address_line", "Address"], ["city", "City"], ["state", "State"], ["zip", "ZIP"],
    ["emergency_contact", "Emergency contact"], ["insurance_payer_id", "Payer ID"], ["insurance_member_id", "Member ID"]];
  return (
    <Shell wide>
      <div className="card">
        <div className="row between">
          <div><h1 style={{ margin: 0 }}>{p.last_name}, {p.first_name}</h1>
            <span className="muted">DOB {p.dob} · sex {p.sex ?? "U"} · ID {String(p.patient_id).slice(0, 8)}</span></div>
          <button onClick={() => setEdit(edit ? null : Object.fromEntries(F.map(([k]) => [k, p[k] ?? ""])))}>{edit ? "Cancel" : "Edit details"}</button>
        </div>
        {!edit ? <p className="muted">{F.filter(([k]) => p[k]).map(([k, l]) => `${l}: ${p[k]}`).join(" · ") || "No contact details yet."}</p> : (
          <><div className="grid" style={{ marginTop: 10 }}>{F.map(([k, l]) => <label key={k}>{l}<input value={edit[k]} onChange={(e) => setEdit({ ...edit, [k]: e.target.value })} /></label>)}</div>
            <p /><button className="primary" onClick={saveDemo}>Save</button></>)}
      </div>
      <Msg m={msg} />
      <div className="split">
        <aside className="card"><ChartLists pid={id} lists={p} onChange={load} /></aside>
        <div>
          {p.tasks.filter((t: any) => t.status === "open").length > 0 && (
            <div className="card"><h2>Open items</h2>
              {p.tasks.filter((t: any) => t.status === "open").map((t: any) => <div key={t.task_id} className="item"><span className="chip">{t.kind}</span> {t.title} <span className="src">{t.role}{t.due_on ? ` · due ${t.due_on}` : ""}</span></div>)}</div>)}
          {p.recalls.length > 0 && <div className="card"><h2>Recalls</h2>
            {p.recalls.map((r: any) => <div key={r.recall_id} className="item">Due {r.due_on} · {r.reason} <span className="pill">{r.status}</span></div>)}</div>}
          {p.imaging && <div className="card"><ImagingPanel pid={id} canUpload={["provider", "technician"].includes(role() ?? "")} canRemove={["provider", "admin"].includes(role() ?? "")} /></div>}
          <div className="card timeline"><h2>Timeline</h2>
            {ev.length === 0 && <p className="muted">Nothing yet.</p>}
            {ev.map((e, i) => <div key={i} className="ev"><div className="src" style={{ margin: 0 }}>{day(e.at)} · {e.kind}</div><div>{e.title}</div>{e.detail}</div>)}
          </div>
        </div>
      </div>
    </Shell>
  );
}
