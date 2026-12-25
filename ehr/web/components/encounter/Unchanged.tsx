"use client";
// The patient who comes back unchanged: the last exam to read, and the lines of it that "exam unchanged" may bring into today's note.
import { Fragment } from "react";
import { dateWords } from "@/lib/time";
import { EXAM, type Unchanged } from "@/lib/encounter/model";
import { EyeB } from "./Header";
import "./signing.css";

const named = (k: string) => EXAM.find(([x]) => x === k)?.[1] ?? k.replace(/_/g, " ");
/** "Cataract surgery on 2026-10-01" as the rest of the page writes days. */
export const withDays = (s: string) => s.replace(/\b\d{4}-\d\d-\d\d\b/g, (d) => dateWords(d));

/** What the last exam holds and one press does not file, each with the reason and its old words. What today's words rule out is folded; the rest stands open: it is still to be written. */
export function NotOffered({ out }: { out: NonNullable<Unchanged["out"]> }) {
  const today = out.filter((o) => o.why.startsWith("today:")), open = out.filter((o) => !o.why.startsWith("today:"));
  const line = (o: (typeof out)[number], i: number) => <div key={i} className="small"><b>{named(o.structure)}</b> <EyeB eye={o.eye} /> {o.was && <>then “{o.was}” · </>}<span className="muted">{withDays(o.why)}</span></div>;
  return <>{open.length > 0 && <div data-testid="not-offered-open"><div className="small">Not offered, please write it:</div>{open.map(line)}</div>}
    {today.length > 0 && <details className="why" data-testid="not-offered"><summary>Not offered: {[...new Set(today.map((o) => named(o.structure).toLowerCase()))].join(", ")}</summary>{today.map(line)}</details>}</>;
}

/** The last signed exam, as its note has it: to read, never a source for today's note by itself. */
export function LastExam({ exam, open }: { open?: boolean; exam?: { on: string; provider: string; findings: Record<string, string>; since: Record<string, string>; amended: string[] } | null }) {
  if (!exam) return null;
  const f = exam.findings, since = (k: string) => exam.since[k] && exam.since[k] !== exam.on ? <span className="muted small since">unchanged since {dateWords(exam.since[k])}</span> : null;
  return <details className="lastexam" open={open} data-testid="last-exam"><summary>Exam of {dateWords(exam.on)}</summary>
    {exam.amended.map((a) => <p key={a}><b>Corrected later:</b> {a}</p>)}
    <table className="signedexam"><thead><tr><th scope="col"><span className="sr">Structure</span></th><th scope="col">Right · <EyeB eye="OD" /></th><th scope="col">Left · <EyeB eye="OS" /></th></tr></thead>
      <tbody>{EXAM.filter(([k]) => f[`${k}_od`] || f[`${k}_os`]).map(([k, label]) => <tr key={k}><th scope="row">{label}</th>
        {["od", "os"].map((e) => <td key={e}>{f[`${k}_${e}`] ? <Fragment>{f[`${k}_${e}`]}{since(`${k}_${e}`)}</Fragment> : <span className="muted">not examined</span>}</td>)}</tr>)}</tbody></table>
    {f.eom && <p><b>Motility:</b> {f.eom}</p>}
  </details>;
}
