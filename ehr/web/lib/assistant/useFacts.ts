"use client";
// Facts about the patient told to the assistant (facts.ts), each one line on the page (components/encounter/Told.tsx). What the drug check reads as an allergy or a disease is put
// where it reads it AT ONCE: before a note at the end of the dictated text, with a note among its told sentences. A press is only needed for the allergy or problem list.
// Everything else is an ordinary ready line: its words wait for "Add to your words" / "Add to the note".
import { useEffect, useRef, useState } from "react";
import { api, errText } from "@/lib/api";
import { factOf, type FactRow } from "@/lib/encounter/adapter";
import { stands } from "@/lib/encounter/model";
import type { useEncounter } from "@/lib/encounter/useEncounter";
import { unsure } from "./answer";
import type { Fact } from "./facts";

type Entry = { path: string; body: object };
export type Told = { id: number; visit: string; say: string; rows: FactRow[]; /** a question or a fact ("Latex allergy"): it counts only once it is pressed */ loose: boolean;
  /** put there by the assistant, so it can take it back */ mine: boolean; /** what the press entered, and how each is taken off again */ entered: Entry[]; busy?: boolean; err?: string };
const MISTAKE = "Entered by mistake at the visit assistant";
export const listOf = (rows: FactRow[]) => (rows[0]?.list === "problems" ? "problem list" : "allergy list");

export function useFacts(w: ReturnType<typeof useEncounter>, on: boolean, page: { tell: (s: string) => void; ready: (say: string) => void; refuse: (say: string) => void }) {
  const [all, setAll] = useState<Told[]>([]), [looking, setLooking] = useState<{ id: number; visit: string; say: string }[]>([]), ids = useRef(0);
  const now = useRef({ w, all, page }); now.current = { w, all, page };
  const visit: string | undefined = w.enc?.encounter_id;
  const patch = (id: number, x: Partial<Told>) => setAll((a) => a.map((t) => (t.id === id ? { ...t, ...x } : t))), close = (id: number) => setAll((a) => a.filter((t) => t.id !== id));
  const spot = (t: Pick<Told, "say">) => { const { w } = now.current, low = t.say.toLowerCase(); return { text: stands(w.transcript.toLowerCase(), low) || stands(w.made.toLowerCase(), low), made: stands(w.made.toLowerCase(), low), note: !!w.note?.told?.includes(t.say) }; };
  /** Where every drug check reads it. False: not possible right now. */
  const put = (say: string): boolean => {
    const { w } = now.current; if (w.note) return w.noteFact(say, true);
    const t = w.transcript.trimEnd(); w.setText(!t ? say : /[.?!]$/.test(t) ? `${t} ${say}` : `${t}\n${say}`); return true;
  };
  /** written: the words stand in the dictated text by themselves (asked by a press while dictating). */
  const take = (told: Fact[], written: boolean) => {
    const { w } = now.current, visit = w.enc.encounter_id;
    for (const f of told) {
      if (f.kind === "target") { w.enc.context?.pressure ? dispatchEvent(new CustomEvent("aetheris:target", { detail: f.eye })) : written ? 0 : page.ready(f.say); page.tell(w.enc.context?.pressure ? "Please type the target yourself, in its box. No number is filled in." : "There is a box for the target pressure only when glaucoma is on file."); continue; }
      if (now.current.all.some((t) => t.visit === visit && t.say === f.say)) continue;
      const id = ++ids.current; setLooking((a) => [...a, { id, visit, say: f.say }]);
      factOf(visit, f.say).then((l) => {
        const { w, page } = now.current; if (w.enc?.encounter_id !== visit) return;
        const doubt = !!unsure(w.enc), rows = doubt ? [] : l.rows, there = doubt ? [] : l.there;      // whose list? Its words count all the same
        if (f.kind === "maybe") { if (rows.length) setAll((a) => [...a, { id, visit, say: f.say, rows, loose: true, mine: false, entered: [] }]); return; }
        if (!l.counts && there.length) return page.tell(`${there.join(". ")}. Nothing was added.`);
        if (!l.counts) return written ? undefined : f.kind === "list" ? page.refuse(f.say) : page.ready(f.say);
        const had = written || spot(f).text; if (!had && !put(f.say)) return page.ready(f.say);
        setAll((a) => [...a, { id, visit, say: f.say, rows, loose: false, mine: !had, entered: [] }]); if (there.length) page.tell(`${there.join(". ")}.`);
      }).catch(() => { if (now.current.w.enc?.encounter_id === visit && !written && f.kind !== "maybe") now.current.page.ready(f.say); }).finally(() => setLooking((a) => a.filter((x) => x.id !== id)));
    }
  };
  // a note made anew may come without it: then it is put back. Taken out of the text by the doctor before there is a note: it is over
  const told = w.note?.told; useEffect(() => { for (const t of now.current.all) if (t.visit === visit && t.mine && !t.busy) { const at = spot(t); if (!at.text && !at.note) { if (w.note) put(t.say); else if (!t.entered.length) close(t.id); } } }, [w.transcript, w.made, told, w.editable]);   // eslint-disable-line react-hooks/exhaustive-deps
  /** Its words can still be taken out again: nobody dictated them and no note was made with them. */
  const canTake = (t: Told) => t.mine && !spot(t).made;
  const takeBack = (id: number) => {
    const t = now.current.all.find((x) => x.id === id), { w, page } = now.current; if (!t || t.busy) return;
    if (spot(t).note && !w.noteFact(t.say, false)) return patch(id, { err: "The note cannot be changed right now. Press again in a moment." });
    const at = w.transcript.toLowerCase().lastIndexOf(t.say.toLowerCase()); if (at >= 0) w.setText((w.transcript.slice(0, at).trimEnd() + " " + w.transcript.slice(at + t.say.length).trimStart()).trim());
    close(id); page.tell(`Taken back: “${t.say}”`);
  };
  /** The press: exactly the rows on the line. Looked up once more first, so that nothing is entered twice. */
  const enter = async (id: number) => {
    const t = now.current.all.find((x) => x.id === id); if (!t || t.busy || t.entered.length) return;
    const pid = now.current.w.enc.patient_id, done: Entry[] = []; patch(id, { busy: true, err: "" }); let err = "";
    try {
      const l = await factOf(t.visit, t.say), rows = t.rows.filter((r) => l.rows.some((x) => x.label === r.label));
      for (const r of rows) {
        if (r.list === "allergies") { const a = await api<{ allergy_id: string }>(`/patients/${pid}/allergies`, { body: { substance: r.substance, reaction: r.reaction } }); done.push({ path: `/allergies/${a.allergy_id}/remove`, body: { reason: MISTAKE } }); }
        else { const p = await api<{ problem_id: string }>(`/patients/${pid}/problems`, { body: { description: r.description, eye: "NA" } }); done.push({ path: `/problems/${p.problem_id}/end`, body: { outcome: "mistake", reason: MISTAKE } }); }
      }
      if (!rows.length) { close(id); now.current.page.tell(`${t.rows.map((r) => r.label).join(", ")}: on the ${listOf(t.rows)} already.`); }
    } catch (x) { err = `Not everything was entered: ${errText(x)}`; }
    patch(id, { busy: false, err, entered: done }); if (now.current.w.enc?.encounter_id === t.visit) void now.current.w.refreshChart();
  };
  const undo = async (id: number) => {
    const t = now.current.all.find((x) => x.id === id); if (!t || t.busy) return; patch(id, { busy: true, err: "" }); let left = t.entered, err = "";
    try { for (const e of t.entered) { await api(e.path, { body: e.body }); left = left.filter((x) => x !== e); } } catch (x) { err = `Still on the list: ${errText(x)}`; }
    patch(id, { busy: false, err, entered: left }); if (now.current.w.enc?.encounter_id === t.visit) void now.current.w.refreshChart();
  };
  return { list: on ? all.filter((t) => t.visit === visit) : [], /** being checked: nothing is signed meanwhile */ waits: looking.find((x) => x.visit === visit)?.say ?? "", take, enter, undo, takeBack, canTake, close };
}
