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
  const [err, setErr] = useState("");
  useEffect(() => {
    setMe(role());
    const load = () => api("/encounters").then(setRows).catch((x) => setErr(errText(x)));
    load();
    const t = setInterval(load, 10000);   // picks up check-ins and finished intakes without a reload
    return () => clearInterval(t);
  }, []);
  const order = me === "technician" ? ["waiting for intake", "ready for doctor", "signed", "billed"] : ["ready for doctor", "waiting for intake", "signed", "billed"];
  const sorted = [...rows].sort((a, b) => order.indexOf(stage(a)) - order.indexOf(stage(b)));
  const open = (e: any) => go((me === "technician" && !["signed", "billed"].includes(e.status) ? "/intake?id=" : "/visit?id=") + e.encounter_id);

  async function startWalkIn(pid: string) {
    try { const e = await api("/encounters", { body: { patient_id: pid } }); go((me === "technician" ? "/intake?id=" : "/visit?id=") + e.encounter_id); }
    catch (x) { setErr(errText(x)); }
  }

  return (
    <Shell title={me === "technician" ? "Intake queue" : "Today's encounters"}>
      {err && <p className="bad">{err}</p>}
      <div className="card list">
        {sorted.length === 0 && <p className="muted">No visits yet today. Patients appear here when the front desk checks them in.</p>}
        {sorted.map((e) => (
          <button key={e.encounter_id} onClick={() => open(e)}>
            <span>{e.last_name}, {e.first_name} <span className="muted">{e.chief_complaint ?? ""}</span></span>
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
