"use client";
// "Is this the right chart?" over the dictated words, only when something that was said speaks of somebody else (lib/encounter/useWrongChart.ts), or when the physician says so.
// Two answers: it is right, or the words go to another open visit of theirs. No patient is chosen in advance; the one who was named only stands first.
// Other patients' names stand on this list alone: never read aloud, never on the page for the patient.
import { useEffect, useRef, useState } from "react";
import { leaveAnyway } from "@/lib/keys";
import type { useEncounter } from "@/lib/encounter/useEncounter";
import type { Entered, Mark } from "@/lib/encounter/adapter";
import type { Wanted } from "@/lib/encounter/useWrongChart";
import { ageOn } from "@/lib/encounter/model";
import { link } from "@/lib/api";
import { TryAgain } from "../TryAgain";

type E = ReturnType<typeof useEncounter>;
const WHAT: Record<Entered["kind"], string> = { allergies: "Allergy: ", problems: "Problem: ", medications: "Medicine: ", "next-time": "For the next visit: ", treatments: "Treatment: ", target: "", read: "", asked: "", off: "", reminder: "Reminder: ", lenses: "", use: "On the medication list: " };
/** What cannot be undone here: where it is. */
const THERE: Partial<Record<Entered["kind"], string>> = { target: "change it below the pressure", read: "read the scan again there", asked: "go through the list again with this patient", off: "enter it again if it was right", lenses: "there is no button for it: tell your administrator" };
const quoted = (all: Mark[]) => all.map((m) => `“${m.quote.replace(/[.,;:!?]+$/, "")}”`).join(all.length === 2 ? " and " : ", ");
/** Where the words about somebody else begin, when words that may still be this patient's stand before them. "Wrong chart." at the very end speaks of all of them. */
const from = (all: Mark[], text: string) => { const m = all.filter((x) => x.kind !== "said" || Array.from(text).slice(x.at).join("").trim().length > x.quote.length + 3).sort((a, b) => a.at - b.at)[0]; return m && Array.from(text).slice(0, m.at).join("").trim().split(/\s+/).length > 3 ? m : null; };

/** live: the microphone is on, or the last words are still being written down. stop: end it. on: what waited for the answer goes on now. */
export function WrongChart({ w, live, stop, on }: { w: E; live: boolean; stop: () => void; on: (what: Wanted) => void }) {
  const c = w.whose, l = c.list, [part, setPart] = useState<{ text: string; all: boolean } | null>(null), [owner, setOwner] = useState<{ of: string; who: "mine" | "both" | "theirs" } | null>(null), root = useRef<HTMLElement>(null), inside = useRef(false);
  // a button that goes away with its press hands the cursor on, else the next letter is a shortcut (K = another patient)
  useEffect(() => { if (!inside.current || (document.activeElement && document.activeElement !== document.body)) return; if (root.current) root.current.focus({ preventScroll: true }); else { inside.current = false; if (!matchMedia("(pointer: coarse)").matches) document.getElementById("tx")?.focus({ preventScroll: true }); } });
  if (!l && !c.marks.length) return null;
  const once = (f: () => unknown) => (e: React.MouseEvent) => { if (e.detail < 2) void f(); };      // the second click of a double click must not press what stands there next
  const first = w.enc.first_name, me = `${first} ${w.enc.last_name}`, age = ageOn(w.enc.dob), off = !!c.busy || c.unsure, writing = w.gen.status === "processing" || w.sign.status === "submitting";
  const v = l?.v, marks = v?.marks ?? c.marks, said = marks.filter((m) => m.kind !== "moved"), begin = l && v ? from(marks, l.text) : null, chosen = !begin ? true : part?.text === l!.text ? part.all : null;
  // whose the note here is: known, or asked (after the box was emptied or changed nothing in the words can tell)
  const note = v?.whose_note.find((x) => x.at === (chosen === false ? begin!.at : 0)), key = JSON.stringify([l?.text, note]), who = note?.note !== "ask" ? null : owner?.of === key ? owner.who : "?", goes = !!note && (note.note === "goes" || who === "both" || who === "theirs");
  return <section className="asst chartq" ref={root} tabIndex={-1} aria-label="Is this the right chart?" data-testid="wrong-chart" onFocus={() => { inside.current = true; }} onBlur={(e) => { if (e.relatedTarget && !e.currentTarget.contains(e.relatedTarget)) inside.current = false; }}>
    <p role="alert"><b>Is this the right chart?</b> {said.length > 0 && <>You said {quoted(said)}. </>}{marks.length > said.length && <>{quoted(marks.filter((m) => m.kind === "moved"))} was moved from here to another visit before: if it belongs there, take it out of the text here. </>}This is <b>{me}</b>{age != null && `, ${age}`}.</p>
    {!l && <p className="acts"><button className="mini" onClick={once(() => on(c.yes()))} disabled={writing} data-testid="chart-yes">Yes, this is {first}</button>
      <button className="mini" onClick={once(() => { stop(); c.ask(); })} disabled={writing} data-testid="chart-move">Move the words</button></p>}
    {l && <>
      <TryAgain what="Your visits could not be loaded:" err={v ? "" : l.err ?? ""} again={c.again} />
      {!v && !l.err && <p className="muted">Loading…</p>}
      {v?.recorded && <p data-testid="chart-recorded">A conversation was recorded at this visit, so its words cannot be moved. Discard the recording if it belongs to somebody else.</p>}
      {v && !v.recorded && !l.text.trim() && !v.note && <p data-testid="chart-empty">Nothing is dictated here yet, so there is nothing to move.</p>}
      {v && !v.recorded && v.note && note?.note === "stays" && chosen !== null && <p data-testid="chart-other-note">{l.text.trim() ? "The note here was made of other words, so it stays. Is it the other patient’s, too?" : "The text box is empty, so there are no words to move."}{" "}
        <button type="button" className="mini" disabled={off || writing || live || !w.made.trim()} onClick={once(() => w.setText([w.made.trim(), w.transcript.trim()].filter(Boolean).join("\n"), false))} data-testid="chart-note-words">Put the note’s words into the box</button></p>}
      {v && !v.recorded && !!l.text.trim() && <>
        {begin && <div className="which" role="group" aria-label="Which words?"><b>Which words?</b><button type="button" className="mini" aria-pressed={chosen === false} disabled={off} onClick={once(() => setPart({ text: l.text, all: false }))} data-testid="chart-from">From “{begin.quote}” on</button>
          <button type="button" className="mini" aria-pressed={chosen === true} disabled={off} onClick={once(() => setPart({ text: l.text, all: true }))} data-testid="chart-all">All of them</button></div>}
        {note?.note === "ask" && chosen !== null && <div className="which" role="group" aria-label="Whose is the note here?" data-testid="chart-whose-note"><p><b>Whose is the note that was made here?</b>{note.both && <> Also in it: “{note.both}”</>}{note.only && <> Only in the note: “{note.only}”</>}</p>
          {([["mine", `${first}’s: it stays`], ["both", `Both: it goes, “${note.only.length > 60 ? `${note.only.slice(0, 60).trim()}…` : note.only}” stays here as words`], ["theirs", "The other patient’s: it goes"]] as const).filter(([k]) => k !== "both" || note.only).map(([k, label]) =>
            <button key={k} type="button" className="mini" aria-pressed={who === k} disabled={off} onClick={once(() => setOwner({ of: key, who: k }))} data-testid={`chart-note-${k}`}>{label}</button>)}</div>}
        {v.visits.length > 0 && <p>{chosen === null || who === "?" ? "Then choose the visit they belong to:" : "Move the words to:"}</p>}
        <ul className="visits" data-testid="chart-visits">{v.visits.map((x) => { const name = `${x.first_name} ${x.last_name}`; return <li key={x.encounter_id}>
          {x.signed || x.recorded ? <span><b>{name}</b>, {x.age}. {x.signed ? "This visit is signed: write it there as a correction." : "A conversation was recorded there, so no words can be added."} <a className="btn" href={link(`/visit?id=${x.encounter_id}`)}>Open it</a></span>
            : <button type="button" disabled={!!c.busy || writing || live || chosen === null || who === "?" || l.text !== w.transcript} onClick={once(() => c.move(x.encounter_id, name, chosen ? 0 : begin!.at, who === null ? null : goes ? "goes" : "stays", who === "theirs"))} data-testid="chart-to"><b>{name}</b>, {x.age}{x.chief_complaint ? ` · ${x.chief_complaint}` : ""}{x.note_started ? " · has a note, the words are added behind it" : ""}</button>}</li>; })}</ul>
        {v.missing && <p data-testid="chart-missing">No open visit of yours today is for “{v.missing}”. Open that visit first (or have the front desk check them in), then come back: the words are kept here.</p>}
        {!v.missing && v.visits.length === 0 && <p data-testid="chart-missing">You have no other open visit today. Open the right patient’s visit first, then come back: the words are kept here.</p>}
        {live && <p className="muted" role="status">Your last words are still being written down.</p>}
        {goes && chosen !== null && <p className="small" data-testid="chart-note">The note that was made here goes away with its words. It is made anew at the other visit: what you corrected, answered or pressed in it does not go along.</p>}
        {goes && v.pressed.length > 0 && <p className="small" data-testid="chart-pressed">Told to the note, {chosen === false ? "kept here as words" : "goes along as words"}: {v.pressed.map((x) => `“${x}”`).join(" ")}</p>}
      </>}
      {v && v.entered.length > 0 && <div className="small" data-testid="chart-entered"><p>You also did this on {first}’s chart today. It stays, unless you take it off:</p><ul>{v.entered.map((x) => <li key={x.kind + x.id}><span>{WHAT[x.kind]}{x.text}</span>
        {THERE[x.kind] ? <span className="muted"> ({THERE[x.kind]})</span> : <button type="button" className="mini" disabled={off} onClick={once(() => c.remove(x))}>Take off</button>}</li>)}</ul></div>}
      {c.err && <p className="bad" role="alert" data-testid="chart-err">{c.err}</p>}
      <p className="acts"><button className="mini" disabled={!!c.busy} onClick={once(() => (c.unsure ? c.close() : on(c.yes())))} data-testid="chart-stay">{c.unsure ? "Leave them here" : `This is ${first}: leave them here`}</button></p></>}
  </section>;
}

/** The words are in the other visit now: nothing of this page may save or show them any more. */
export function MovedAway({ w }: { w: E }) {
  const c = w.whose, opened = useRef(false), first = w.enc.first_name;
  useEffect(() => { if (!opened.current) { opened.current = true; c.go(); } }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  return <div className="banner2 ok" role="status" data-testid="chart-moved"><span><b>The words are in {c.gone!.name}’s visit now</b>, and no longer in {first}’s.</span>
    <button className="primary" onClick={() => c.go()}>Open {c.gone!.name}</button><button onClick={() => { leaveAnyway(); location.reload(); }} data-testid="chart-back">Stay with {first}</button></div>;
}
