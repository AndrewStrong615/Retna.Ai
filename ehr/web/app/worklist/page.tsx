"use client";
// Today's encounters. Technicians open the intake screen, physicians the one-screen visit.
// Ready visits come first for the physician; waiting-for-intake first for the technician.
import { useEffect, useState } from "react";
import { api, errText, go, role, type Role } from "@/lib/api";
import { Shell } from "@/components/Shell";
import { PatientPicker } from "@/components/PatientPicker";

const stage = (e: any) => e.status === "signed" || e.status === "billed" ? e.status
  : e.intake_done_at ? "ready for doctor" : "waiting for intake";
const CLS: Record<string, string> = { "ready for doctor": "ok", "waiting for intake": "warn", signed: "", billed: "" };

export default function Worklist() {
  const [rows, setRows] = useState<any[]>([]);
  const [me, setMe] = useState<Role | null>(null);
  const [walkIn, setWalkIn] = useState(false);
  const [tab, setTab] = useState(0);
  const [err, setErr] = useState("");
  useEffect(() => {
    setMe(role());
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

  // Tabs with counts (queue pattern from Front / Featurebase): the doctor's default tab is "ready".
  const TABS: [string, string[]][] = [
    [me === "technician" ? "Needs intake" : "Ready to see", [me === "technician" ? "waiting for intake" : "ready for doctor"]],
    [me === "technician" ? "Sent to doctor" : "Waiting for intake", [me === "technician" ? "ready for doctor" : "waiting for intake"]],
    ["Done", ["signed", "billed"]],
    ["All", order],
  ];
  const shown = sorted.filter((e) => TABS[tab][1].includes(stage(e)));
  const first = sorted.find((e) => stage(e) === (me === "technician" ? "waiting for intake" : "ready for doctor"));
  const time = (s: string) => (s ? new Date(s).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "");

  return (
    <Shell title={me === "technician" ? "Intake queue" : "Today's encounters"}>
      {err && <p className="bad">{err}</p>}
      <div className="stats">
        {[["Ready for doctor", "ready for doctor"], ["Waiting for intake", "waiting for intake"], ["Signed today", "signed"]].map(([l, st]) => (
          <div className="stat" key={l}><span>{l}</span><b>{sorted.filter((e) => stage(e) === st || (st === "signed" && stage(e) === "billed")).length}</b></div>))}
        <div className="stat"><span>Next up</span><b style={{ fontSize: 16, lineHeight: "29px" }}>{first ? `${first.last_name}, ${first.first_name}` : "nobody waiting"}</b></div>
      </div>
      <div className="row between" style={{ marginBottom: 10 }}>
        <div className="tabs" role="tablist">
          {TABS.map(([label, st], n) => (
            <button key={label} role="tab" aria-selected={tab === n} className={tab === n ? "on" : ""} onClick={() => setTab(n)}>
              {label}<b>{sorted.filter((e) => st.includes(stage(e))).length}</b></button>))}
        </div>
        {first && (me === "provider" || me === "technician") &&
          <button className="primary big" onClick={() => open(first)}>{me === "technician" ? "Start next intake" : "See next patient"}: {first.last_name}, {first.first_name}</button>}
      </div>
      <div className="card list">
        {shown.length === 0 && <p className="muted">{rows.length === 0 ? "No visits yet today. Patients appear here when the front desk checks them in." : "Nobody in this list right now."}</p>}
        {shown.map((e) => (
          <button key={e.encounter_id} onClick={() => open(e)}>
            <span><span className="muted tm" style={{ display: "inline-block", minWidth: 80, fontSize: 12.5 }}>{time(e.created_at)}</span> <b>{e.last_name}, {e.first_name}</b> <span className="muted">{e.chief_complaint ?? ""}</span></span>
            <span className={"pill " + CLS[stage(e)]}>{stage(e)}</span>
          </button>
        ))}
      </div>
      {me === "provider" && (
        <div className="card">
          <button className="link" onClick={() => setWalkIn(!walkIn)}>{walkIn ? "Close" : "Walk-in or unscheduled visit"}</button>
          {walkIn && <PatientPicker action="Start visit" onPick={(p) => startWalkIn(p.patient_id)} />}
        </div>
      )}
    </Shell>
  );
}
