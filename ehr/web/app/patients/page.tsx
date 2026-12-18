"use client";
// Find or register a patient, then open the chart.
import { go } from "@/lib/api";
import { Shell } from "@/components/Shell";
import { PatientPicker } from "@/components/PatientPicker";

export default function Patients() {
  return (
    <Shell crumb={<b>Patients</b>}>
      <div className="ph"><div><h1>Patients</h1><div className="sub">Find a chart by last name, “last, first” or date of birth. Ctrl K finds patients from any page.</div></div></div>
      <PatientPicker action="Open chart" onPick={(p) => go(`/patient?id=${p.patient_id}`)} />
    </Shell>
  );
}
