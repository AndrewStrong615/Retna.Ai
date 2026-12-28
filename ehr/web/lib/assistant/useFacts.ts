"use client";
// Facts about the patient told to the assistant (facts.ts), each one line on the page (components/encounter/Told.tsx). What the drug check reads as an allergy or a disease is put
// where it reads it AT ONCE: before a note at the end of the dictated text, with a note among its told sentences. A press is only needed for the allergy or problem list.
// Everything else is an ordinary ready line: its words wait for "Add to your words" / "Add to the note".
import { useEffect, useRef, useState } from "react";
import { api, errText } from "@/lib/api";
import { factOf, type FactRow } from "@/lib/encounter/adapter";
import type { useEncounter } from "@/lib/encounter/useEncounter";
import { unsure } from "./answer";
import { aboutIt, alsoFiles, FACTISH, holds, stillSaid, takesBack, type Fact } from "./facts";

type Entry = { row: FactRow; /** how it is taken off again */ path: string; body: object; /** the other drugs that may have been meant */ others?: FactRow[] };
export type Told = { id: number; visit: string; say: string; /** what the drug checks look for because of it */ reads: string[]; /** an allergy in it that they cannot read */ unread: string[]; /** not on the lists yet */ rows: FactRow[]; /** a question or a fact ("Latex allergy"): it counts only once it is pressed */ loose: boolean;
  /** put there by the assistant, so it can take it back */ mine: boolean; /** dictated: its words in the text are the doctor's */ dictated: boolean; /** what the press entered */ entered: Entry[]; /** about his medicines only: it stands in the box "What the patient takes" (Takes.tsx), not here */ meds?: boolean; busy?: boolean; err?: string };
/** An entry of the chart that words were about: only a press and a reason take it off. */
export type OnList = { id: string; visit: string; list: "allergies" | "problems"; label: string; busy?: boolean; err?: string };
const MISTAKE = "Entered by mistake at the visit assistant";
export const guess = (r: FactRow) => r.list === "allergies" && !!r.ask;
export const listOf = (rows: FactRow[]) => (new Set(rows.map((r) => r.list)).size > 1 ? "allergy and problem lists" : rows[0]?.list === "problems" ? "problem list" : "allergy list");
/** Where the statement stands in a text as sentences of its own, whatever case, spaces or full stop it has there ("Mother: has asthma." is not it). Behind words that were dictated without a full stop a sentence is known by its capital letter. */
const place = (text: string, say: string) => {
  const it = say.trim().replace(/[.!]+$/, "").split(/\s+/).map((x) => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("\\s+"), end = "(?:[.!]+(?=\\s|$)|(?=\\n|$))";
  const m = new RegExp(`(^|[.?!;\\n]\\s*)${it}${end}`, "i").exec(text) ?? (/^[A-Z]/.test(say.trim()) ? new RegExp(`((?<!\\b(?:[Nn]o|[Nn]ot|[Dd]enies|[Ww]ithout|[Mm]om|[Mm]other|[Dd]ad|[Ff]ather|[Bb]rother|[Ss]ister|[Ss]on|[Dd]aughter|[Ww]ife|[Hh]usband|[Nn]ever))\\s)${it}${end}`).exec(text) : null);
  return m && { at: m.index + m[1].length, end: m.index + m[0].length };
};
/** All of its sentences stand there, together or not: an instruction said between them is taken to a line of its own. */
const stands = (text: string, say: string) => !!place(text, say) || (say.match(/[^.!?]+[.!?]*/g) ?? []).every((x) => !x.trim() || !!place(text, x));

export function useFacts(w: ReturnType<typeof useEncounter>, on: boolean, page: { tell: (s: string) => void; ready: (say: string, tip?: string) => void; refuse: (say: string) => void }) {
  const [all, setAll] = useState<Told[]>([]), [looking, setLooking] = useState<{ id: number; visit: string; say: string }[]>([]), ids = useRef(0);
  const now = useRef({ w, all, looking, page }); now.current = { w, all, looking, page };
  const visit: string | undefined = w.enc?.encounter_id;
  const patch = (id: number, x: Partial<Told>) => setAll((a) => a.map((t) => (t.id === id ? { ...t, ...x } : t))), close = (id: number) => setAll((a) => a.filter((t) => t.id !== id));
  // the text as it is with what was put into it a moment ago: two answers of the server may come before the page is drawn again
  const box = useRef({ seen: "", text: "" }), words = () => (now.current.w.transcript === box.current.seen ? box.current.text : now.current.w.transcript);
  if (w.transcript !== box.current.seen) box.current = { seen: w.transcript, text: w.transcript };
  const write = (text: string) => { const { w } = now.current; box.current = { seen: w.transcript, text }; w.setText(text); };
  const spot = (say: string) => { const { w } = now.current; return { box: stands(words(), say), made: stands(w.made, say), note: !!w.note?.told?.includes(say) }; };
  const cut = (say: string) => { const t = words(), at = place(t, say); if (at) write((t.slice(0, at.at).trimEnd() + " " + t.slice(at.end).trimStart()).trim()); };
  /** Where every drug check reads it. False: not possible right now. */
  const put = (say: string): boolean => {
    const { w } = now.current; if (w.note) return w.noteFact(say, true);
    const t = words().trimEnd(); write(!t ? say : /[.?!]$/.test(t) ? `${t} ${say}` : `${t}\n${say}`); return true;
  };
  /** written: the words stand in the dictated text by themselves (asked by a press while dictating). */
  const take = (told: Fact[], written: boolean) => {
    const { w } = now.current, visit = w.enc.encounter_id, mine = turn.current;
    for (const f of told) {
      if (f.kind === "target") { w.enc.context?.pressure ? dispatchEvent(new CustomEvent("aetheris:target", { detail: f.eye })) : written ? 0 : page.ready(f.say); page.tell(w.enc.context?.pressure ? "Please type the target yourself, in its box. No number is filled in." : "There is a box for the target pressure only when glaucoma is on file."); continue; }
      if ([...now.current.all, ...now.current.looking].some((t) => t.visit === visit && t.say.toLowerCase() === f.say.toLowerCase())) continue;
      const id = ++ids.current; setLooking((a) => [...a, { id, visit, say: f.say }]);
      factOf(visit, f.say).then((l) => {
        const { w, page } = now.current; if (w.enc?.encounter_id !== visit) return;
        if (l.meds && !l.counts) {      // what he takes: compared with the list where the words count, so they are put there at once
          if (written) return; if (!l.meds.length) return f.kind === "maybe" ? undefined : page.tell("The medication list says so already. Nothing was changed.");
          if (f.kind === "maybe") return page.ready(f.say, "Is this new? Once it is added it is compared with the medication list.");
          const at = spot(f.say), had = at.box || at.made || at.note; if (!had && !put(f.say)) return page.ready(f.say);
          if (turn.current === mine) latest.current = { id, at: Date.now(), text: words() };      // "That was wrong."
          return setAll((a) => [...a, { id, visit, say: f.say, reads: [], unread: [], rows: [], entered: [], loose: false, mine: !had, dictated: at.box, meds: true }]);
        }
        const doubt = !!unsure(w.enc) || !!f.loose, rows = doubt ? [] : l.rows, there = doubt ? [] : l.there, unread = l.unread ?? [], line = { id, visit, say: f.say, reads: l.reads, unread, rows, entered: [] };      // whose list? Its words count all the same
        if (f.kind === "maybe") { if (rows.length) setAll((a) => [...a, { ...line, loose: true, mine: false, dictated: false }]); else if (l.counts && !there.length && !written) page.ready(f.say, "Is this new? Today’s drug checks look for it once it is added."); return; }
        if (!rows.length && there.length) return page.tell(`${there.join(". ")}. Nothing was added.`);
        if (!l.counts) return written ? undefined : f.kind === "list" ? page.refuse(f.say) : page.ready(f.say, unread.length ? `The drug checks cannot read ${unread.map((x) => `“${x}”`).join(", ")}: nothing is compared with it, and no list is changed.` : undefined);
        const at = spot(f.say); if (written && !at.box && !at.made && !at.note) return;      // taken out of the text or corrected there in the meantime
        const had = at.made || (!w.note && (written || at.box)); if (!had && !put(f.say)) return page.ready(f.say);
        // told in the same breath, but a finding or an instruction: among the told sentences nobody files it
        if (w.note && !had && !written) { if (f.also?.length) page.ready(f.also.join(" "), "Said beside the fact. This adds the words to the note."); if (!f.also?.length && !l.rows.length && !l.there.length && alsoFiles(f.say)) page.ready(f.say, "More is said here than an allergy or a disease. This adds the words to the note."); }
        if (turn.current === mine) latest.current = { id, at: Date.now(), text: words() }; setAll((a) => [...a, { ...line, loose: false, mine: !had, dictated: written || at.box }]); if (there.length) page.tell(`${there.join(". ")}.`);
      }).catch(() => { const { w, page } = now.current; if (w.enc?.encounter_id !== visit || f.kind === "maybe") return; if (written) page.tell(`Not looked up, no connection: “${f.say}” It stands in your text.`); else page.ready(f.say, "Not looked up, no connection. Today’s drug checks do not know it before it is added."); }).finally(() => setLooking((a) => a.filter((x) => x.id !== id)));
    }
  };
  // It counts as long as its line says so: a note made from other words, or anew, gets it back. Taken out of the text by the doctor it is over.
  const seen = useRef(new Set<number>()), told = w.note?.told; useEffect(() => { for (const t of now.current.all) if (t.visit === visit && !t.loose && !t.busy) {
    const at = spot(t.say); if (at.note || at.made || (at.box && !w.note)) { seen.current.add(t.id); continue; }
    if (w.note && t.mine) { if (w.noteFact(t.say, true) && !t.dictated) cut(t.say); }      // typed into the box of a note that was made without it
    else if (!at.box && seen.current.has(t.id)) { if (t.entered.length) { if (t.reads.length) patch(t.id, { reads: [], unread: [], mine: false }); } else close(t.id); }
  } }, [w.transcript, w.made, told, w.editable, all]);   // eslint-disable-line react-hooks/exhaustive-deps
  /** Its words can still be taken out again: nobody dictated them and no note was made with them. */
  const canTake = (t: Told) => t.mine && !spot(t.say).made;
  const takeBack = (id: number) => {
    const t = now.current.all.find((x) => x.id === id), { w, page } = now.current; if (!t || t.busy) return;
    if (spot(t.say).note && !w.noteFact(t.say, false)) return patch(id, { err: "The note cannot be changed right now. Press again in a moment." });
    if (!t.dictated) cut(t.say); close(id);
    const still = stillSaid(t, [words(), w.note ? w.made : "", ...(w.note?.told ?? []).filter((x: string) => x !== t.say)]);
    page.tell(`Taken back: “${t.say}”${still ? " Your words speak of it in another place too, and the drug checks read them there: please look." : ""}`);
  };
  // ---- "Sorry, he has no asthma.", "That was wrong.", "Remove sulfa from the allergy list."
  const latest = useRef<{ id: number; at: number; text: string } | null>(null), turn = useRef(0), [listed, setListed] = useState<OnList[]>([]);
  /** true: done, or the page says what to press. A text: an entry or a line is on the page with its button, this is said about it, and the words go on as before. null: not such a sentence, or about nothing that is here. */
  const takeOff = (text: string): true | string | null => {
    const off = takesBack(text), { w, page } = now.current, visit = w.enc?.encounter_id; if (!off || !visit) return null;
    const mine = now.current.all.filter((t) => t.visit === visit && !t.loose).reverse();
    if (off.last) {      // only what was told just now: an hour later "never mind" is about something else
      const l = latest.current, t = l && l.text === words() && Date.now() - l.at < 60_000 ? mine.find((x) => x.id === l.id) : null; return t ? back(t) : null;
    }
    const t = mine.find((x) => aboutIt(x, off.what)), told = () => (!t ? null : aboutIt(t, off.what) === "it" ? back(t) : `“${t.say}” can only be taken back as a whole. Please press Take back beside it, then tell what is still true.`);
    if (t && (!off.list || t.entered.length)) return told();
    const ctx = w.enc.context ?? {}, on: OnList[] = [...(ctx.allergies ?? []).filter((a: any) => holds(a.substance ?? "", off.what)).map((a: any) => ({ id: a.allergy_id, visit, list: "allergies" as const, label: a.substance })),
      ...(!off.list && !FACTISH.test(off.what) ? [] : ctx.problems ?? []).filter((p: any) => (p.status ?? "active") === "active" && holds(p.description ?? "", off.what)).map((p: any) => ({ id: p.problem_id, visit, list: "problems" as const, label: `${p.description}${["OD", "OS", "OU"].includes(p.eye) && !/\b(?:right|left|both|bilateral)\b/i.test(p.description) ? `, ${p.eye}` : ""}` }))];
    if (on.length) { const say = "Words take nothing off a list of the chart. Please press the button beside the entry."; setListed((l) => [...l.filter((x) => !on.some((y) => y.id === x.id)), ...on]); if (!off.list) return say; page.tell(say); return true; }
    if (t) return told();
    if (off.list && /allerg|problem/i.test(text)) { page.tell(`No entry of the allergy or problem list holds “${off.what}”.`); return true; }      // "Take latanoprost off the list" is about a medicine
    return null;
  };
  const back = (t: Told): true => {
    const { page } = now.current;
    if (t.entered.length) page.tell(`${t.entered.map((e) => e.row.label).join(", ")}: on the ${listOf(t.entered.map((e) => e.row))} now. Please press Undo beside it, then Take back.`);
    else if (!canTake(t)) page.tell(`“${t.say}” stands in the dictated words${spot(t.say).made ? " this note was made from" : ""}, and the drug checks read it there. Please correct it in the text.`);
    else takeBack(t.id);
    return true;
  };
  const mark = (id: string, x: Partial<OnList>) => setListed((l) => l.map((e) => (e.id === id ? { ...e, ...x } : e))), leave = (id: string) => setListed((l) => l.filter((e) => e.id !== id));
  /** The press beside an entry of the chart: with a reason, as on the chart itself. */
  const strike = async (e: OnList, outcome: "mistake" | "resolved" = "mistake") => {
    const reason = prompt(outcome === "resolved" ? `${e.label} is resolved? How is it known?` : `${e.label} was entered by mistake? Prescriptions will no longer be checked against this entry; what was said about it today still counts. Why was it wrong?`)?.trim(); if (!reason) return;
    mark(e.id, { busy: true, err: "" });
    try { await api(e.list === "allergies" ? `/allergies/${e.id}/remove` : `/problems/${e.id}/end`, { body: { reason, ...(e.list === "problems" && { outcome }) } }); leave(e.id); now.current.page.tell(`Off the ${e.list === "allergies" ? "allergy" : "problem"} list: ${e.label}.`); } catch (x) { mark(e.id, { busy: false, err: errText(x) }); }
    if (now.current.w.enc?.encounter_id === e.visit) void now.current.w.refreshChart();
  };
  /** The press: exactly the rows on the line. Looked up once more first, so that nothing is entered twice. `one`: the drug that was meant, when nobody can be sure from the words; the other guesses go. */
  const enter = async (id: number, one?: FactRow) => {
    const t = now.current.all.find((x) => x.id === id); if (!t || t.busy || !(one ? t.rows.includes(one) : t.rows.some((r) => !guess(r)))) return;
    const pid = now.current.w.enc.patient_id; let rows = one ? [one] : t.rows.filter((r) => !guess(r)), entered = t.entered, err = ""; patch(id, { busy: true, err: "" });
    try {
      const l = await factOf(t.visit, t.say), there = rows.filter((r) => !l.rows.some((x) => x.label === r.label)); rows = rows.filter((r) => !there.includes(r));
      if (there.length) now.current.page.tell(`${there.map((r) => r.label).join(", ")}: on the ${listOf(there)} already.`);
      for (const r of rows) {
        const back = r.list === "allergies" ? { path: `/allergies/${(await api<{ allergy_id: string }>(`/patients/${pid}/allergies`, { body: { substance: r.substance, reaction: r.reaction } })).allergy_id}/remove`, body: { reason: MISTAKE } }
          : { path: `/problems/${(await api<{ problem_id: string }>(`/patients/${pid}/problems`, { body: { description: r.description, eye: "NA" } })).problem_id}/end`, body: { outcome: "mistake", reason: MISTAKE } };
        entered = [...entered, { row: r, ...back, ...(one && { others: t.rows.filter((x) => x !== r && guess(x)) }) }]; rows = rows.filter((x) => x !== r);
      }
      const left = one ? t.rows.filter((r) => !guess(r)) : t.rows.filter(guess);      // sure ones wait for their press, guesses for theirs
      if (!entered.length && !left.length) close(id); rows = left;
    } catch (x) { err = `Not everything was entered: ${errText(x)}`; rows = t.rows.filter((r) => !entered.some((e) => e.row === r)); }
    patch(id, { busy: false, err, entered, rows }); if (now.current.w.enc?.encounter_id === t.visit) void now.current.w.refreshChart();
  };
  const undo = async (id: number) => {
    const t = now.current.all.find((x) => x.id === id); if (!t || t.busy) return; let { entered, rows } = t, err = ""; patch(id, { busy: true, err: "" });
    try { for (const e of t.entered) { await api(e.path, { body: e.body }); entered = entered.filter((x) => x !== e); rows = [...rows, e.row, ...(e.others ?? [])]; } } catch (x) { err = `Still on the list: ${errText(x)}`; }
    patch(id, { busy: false, err, entered, rows }); if (now.current.w.enc?.encounter_id === t.visit) void now.current.w.refreshChart();
  };
  return { list: on ? all.filter((t) => t.visit === visit && !t.meds) : [], meds: on ? all.filter((t) => t.visit === visit && t.meds) : [], /** being checked: nothing is signed meanwhile */ waits: looking.find((x) => x.visit === visit)?.say ?? "", take, enter, undo, takeBack, canTake, close, takeOff, /** something else was asked or told since */ past: () => { latest.current = null; turn.current++; }, listed: on ? listed.filter((e) => e.visit === visit) : [], strike, leave };
}
