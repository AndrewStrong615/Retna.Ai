"use client";
// What only the public demo shows (NEXT_PUBLIC_DEMO=1).
import { useEffect, useState } from "react";
import { engineState, kept, NOT_HERE, NOT_KEPT } from "@/lib/demo_engine";

// Everything a visitor could look for and not find. A part that is added to the demo leaves this sentence.
export const LEFT_OUT = "The note, its questions, the drug checks and the codes come from the real system's own code, running in your browser (its simple note maker, not the AI one). Not in this demo: scans and photos, letters to other doctors, " +
  "filing another doctor's report, the patient's take-home page and glasses prescription, a copy of the record for the patient, statements and receipts on paper, target pressures with the corneal thickness and angle of earlier visits, the warnings while a technician types (urgent pressure or vision, dilating drops), moving urgent patients to the top, what the chart holds since the last pressure when today's is up, billing of the injected drug itself, joining two charts of one person, bringing patients from an old system, a second insurer or a plan held by somebody else, patients' phone calls to the doctor, entering opening hours and days away, staff accounts and the record of who opened a chart. Schedule, tasks, claims and payments are simplified.";

export function DemoBanner() {
  const [s, set] = useState<string>(engineState);
  useEffect(() => { const f = () => set(kept ? engineState : "full"); f(); addEventListener("demo-engine", f); return () => removeEventListener("demo-engine", f); }, []);
  return <span role="status">{s === "full" ? NOT_KEPT : s === "loading" ? "DEMO: loading the note maker and its checks (about 10 MB, once)…" : s === "broken" ? NOT_HERE
    : "DEMO: runs only in your browser with made-up patients. No server, nothing is sent or billed."}</span>;
}

// Three dictations to try without typing. They name no measurements, so they fit every patient of the demo; the last one holds two mistakes for the checks to find.
export const READY: [string, string][] = [
  ["Dry eye check", "Lids clear both eyes. Cornea OD 2+ punctate staining, OS 1+ punctate staining. Anterior chamber deep and quiet both eyes. Lens clear both eyes. Assessment: dry eye OU. Plan: start cyclosporine 0.05% OU twice daily. Warm compresses at night. Return in 3 months."],
  ["Eye injection", "Macula OD subretinal fluid. Macula OS few drusen. OCT macula done today. Eylea injection OD today, tolerated well. Assessment: wet AMD OD. Plan: return in 4 weeks."],
  ["With two mistakes to catch", "Patient reports a sulfa allergy. Cornea clear both eyes. Optic nerve OD 0.7 cup, OS 0.6 cup. Assessment: open angle glaucoma OU, corneal abrasion OS. Plan: start dorzolamide 2% OS three times daily. Return in 6 weeks."],
];
export function ReadyDictations({ onPick }: { onPick: (text: string) => void }) {
  return <p className="small ready" data-testid="ready-dictations">Or try one that is ready: {READY.map(([name, text]) => <button key={name} type="button" className="mini" onClick={() => onPick(text)}>{name}</button>)}</p>;
}
