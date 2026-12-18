"use client";
// Today's encounters. Technicians open the intake screen, physicians the one-screen visit.
// Ready visits come first for the physician; waiting-for-intake first for the technician.
import { useEffect, useState } from "react";
import { api, errText, go, role, type Role } from "@/lib/api";
import { Shell } from "@/components/Shell";
import { PatientPicker } from "@/components/PatientPicker";

const stage = (e: any) => e.status === "signed" || e.status === "billed" ? e.status
  : e.intake_done_at ? "ready for doctor" : "waiting for intake";
const CLS: Record<string, string> = { "ready for doctor": "ok", "waiting for intake": "info", signed: "", billed: "" };

export default function Worklist() {
  const [rows, setRows] = useState<any[]>([]);
  const [me, setMe] = useState<Role | null>(null);
  const [name, setName] = useState("");
  const [walkIn, setWalkIn] = useState(false);
  const [tab, setTab] = useState(0);
  const [err, setErr] = useState("");
  useEffect(() => {
    setMe(role());
    api<{ full_name?: string | null }>("/auth/me", { background: true }).then((r) => setName(r.full_name ?? "")).catch(() => {});   // for the greeting only
    const load = (background = false) => api("/encounters", { background }).then(setRows).catch((x) => setErr(errText(x)));
    load();
    const t = setInterval(() => load(true), 10000);   // picks up check-ins and finished intakes without a reload
    return () => clearInterval(t);
  }, []);
  const order = me === "technician" ? ["waiting for intake", "ready for doctor", "signed", "billed"] : ["ready for doctor", "waiting for intake", "signed", "billed"];
  const sorted = [...rows].sort((a, b) => order.indexOf(stage(a)) - order.indexOf(stage(b)));
  const open = (e: any) => go((me === "technician" && !["signed", "billed"].includes(e.status) ? "/intake?id=" : "/visit?id=") + e.encounter_id);

  async function startWalkIn(pid: string) {
    try { const e = await api("/encounters", { body: { patient_id: pid } }); go((me === "technician" ? "/intake?id=" : "/visit?id=") + e.encounter_id); }
    catch (x) { setErr(errText(x)); }
  }

  // Tabs with counts (queue pattern from Front / Featurebase). The first tab shows everyone, grouped by where they are.
  const mine = me === "technician" ? "waiting for intake" : "ready for doctor";
  const TABS: [string, string[]][] = [
    [me === "provider" ? "My patients" : "All", order],
    [me === "technician" ? "Needs intake" : "Ready", [mine]],
    [me === "technician" ? "Sent to doctor" : "Intake", [me === "technician" ? "ready for doctor" : "waiting for intake"]],
    ["Signed", ["signed", "billed"]],
  ];
  const shown = sorted.filter((e) => TABS[tab][1].includes(stage(e)));
  const first = sorted.find((e) => stage(e) === mine);
  const time = (s: string) => (s ? new Date(s).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false }) : "");
  const n = (st: string) => sorted.filter((e) => stage(e) === st || (st === "signed" && stage(e) === "billed")).length;
  const age = (dob?: string) => (dob ? Math.floor((Date.now() - new Date(dob).getTime()) / 3.15576e10) : null);
  const mins = (s?: string) => (s ? Math.max(0, Math.round((Date.now() - new Date(s).getTime()) / 60000)) : 0);
  const waitFor = sorted.filter((e) => stage(e) === "ready for doctor").map((e) => mins(e.intake_done_at));
  const hour = new Date().getHours();
  const title = me === "technician" ? "Intake queue" : me === "provider" ? (hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening") + (name ? `, ${name}` : "") : "Today's encounters";
  // the group header for each stage: a status dot like the sidebar's, a name and a count
  const GROUP: Record<string, [string, string]> = { "ready for doctor": [me === "provider" ? "Ready for you" : "Ready for doctor", "ready"], "waiting for intake": ["In intake", "intake"], signed: ["Signed", "done"], billed: ["Billed", "done"] };
  useEffect(() => {
    const key = (ev: KeyboardEvent) => { if (ev.key === "n" && !/INPUT|TEXTAREA|SELECT/.test((ev.target as HTMLElement).tagName) && !ev.ctrlKey && !ev.metaKey && first) open(first); };
    addEventListener("keydown", key); return () => removeEventListener("keydown", key);
  });

  return (
    <Shell crumb={<b>Today</b>} right={<span className="chipl"><i />Live · updates every 10 s</span>}>
      <div className="ph"><div><h1>{title}</h1>
        <div className="sub">{n("ready for doctor")} ready for {me === "provider" ? "you" : "the doctor"} · {n("waiting for intake")} in intake · {n("signed")} signed</div></div>
        <div className="r">
          {me === "provider" && <button onClick={() => setWalkIn(!walkIn)} aria-expanded={walkIn}>{walkIn ? "Close" : "+ Walk-in"}</button>}
          {first && (me === "provider" || me === "technician") &&
            <button className="primary" onClick={() => open(first)}>{me === "technician" ? "Start next intake" : "See next"}: {first.last_name}, {first.first_name} <kbd>N</kbd></button>}
        </div></div>
      {walkIn && <div className="card"><PatientPicker action="Start visit" onPick={(p) => startWalkIn(p.patient_id)} /></div>}
      {err && <p className="bad">{err}</p>}
      <div className="stats">
        <div className="stat"><span>Ready for {me === "provider" ? "you" : "doctor"}</span><b>{n("ready for doctor")}</b><small>{waitFor.length ? `longest wait ${Math.max(...waitFor)} min` : "nobody waiting"}</small></div>
        <div className="stat"><span>In intake</span><b>{n("waiting for intake")}</b><small>with the technician</small></div>
        <div className="stat"><span>Signed today</span><b>{n("signed")}</b><small className={n("ready for doctor") ? "" : "dn"}>{n("ready for doctor") ? `${n("ready for doctor")} still to see` : "all caught up"}</small></div>
        <div className="stat"><span>Next up</span><b style={{ fontSize: 15, lineHeight: "26.4px" }}>{first ? `${first.last_name}, ${first.first_name}` : "nobody"}</b><small>{first ? first.chief_complaint ?? "" : "the list is clear"}</small></div>
      </div>
      <div className="tabs" role="tablist">
        {TABS.map(([label, st], k) => (
          <button key={label} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>
            {label}<b>{sorted.filter((e) => st.includes(stage(e))).length}</b></button>))}
      </div>
      <div className="qlist">
        {shown.length === 0 && <p className="empty">{rows.length === 0 ? "No visits yet today. Patients appear here when the front desk checks them in." : "Nobody in this list right now."}</p>}
        {shown.map((e, k) => {
          const st = stage(e), a = age(e.dob), head = k === 0 || stage(shown[k - 1]) !== st;
          return (
            <div key={e.encounter_id} style={{ display: "contents" }}>
              {head && <div className="grp"><i className={"sdot " + GROUP[st][1]} aria-hidden="true" />{GROUP[st][0]} <em>{shown.filter((x) => stage(x) === st).length}</em></div>}
              <button className={"li" + (e === first ? " sel" : "")} onClick={() => open(e)}>
                <span className="tm">{time(e.created_at)}</span>
                <span><b>{e.last_name}, {e.first_name}</b> <span className="m">{a != null && `· ${a} y `}· {e.chief_complaint ?? "no reason given"}</span>
                  <span className="m" style={{ display: "block" }}>{e.intake_done_at ? `checked in ${time(e.created_at)} · intake done ${time(e.intake_done_at)}${st === "ready for doctor" ? ` · waiting ${mins(e.intake_done_at)} min` : ""}` : `checked in ${time(e.created_at)} · intake not finished`}</span></span>
                <span className="r"><span className={"pill " + CLS[st]}>{st}</span>{e === first && <span className="pill dark">Open ↵</span>}</span>
              </button>
            </div>);
        })}
      </div>
    </Shell>
  );
}
