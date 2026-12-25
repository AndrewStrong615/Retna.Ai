"use client";
// Only when today's pressure is clearly up (backend/app/pressure_change.py decides): what the chart holds since the last one, as dated facts of that eye, the plan of last time
// word for word, and what the patient told the technician about the drops. No reason, no advice, nothing to press; nothing to say = no line.
import { dateWords } from "@/lib/time";
import { EyeB } from "./Header";

type Fact = { text: string; on: string; until: string | null; note?: string | null };
export type Change = { eyes: { eyes: string[]; on: string; amended: boolean; facts: Fact[] }[]; plan: { said: string; on: string; amended: boolean } | null; ask: string[] } | null | undefined;

const later = (amended: boolean) => (amended ? " (note amended later)" : "");
const words = (f: Fact) => `${f.text} ${dateWords(f.on)}${f.until ? `, stopped ${dateWords(f.until)}` : ""}${f.note ? ` (${f.note})` : ""}`;

export function SinceThen({ change, drops }: { change: Change; drops?: string | null }) {
  if (!change?.eyes.length && !change?.plan && !drops) return null;
  return <div className="goalwords since" data-testid="since-then">
    {change?.eyes.map((e) => <p key={e.eyes.join()}>{e.eyes.map((x) => <EyeB key={x} eye={x} />)} On the chart since {dateWords(e.on)}{later(e.amended)}: <b>{e.facts.map(words).join(" · ")}</b></p>)}
    {drops && <p>Pressure drops last used, as the patient says: <b>“{drops}”</b></p>}
    {change?.plan && <p>Plan of {dateWords(change.plan.on)}{later(change.plan.amended)}: <b>“{change.plan.said}”</b></p>}
  </div>;
}
