"use client";
// Find or register a patient, then open the chart.
import { useEffect, useState } from "react";
import { api, go, link } from "@/lib/api";
import { mayJoin } from "@/components/JoinCharts";
import { Shell } from "@/components/Shell";
import { PatientPicker, Who, type Patient } from "@/components/PatientPicker";

export default function Patients() {
  const [doubles, setDoubles] = useState<[Patient, Patient][]>([]);      // a help for quiet minutes: without an answer it is simply not there
  useEffect(() => { api("/auth/me").then(() => (mayJoin() ? api("/chart-doubles").then(setDoubles) : undefined)).catch(() => {}); }, []);   // a new tab knows the role only after an answer
  return (
    <Shell crumb={<b>Patients</b>}>
      <div className="ph"><div><h1>Patients</h1><div className="sub">Find a chart by any part of the name, the phone number or the birthday. Ctrl K finds patients from any page.</div></div></div>
      <PatientPicker action="Open chart" onPick={(p) => go(`/patient?id=${p.patient_id}`)} />
      {doubles.length > 0 && <div className="box" style={{ marginTop: 24 }} data-testid="doubles"><h3>Two charts, one person? <span className="r">allergies on one are not seen on the other</span></h3>
        {doubles.map(([a, b]) => <div key={a.patient_id + b.patient_id} className="row" style={{ marginTop: 8 }}><span style={{ flex: 1 }}><span style={{ display: "block" }}><Who p={a} /></span><Who p={b} /></span><a className="btn" href={link(`/join?a=${a.patient_id}&b=${b.patient_id}`)}>Compare</a></div>)}</div>}
    </Shell>
  );
}
