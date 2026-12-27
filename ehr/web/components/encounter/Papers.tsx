"use client";
// The papers signing writes that are no letters to doctors (backend/app/papers.py): a note for work or school, and the facts for the insurer. One line each in the signing window.
// Days or an eye that nobody said are one press here; left open, the front desk asks. Nothing is filled in for the physician.
import { useRef } from "react";
import type { Paper, PaperChoice } from "@/lib/encounter/adapter";
import { addDays, monthDay } from "@/lib/encounter/papers";
import { noRepeat } from "@/lib/keys";

const DAYS: [string, number][] = [["Today", 1], ["2 days", 2], ["3 days", 3], ["1 week", 7]];
const EYES = [["OD", "Right"], ["OS", "Left"], ["OU", "Both"]] as const;

// Something said behind the request may change the paper, or a length was said that is not sure ("two days ... make the note three days"): the physician reads the words and chooses, nothing is chosen for them.
const Doubt = ({ p }: { p: Paper }) => p.doubt || p.heard ? <span className="small" data-testid="paper-doubt">{p.doubt ? "Said afterwards" : "Said"}: “{p.doubt ?? p.said}”</span> : null;

export function PaperRows({ papers, day, on, set }: { papers: Paper[]; day: string; on: Record<string, PaperChoice>; set: (x: Record<string, PaperChoice>) => void }) {
  const until = useRef<Record<string, string>>({});
  return <><dt>{papers.length > 1 ? "Papers" : "Paper"}</dt><dd data-testid="sum-papers" data-tablast>{papers.map((p) => {
    const c = on[p.key], pick = (x: Omit<PaperChoice, "key">) => set({ ...on, [p.key]: { key: p.key, ...x } });
    const off = () => { const { [p.key]: _, ...rest } = on; set(rest); };
    const last = c?.days === "dates" ? c.ends! : null;
    return <div key={p.key} className="paperrow">{c ? p.label : <s>{p.label}</s>}{" "}
      <span className="muted small">· {!c ? p.off || p.why === "dictation" ? "dictated, but not in this note" : "will not be written" : p.blocked ? p.blocked : p.says ?? "the front desk prints it"}</span>{" "}
      <button className="link" aria-label={`${c ? "Take off" : "Write"}: ${p.label}`} onKeyDown={noRepeat} onClick={(e) => { if (e.detail < 2) { if (c) off(); else pick({}); } }}>{c ? "Take it off" : "Write it"}</button>
      {c && p.need === "days" && <div className="paperpick" role="group" aria-label={`${p.label}: for how long?`}><Doubt p={p} />
        <button className="mini" aria-pressed={c.days === "visit only"} onClick={() => pick({ days: "visit only" })}>Only that they were here</button>
        {DAYS.map(([t, n]) => <button key={t} className="mini" aria-pressed={last === addDays(day, n - 1)} onClick={() => pick({ days: "dates", starts: day, ends: addDays(day, n - 1) })}>{t}</button>)}
        <label className="small">to <input type="date" aria-label={`${p.label}: last day`} min={day} max={addDays(day, 100)} defaultValue={until.current[p.key]} onChange={(e) => { const v = e.target.value; until.current[p.key] = v; if (v >= day && v <= addDays(day, 100)) pick({ days: "dates", starts: day, ends: v }); }} /></label>
        <span className="muted small" data-testid="paper-days">{last ? last === day ? `Excused on ${monthDay(day)}` : `Excused ${monthDay(day)} to ${monthDay(last)}` : c.days ? "No days off on it" : "For how long? Open: the front desk asks you"}</span></div>}
      {c && p.need === "eye" && <div className="paperpick" role="group" aria-label={`${p.label}: which eye?`}><Doubt p={p} />
        {EYES.map(([e, t]) => <button key={e} className="mini" aria-pressed={c.eye === e} onClick={() => pick({ eye: e })}>{t}</button>)}
        <span className="muted small">{c.eye ? "" : "Which eye? Open: the front desk asks you"}</span></div>}
    </div>; })}</dd></>;
}
