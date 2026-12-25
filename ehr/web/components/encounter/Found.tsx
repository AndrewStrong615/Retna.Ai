// The answer to a question in the doctor's own words: the entries of this record that hold those words, each with its day and its place (backend/app/look_up.py).
// It shows what is written and concludes nothing. A box of a note is shown whole, and a corrected note with its corrections.
import type { Entry, Look } from "@/lib/encounter/adapter";
import { EyeTag } from "@/components/Imaging";
import { dateWords } from "@/lib/time";

type Marked = { text: string; marks: [number, number][] };
function Marks({ e }: { e: Marked }) {
  const out: React.ReactNode[] = []; let at = 0;
  for (const [a, b] of e.marks) { out.push(e.text.slice(at, a), <mark key={a}>{e.text.slice(a, b)}</mark>); at = b; }
  return <>{out}{e.text.slice(at)}</>;
}
const Row = ({ e, day }: { e: Entry; day?: boolean }) => <li data-testid="found-row" className={e.other ? "other" : undefined}>{day && e.on && <span className="day">{dateWords(e.on)}</span>} <b>{e.title}</b>{e.other && <span className="muted"> (the other eye)</span>}<br /><Marks e={e} /></li>;
const list = (xs: string[]) => xs.map((x) => `“${x}”`).join(", ");

/** `now` = this visit's numbers of an eye: in no signed note yet, so they are named and not counted. */
export function Found({ asked, look: l, now }: { asked: string; look?: Look; now: (eye: "OD" | "OS", of: "iop" | "va") => string | null }) {
  if (!l) return <p className="muted">Looking for: {asked}</p>;
  const nothing = !l.chart.length && !l.visits.length, s = l.searched, [from, to] = l.period ?? [null, null];
  return (
    <div className="found" data-testid="found">
      <p>You asked: “{asked}”</p>
      {l.read_as.map((r) => <p key={r.said} className="warn" data-testid="read-as">Read “{r.said}” as “{r.as}”.</p>)}
      {l.period && <p className="small">Only {from && to ? `from ${dateWords(from)} to ${dateWords(to)}` : from ? `since ${dateWords(from)}` : `until ${dateWords(to!)}`}.</p>}
      {l.worked && <section data-testid="worked" className="worked"><div className="sides">{l.worked.eyes.map((e) => <div key={e.eye}><p><EyeTag eye={e.eye} big /></p>{e.blocks.map((b, i) => <div key={i}><h3>{b.title}</h3><ul>{b.lines.map((x, k) => <li key={k}>{x}</li>)}</ul></div>)}{l.worked!.of && now(e.eye, l.worked!.of) && <p className="small">Today, not counted: {now(e.eye, l.worked!.of)}</p>}</div>)}</div>
        <p className="muted small">Counted from the signed visits of this record. {l.worked.star && "* the note of that day was corrected later. "}On the list says nothing about use.</p></section>}
      {!l.worked && !l.looked_for.length && !l.period && <p data-testid="found-none">Please ask with a word to look for: a drug, a disease, a test, a year.</p>}
      {l.dropped.length > 0 && <p className="warn" data-testid="found-dropped">{list(l.dropped)} was not looked at: numbers are not compared. Shown is what holds the rest.</p>}
      {l.missing.length > 0 && <p className="warn" data-testid="found-missing">No entry{l.period ? " of that time" : ""} holds {list(l.missing)}{nothing ? ". That says nothing about the patient, only about these words." : ". Shown is what holds the rest."}</p>}
      {!l.worked && l.looked_for.length === 0 && l.period && nothing && <p data-testid="found-none">No entry of that time.</p>}
      {l.apart && !nothing && <p className="warn">Not all of it stands in one entry or one visit: {list(l.looked_for)} one by one.</p>}
      {l.count && <p data-testid="found-count"><b>{l.count}</b></p>}
      {l.chart.length > 0 && <><h3>On the chart</h3><ul>{l.chart.map((e, i) => <Row key={i} e={e} day />)}</ul>{l.more.chart > 0 && <p className="muted small">and {l.more.chart} more</p>}</>}
      {l.visits.length > 0 && <><h3>In the signed notes</h3>{l.visits.map((v) => <section key={v.encounter_id} data-testid="found-visit"><h4>{dateWords(v.on)}</h4><ul>{v.lines.map((e, i) => <Row key={i} e={e} />)}</ul>
        {v.corrections.map((c, i) => <p key={i} className="warn"><b>Corrected {dateWords(c.on)}:</b> <Marks e={c} /></p>)}</section>)}{l.more.visits > 0 && <p className="muted small">and {l.more.visits} more visits</p>}</>}
      {!l.apart && !nothing && l.partly > 0 && <p className="muted small" data-testid="found-partly">{l.partly} other {l.partly === 1 ? "entry holds" : "entries hold"} only a part of these words. Ask for {list(l.looked_for)} one by one to see them.</p>}
      <p className="muted small" data-testid="found-searched">Searched: the lists of this chart and {s.visits ? `${s.visits} signed visit${s.visits === 1 ? "" : "s"} since ${dateWords(s.since!)}` : "no signed visit, there is none"}. Not searched: pictures, letters, bills, today's note{s.unsigned.length > 0 && `, the unsigned visit${s.unsigned.length === 1 ? "" : "s"} of ${s.unsigned.map(dateWords).join(", ")}`}.</p>
    </div>);
}
