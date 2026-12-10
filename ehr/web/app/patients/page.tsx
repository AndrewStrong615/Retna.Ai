"use client";
// Find or register a patient, then open the chart.
import { go } from "@/lib/api";
import { Shell } from "@/components/Shell";
import { PatientPicker } from "@/components/PatientPicker";

export default function Patients() {
  return (
    <Shell title="Patients">
      <div className="card"><PatientPicker action="Open chart" onPick={(p) => go(`/patient?id=${p.patient_id}`)} /></div>
    </Shell>
  );
}
