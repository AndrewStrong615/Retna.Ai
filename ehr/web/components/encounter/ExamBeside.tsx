"use client";
// Today's exam beside the last signed one: the answer to "compare the exam with last time", and one closed line below today's exam. What is laid beside what: lib/encounter/examBeside.ts.
// A doubtful chart, no visit or no note: nothing is compared, the reason is said, and the earlier words stand alone. Never on the page for the patient.
import { compare, differLine, joined, notCompared, nothing, ofLastExam, oneDay, takenOver, type Beside, type Now, type Pair, type Then, type Was } from "@/lib/encounter/examBeside";
import { dateWords } from "@/lib/time";
import { EyeB } from "./Header";

const EYE = { OD: "right eye", OS: "left eye", OU: "both eyes" };
const Before = ({ w, on }: { w: Was; on: string | null }) => <>{w.text}{w.on !== on && <span className="muted small"> · {dateWords(w.on)}</span>}{w.since && w.since !== w.on && <span className="muted small"> · unchanged since {dateWords(w.since)}</span>}</>;
const Today = ({ n }: { n: Now }) => <>{n.text}{n.tech && <span className="small"> (technician: {n.tech})</span>}{n.alone && <span className="muted small"> (technician)</span>}{n.since && <span className="muted small"> · taken over from {dateWords(n.since)}</span>}</>;
const Rows = ({ title, rows, id, on }: { title: string; rows: Pair[]; id: string; on: string | null }) => rows.length > 0 && <div data-testid={id}><h3>{title}</h3><ul>{joined(rows).map((p) => <li key={p.key + p.eye}>
  <span className="muted">{p.label}{p.label === "Motility" ? "" : `, ${EYE[p.eye]}`}: </span>{p.was && !p.now ? <Before w={p.was} on={on} /> : p.now && <Today n={p.now} />}{p.was && p.now && (p.was.on !== on || (p.was.since && p.was.since !== p.was.on)) && <span className="muted small"> · {dateWords(p.was.since ?? p.was.on)}</span>}</li>)}</ul></div>;

/** on: the one day of the earlier words, or null: then each of them names its own. */
function Compared({ then, b, on }: { then: Then; b: Beside; on: string | null }) {
  const day = on ? dateWords(on) : "Before";
  return <>{b.differ.length > 0 && <table className="signedexam beside" data-testid="beside-differ"><caption>Not the same words</caption><thead><tr><th scope="col"><span className="sr">Structure</span></th><th scope="col">{day}</th><th scope="col">Today</th></tr></thead>
    <tbody>{b.differ.map((p) => <tr key={p.key}><th scope="row">{p.label} {p.label !== "Motility" && <EyeB eye={p.eye} />}</th><td><Before w={p.was!} on={on} /></td><td><Today n={p.now!} /></td></tr>)}</tbody></table>}
    <Rows id="beside-same" title="The same words" rows={b.same} on={on} />
    <Rows id="beside-before" title={`Described ${on ? `on ${dateWords(on)}` : "before"}, not today`} rows={b.before} on={on} />
    <Rows id="beside-today" title={`Described today, not ${then.parts || !on ? "before" : `on ${dateWords(on)}`}`} rows={b.today} on={on} /></>;
}
const Corrected = ({ then }: { then: Then }) => <>{then.amended.map((a, i) => <p key={i} className="warn" data-testid="beside-corrected"><b>The note of {dateWords(a.on)} was corrected later:</b> {a.text}</p>)}</>;

type Visit = { encounter_id: string | null; findings?: Record<string, unknown> | null; context?: any };
type Review = { unchanged?: Record<string, string> } | null | undefined;
/** note: today's findings, null when there is no note yet. more: above another answer ("what changed since the last visit?"), so only when there is something to compare. */
export function ExamBeside({ then, enc, note, review, more }: { more?: boolean; then: Then; enc: Visit; note: Record<string, unknown> | null; review: Review }) {
  const why = notCompared(enc, note), b = compare(then, why ? null : note, why ? null : enc.findings, takenOver(review, enc.context?.last_exam, note)), on = oneDay(then), of = then.parts ? "of this part of the exam" : "of the exam";
  if (more && (why || !Object.keys(then.fields).length)) return null;
  return <section className="worked" data-testid="exam-beside"><h3>{why ? `The exam as it was described ${on ? `on ${dateWords(on)}` : "before"}` : `Today beside ${on ? dateWords(on) : "the last time each part was described"}`}</h3>
    {why && <p className="warn" data-testid="beside-why">{why}</p>}
    {Object.keys(then.fields).length === 0 && <p data-testid="beside-none">{nothing(then, dateWords).replace(/^./, (c) => c.toUpperCase())}</p>}
    {then.bare && <p data-testid="beside-bare">The visit of {dateWords(then.bare.on)} {then.bare.some ? "describes only pupils, movements or fields. They are not shown here." : "has no exam."}</p>}
    {then.mine && <p className="warn" data-testid="beside-mine">Only your own visits are read here.{then.theirs && ` A colleague’s visit of ${dateWords(then.theirs)} describes the exam as well.`}</p>}
    {then.parts && then.on && Object.values(then.fields).some((f) => f.on < then.on!) && <p data-testid="beside-older">The last signed exam, {dateWords(then.on)}, does not describe all of it, so there are older words below, with their day.</p>}
    <Corrected then={then} />
    {why ? <Rows id="beside-before" title="Described" rows={b.before} on={on} /> : <Compared then={then} b={b} on={on} />}
    {!why && !b.differ.length && !b.same.length && !b.today.length && <p data-testid="beside-empty">Nothing {of} is written today.</p>}
    <p className="muted small">The words of the notes. Other words may mean the same, and the same words may hide a difference.{!more && " Vision, pressure and test results are not compared here."}{!why && " Today’s note is not signed yet."}</p></section>;
}

/** Below today's exam, closed, and only when words differ. It asks nothing and holds nothing up. */
export function ExamDiffers({ enc, note, review }: { enc: Visit; note: Record<string, unknown>; review: Review }) {
  const last = enc.context?.last_exam, then = ofLastExam(last); if (!then || notCompared(enc, note)) return null;
  const b = compare(then, note, enc.findings, takenOver(review, last, note)), line = differLine(then, b, dateWords);
  return line && <details className="lastexam" data-testid="exam-differs"><summary>{line}</summary><Corrected then={then} /><Compared then={then} b={b} on={then.on} /></details>;
}
