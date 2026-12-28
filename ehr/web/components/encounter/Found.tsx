// The answer to a question in the doctor's own words: the entries of this record that hold those words, each with its day and its place (backend/app/look_up.py).
// It shows what is written and concludes nothing. A box of a note is shown whole, and a corrected note with its corrections.
import type { Entry, Kind, Look, May, Short, Since as Changed, Story as Told, StoryPart } from "@/lib/encounter/adapter";
import { EyeTag } from "@/components/Imaging";
import type { Then } from "@/lib/encounter/examBeside";
import type { ReactNode } from "react";
import { findNames } from "@/lib/speech/names";
import { dateWords } from "@/lib/time";

type Marked = { text: string; marks: [number, number][] };
function Marks({ e }: { e: Marked }) {
  const out: React.ReactNode[] = []; let at = 0;
  for (const [a, b] of e.marks) { out.push(e.text.slice(at, a), <mark key={a}>{e.text.slice(a, b)}</mark>); at = b; }
  return <>{out}{e.text.slice(at)}</>;
}
const Row = ({ e, day }: { e: Entry; day?: boolean }) => <li data-testid="found-row" className={e.other ? "other" : undefined}>{day && e.on && <span className="day">{dateWords(e.on)}</span>} <b>{e.title}</b>{e.other && <span className="muted"> (the other eye)</span>}<br /><Marks e={e} /></li>;
/** What the chart and the labels say about a drug, or about each kind of pressure drug. A silent check is said as what it is: compared with these entries, and not with those. */
const MayHave = ({ m, ask }: { m: May; ask: (q: string) => void }) => {
  const read = [m.compared.allergies.length && `allergies (${m.compared.allergies.join(", ")})`, m.compared.problems.length && `problems (${m.compared.problems.join(", ")})`].filter(Boolean), one = !m.kinds, saidAllergies = (m.said ?? []).filter((x) => x.startsWith("allergy to ")), only = m.rows.length > 0 && m.rows.every((r) => r.allergies_only) && saidAllergies.length < (m.said?.length ?? 0);
  return <section data-testid="may" className="worked may">
    {m.empty.map((t) => <p key={t} className="warn" data-testid="may-empty">{t}</p>)}
    {m.unread.allergies.length > 0 && <p className="warn" data-testid="may-unread">The check does not know what is meant by the allergy {list(m.unread.allergies)}. Please compare it yourself.</p>}
    {m.unread.medications.length > 0 && <p className={m.unread.medications.some((x) => x.includes("(taken off")) ? "warn" : "small"} data-testid="may-lines">On the medication list, now or before, and not known to the check: {m.unread.medications.join("; ")}.</p>}
    {!!m.said?.length && <p className="warn" data-testid="may-said">Said today, not on the list: {m.said.join("; ")}. {only ? (saidAllergies.length ? "Of this the check has compared the allergy only." : "It was not compared: diseases are not compared for this drug.") : "The check has compared it as well."}</p>}
    {(m.eye === "OD" || m.eye === "OS") && <p className="small">Asked for the {m.eye === "OD" ? "right" : "left"} eye. Earlier use is shown for both.</p>}
    <ul>{m.rows.map((r) => {
      const warned = r.warnings.filter((w) => !/checked for allergies only/.test(w.text)), quiet = warned.length ? ": no stop." : ": no warning.";
      return <li key={r.title} data-testid="may-row"><b>{r.title}</b>{r.members && <span className="muted"> ({r.members})</span>}
        {r.warnings.map((w) => <p key={w.text} className={w.level === "stop" ? "warn stop" : "small"} data-testid={`may-${w.level}`}>{w.level === "stop" && <b>Warning: </b>}{w.text}</p>)}
        {r.had.map((h) => <p key={h} data-testid="may-had">{h}</p>)}
        {one && !r.had.length && <p className="muted small" data-testid="may-none">No line of the medication list and no treatment on file holds it.</p>}
        {r.kin.length > 0 && <div data-testid="may-kin"><p className="small"><b>Related entries</b></p>{r.kin.map((h) => <p key={h}>{h}</p>)}</div>}
        {r.named ? <p data-testid="may-named">{r.had.length ? "Also named" : "Named"} in {r.named}. {m.rows.length > 1 && r.ask && <button type="button" className="mini" onClick={() => ask(r.ask!)}>Show these entries</button>}</p>
          : !one && !r.had.length && !r.kin.length && !r.warnings.length && <p className="muted small">No entry found.</p>}
        {one && !r.warnings.some((w) => w.level === "stop") && <p data-testid="may-silent">{r.allergies_only ? (m.compared.allergies.length + saidAllergies.length ? `Compared with the allergies only (${[...m.compared.allergies, ...saidAllergies.map((x) => `${x.slice(11)}, said today`)].join(", ")})${quiet} Diseases were not compared.` : "Nothing was compared: no allergy to compare with, and diseases are not compared for this drug.")
          : read.length ? `The label check compared ${read.join(" and ")}${quiet}` : m.said?.length ? `The label check compared what was said today${quiet}` : "The label check had no allergy and no disease to compare."}</p>}</li>; })}</ul>
    {m.unread.problems.length > 0 && <p className="small" data-testid="may-unused">Not used by the check: {m.unread.problems.join("; ")}.</p>}
    <p className="muted small" data-testid="may-limits">The same check as when you prescribe: the drug labels against this chart. Not checked: doses, kidney values, pregnancy and breast feeding, how soon after the last one, most effects of two drugs on each other, reasons why a drug was stopped, and what was said today in other words than these.{m.kinds && " The rows always stand in this order; it is no advice. No warning means only that the check found none."} On the list says nothing about use, and no entry says nothing about elsewhere.</p></section>;
};
const Lines = ({ title, of, id }: { title: string; of: string[]; id?: string }) => of.length > 0 && <div data-testid={id}><h3>{title}</h3><ul>{of.map((x, i) => <li key={i}>{x}</li>)}</ul></div>;
const Part = ({ p, eye }: { p: StoryPart; eye?: boolean }) => <>
  <Lines title="On the problem list" of={p.problems} />
  <Lines title={eye ? "On the medication list now" : "On the medication list now, not for one eye or no eye recorded"} of={p.medicines} />
  {p.events.length > 0 && <><h3>What happened, newest first</h3><ul data-testid="story-events">{p.events.map((e, i) => <li key={i}><span className="day">{e.until ? `${dateWords(e.on)} to ${dateWords(e.until)}` : dateWords(e.on)}</span> {e.text}</li>)}</ul></>}
  {p.quiet && <p className="small">Also came off the list, no reason written: {p.quiet}.</p>}</>;
/** Every row of one kind by its day. An empty list is said as what was counted. */
const Listed = ({ k, today }: { k: Kind; today: string | null }) => <section className="worked" data-testid="kind"><h3>{k.title}</h3>
  {today !== null && (k.key === "pupils" || k.key === "back") && <p data-testid="kind-today">Today, not signed yet: {today || (k.key === "pupils" ? "nothing is written for the pupils" : "nothing is written for the vitreous, macula, vessels or periphery")}.</p>}
  {k.none && <p data-testid="kind-none">{k.none}</p>}
  {k.rows.length > 0 && <ul data-testid="kind-rows">{k.rows.map((r, i) => <li key={i}>{r.on && <span className="day">{dateWords(r.on)}</span>} <b>{r.title}</b><br />{r.text}</li>)}</ul>}{k.more > 0 && <p className="warn">and {k.more} more, not shown</p>}
  {k.notes.map((x) => <p key={x} className="muted small">{x}</p>)}</section>;
/** Kinds whose rows are the whole answer: below the others stands what the notes say in the same words. */
const WHOLE = ["ahead", "calls", "orders", "dilated", "drops", "treated", "reasons", "refills", "billed", "letters", "planned", "lens", "disc", "back", "pupils", "keeping"];
/** The whole chart on one page, by eye and by day. Every line is an entry of the record or a count of entries; nothing is judged. */
const Story = ({ s, ask }: { s: Told; ask: (q: string) => void }) => {
  const open = <Lines title="Still open" of={s.open} id="story-open" />, r = s.rest;
  if (s.only_open) return <section className="worked" data-testid="story">{s.open.length ? open : <p data-testid="story-open">No open care item is on file here: no unsigned earlier visit, no unanswered call, no unread scan, no order, referral or other task about the care, no return visit due or booked.</p>}
    <p className="muted small">Only what stands open in this record. It does not say what the patient needs. Not looked at: billing, statements, and what a note only says in words.</p></section>;
  return <section className="worked" data-testid="story">
    <p data-testid="story-visits">{s.visits.join(" ")}</p><p data-testid="story-allergies"><b>Allergies:</b> {s.allergies.join(", ")}</p>
    {s.open.length ? open : <p data-testid="story-open">No open care item on file: no unread scan, order, referral, call or return visit. Billing is not looked at.</p>}
    {s.only && <p data-testid="story-only">The {s.only === "OD" ? "left" : "right"} eye is not shown. Open items and scans are of both eyes. <button type="button" className="mini" onClick={() => ask("catch me up")}>Show both eyes</button></p>}
    <div className="sides">{s.eyes.map((e) => <div key={e.eye} data-testid={`story-${e.eye}`}><p><EyeTag eye={e.eye} big /></p>
      {e.measured.length > 0 ? <ul>{[...e.measured, ...(e.target ? [e.target] : [])].map((x) => <li key={x}>{x}</li>)}</ul> : <p className="muted">No pressure and no vision in a signed visit.{e.target && ` ${e.target}`}</p>}
      <Part p={e} eye />{!e.problems.length && !e.medicines.length && !e.events.length && !e.quiet && <p className="muted">Nothing on the lists for this eye.</p>}</div>)}</div>
    {r && (r.problems.length > 0 || r.medicines.length > 0 || r.events.length > 0 || r.quiet) && <div data-testid="story-rest"><h3>The whole patient, or no eye named</h3><Part p={r} /></div>}
    <Lines title="Scans" of={s.scans} />
    <p className="muted small" data-testid="story-limits">Taken from the lists of this chart and the numbers of the signed visits. {s.star && "* the note of that day was corrected later. "}On the list says nothing about use. Not in it: what the notes say in words, today&rsquo;s numbers, answered calls, finished, cancelled and refused orders and referrals (only an answer that came back is shown), glasses prescriptions, letters and bills. Ask with a word to find those.</p></section>;
};
/** What has a day since then. Two groups when it is counted from one day: that day itself, and what came after it. */
const Since = ({ s, now }: { s: Changed; now: Now }) => <section className="worked" data-testid="since">
  <p data-testid="since-title"><b>{s.title}</b></p>{s.notes.map((x) => <p key={x} className="small">{x}</p>)}
  {s.eyes.length > 0 && <div className="sides">{s.eyes.map((e) => { const today = (["iop", "va"] as const).map((k) => now(e.eye, k)).filter(Boolean); return <div key={e.eye} data-testid={`since-${e.eye}`}><p><EyeTag eye={e.eye} big /></p>
    {e.lines.length ? <ul>{e.lines.map((x) => <li key={x}>{x}</li>)}</ul> : <p className="muted">No pressure and no vision in a signed visit.</p>}{today.length > 0 && <p data-testid="since-today">Today, not signed yet: {today.join(", ")}</p>}</div>; })}</div>}
  {s.groups.map((g) => <div key={g.title}><h3>{g.title}</h3><ul data-testid="since-rows">{g.rows.map((x, i) => <li key={i}><span className="day">{dateWords(x.on)}</span> {x.text}</li>)}</ul>{g.more > 0 && <p className="warn">and {g.more} more, not shown</p>}</div>)}
  {s.eyes.length > 0 && !s.groups.length && <p data-testid="since-none">No entry of these lists has a day in that time.</p>}
  {s.eyes.length > 0 && <p className="muted small" data-testid="since-limits">Entries of this record by their day: visits, medicines, problems, allergies, treatments, scans, calls, orders, referrals, missed and cancelled appointments, corrected notes, target pressures, prescriptions for glasses. {s.star && "* the note of that day was corrected later. "}Not in it: scans without any picture left, bookings ahead and return visits that are due (ask &ldquo;what is still open&rdquo;){s.last ? ", what the notes say in words" : ""}, and billing.</p>}</section>;
/** Boxes of the exam at this visit. The technician's words stand beside the note's when they differ: "PERRL" must not hide "trace APD". */
export const writtenToday = (boxes: string[], eye: "OD" | "OS", note?: Record<string, unknown> | null, tech?: Record<string, unknown> | null): string => {
  const of = (x: Record<string, unknown> | null | undefined, k: string) => String(x?.[`${k}_${eye.toLowerCase()}`] ?? "").trim();
  const said = boxes.map((k) => { const n = of(note, k), t = of(tech, k), both = n && t && n.toLowerCase() !== t.toLowerCase(); return (n || t) && `${boxes.length > 1 ? `${k} ` : ""}${n || t}${both ? ` (technician: ${t})` : ""}`; }).filter(Boolean);
  return said.length ? `${eye === "OD" ? "right" : "left"} eye ${said.join(", ")}` : "";
};
/** One box of the exam over the visits: day, eye, words. */
const Boxes = ({ o }: { o: NonNullable<Short["over"]> }) => <section className="worked" data-testid="over-boxes"><h3>{o.title} over the visits</h3><ul>{o.rows.map((r, i) => <li key={i}><span className="day">{r.on === o.rows[i - 1]?.on ? "" : dateWords(r.on)}</span> <EyeTag eye={r.eye} /> {r.text}{r.corrected && r.on !== o.rows[i + 1]?.on && <span className="warn"> Corrected {r.corrected}</span>}</li>)}</ul></section>;
type Now = (eye: "OD" | "OS", of: "iop" | "va" | "pupils" | "back") => string | null;
const list = (xs: string[]) => xs.map((x) => `“${x}”`).join(", ");

/** `now` = this visit's numbers of an eye: in no signed note yet, so they are named and not counted. `above` = the question stands right above already. `outside` = asked on the chart or beside a call: there is no visit whose boxes could be empty. */
export function Found({ asked, look: l, now, ask, chart, above, outside, beside }: { asked: string; beside?: (then: Then, more: boolean) => ReactNode; above?: boolean; outside?: boolean; look?: Look; chart: string[]; ask: (q: string) => void; now: Now }) {
  if (!l) return <p className="muted">Looking for: {asked}</p>;
  const short = l.short, nothing = !l.chart.length && !l.visits.length, s = l.searched, [from, to] = l.period ?? [null, null];
  const own = !!(l.beside || l.story || l.who || l.since || l.last || l.kind), meant = own ? [] : findNames(asked, chart).filter((p) => !/^(?:summary|carriers?|compliance|compliant)$/i.test(p.heard) && !l.read_as.some((r) => p.heard.includes(r.said)));      // a drug the engine misheard: its name is offered, and only a press asks with it
  /** The entries themselves: below the short answer they wait for a press. */
  const more = () => <>
      {l.story && <Story s={l.story} ask={ask} />}
      {l.since && <Since s={l.since} now={now} />}
      {l.kind && <Listed k={l.kind} today={outside ? null : l.kind.key === "pupils" || l.kind.key === "back" ? [now("OD", l.kind.key), now("OS", l.kind.key)].filter(Boolean).join("; ") : ""} />}
      {l.last && <p data-testid="last-visits">{!l.last.of ? "No signed visit here yet." : `The last ${l.visits.length === 1 ? "signed visit" : `${l.visits.length} signed visits`} of ${l.last.of}, newest first.${l.visits.length < l.last.asked ? (l.last.of > l.visits.length ? " More are not shown at once." : " There are no more.") : ""} Without the boxes of the exam.${s.unsigned.length ? ` Not signed, so not among them: ${s.unsigned.map(dateWords).join(", ")}.` : ""}`}</p>}
      {l.who && <section className="worked" data-testid="who"><ul>{l.who.rows.map((r, i) => <li key={r.key} data-testid={i ? "who-row" : "who-asked"}>{i ? <span className="muted">{r.title}: </span> : <b>{r.title}: </b>}{i ? r.text : <b>{r.text}</b>}</li>)}</ul>
        <p className="muted small">From the registration, the front desk&rsquo;s insurance check and the signed visits of this record. Visits elsewhere are not known here.</p></section>}
      {l.period && !own && <p className="small">Only {from && to ? `from ${dateWords(from)} to ${dateWords(to)}` : from ? `since ${dateWords(from)}` : `until ${dateWords(to!)}`}.</p>}
      {l.worked && <section data-testid="worked" className="worked"><div className="sides">{l.worked.eyes.map((e) => <div key={e.eye}><p><EyeTag eye={e.eye} big /></p>{e.blocks.map((b, i) => <div key={i}><h3>{b.title}</h3><ul>{b.lines.map((x, k) => <li key={k}>{x}</li>)}</ul></div>)}{l.worked!.of && now(e.eye, l.worked!.of) && <p className="small">Today, not counted: {now(e.eye, l.worked!.of)}</p>}</div>)}</div>
        <p className="muted small">Counted from the signed visits of this record. {l.worked.star && "* the note of that day was corrected later. "}On the list says nothing about use.</p></section>}
      {!l.worked && !l.may && !own && !l.looked_for.length && !l.period && <p data-testid="found-none">Please ask with a word to look for: a drug, a disease, a test, a year.</p>}
      {!l.kind && l.dropped.length > 0 && <p className="warn" data-testid="found-dropped">{list(l.dropped)} was not looked at: numbers are not compared. Shown is what holds the rest.</p>}
      {!l.kind && l.missing.length > 0 && <p className="warn" data-testid="found-missing">{!short?.open && `No entry${l.period ? " of that time" : ""} holds ${list(l.missing)}. `}{nothing ? "That says nothing about the patient, only about these words." : "Shown is what holds the rest."}</p>}
      {l.at_hand && <div data-testid="at-hand"><p>On the lists of this chart now:</p><ul><li><b>Problems: </b>{l.at_hand.problems.join("; ") || "none on the list"}</li><li><b>Medicines: </b>{l.at_hand.medicines.join("; ") || "none on the list"}</li><li><b>Allergies: </b>{l.at_hand.allergies.join(", ")}</li></ul></div>}
      {!l.worked && !own && l.looked_for.length === 0 && l.period && nothing && <p data-testid="found-none">No entry of that time.</p>}
      {l.apart && !nothing && <p className="warn">Not all of it stands in one entry or one visit: {list(l.looked_for)} one by one.</p>}
      {!l.kind && l.count && <p data-testid="found-count"><b>{l.count}</b></p>}
      {!l.since && !l.kind && l.chart.length > 0 && <><h3>On the chart</h3><ul>{l.chart.map((e, i) => <Row key={i} e={e} day />)}</ul>{l.more.chart > 0 && <p className="muted small">and {l.more.chart} more</p>}</>}
      {l.visits.length > 0 && !(l.kind && WHOLE.includes(l.kind.key)) && <>{l.since ? <h3>What the signed notes of that time say</h3> : !l.last && <h3>In the signed notes</h3>}{l.visits.map((v) => <section key={v.encounter_id} data-testid="found-visit"><h4>{dateWords(v.on)}</h4><ul>{v.lines.map((e, i) => <Row key={i} e={e} />)}</ul>
        {v.corrections.map((c, i) => <p key={i} className="warn"><b>Corrected {dateWords(c.on)}:</b> <Marks e={c} /></p>)}</section>)}{l.more.visits > 0 && <p className="muted small">and {l.more.visits} more visits</p>}</>}
      {!l.kind && !l.apart && !nothing && l.partly > 0 && <p className="muted small" data-testid="found-partly">{l.partly} other {l.partly === 1 ? "entry holds" : "entries hold"} only a part of these words. Ask for {list(l.looked_for)} one by one to see them.</p>}
      {(!own || l.kind) && <p className="muted small" data-testid="found-searched">Searched: the lists of this chart and {s.visits ? `${s.visits} signed visit${s.visits === 1 ? "" : "s"} since ${dateWords(s.since!)}` : "no signed visit, there is none"}. Not searched: pictures, the text of letters, bills, today's note{s.unsigned.length > 0 && `, the unsigned visit${s.unsigned.length === 1 ? "" : "s"} of ${s.unsigned.map(dateWords).join(", ")}`}.</p>}
  </>;
  return (
    <div className="found" data-testid="found" data-asked={asked}>
      {!above && <>{short?.lines.map((x, i) => <p key={i} className="ans">{x}</p>)}<p>You asked: “{asked}”</p></>}
      {meant.map((p) => <p key={p.start} className="warn" data-testid="meant">“{p.heard}” may be a misheard drug. Ask with {p.options.map((o) => <button key={o} type="button" className="mini" onClick={() => ask(asked.slice(0, p.start) + o + asked.slice(p.end))}>{o}</button>)}</p>)}
      {l.read_as.map((r) => <p key={r.said} className="warn" data-testid="read-as">Read “{r.said}” as “{r.as}”.</p>)}
      {l.may && <MayHave m={l.may} ask={ask} />}
      {l.beside && beside?.(l.beside, !!l.since)}
      {short?.over && <Boxes o={short.over} />}
      {short && !short.open && !outside && s.unsigned.length > 0 && <p className="small">Not counted: the unsigned visit{s.unsigned.length === 1 ? "" : "s"} of {s.unsigned.map(dateWords).join(", ")}.</p>}
      {short && !short.open ? <details key={asked} className="stands" data-testid="found-more"><summary>Show where this stands</summary>{more()}</details> : more()}
    </div>);
}
