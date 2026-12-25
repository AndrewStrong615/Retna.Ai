// "Chart, show the pressure history": one eye over the years, with the drops, lasers and injections beside the numbers (lib/encounter/overTime.ts, backend/app/over_time.py).
// It shows what is on file and concludes nothing; the table below the drawing says all of it in words.
import type { Over } from "@/lib/encounter/overTime";
import { arrange, dropName, pressures, table, todays, type EyeData, type Measure, type Visit } from "@/lib/encounter/overTime";
import { dateWords } from "@/lib/time";
import { useState } from "react";

const SIDE = { OD: "Right eye", OS: "Left eye" } as const, P = (n: number) => `${n * 100}%`, SHOWN = 12;

function Eye({ data, eye, m, now, today, beside }: { data: EyeData; eye: "OD" | "OS"; m: Measure; now: Visit | null; today: string; beside: { data: EyeData; now: Visit | null } | null }) {
  const [all, setAll] = useState(false), a = arrange(data, m, now, today, beside), rows = table(data, now), corrected = rows.some((r) => r.corrected), when = (x: { on: string; now: boolean }) => (x.now ? (x.on === today ? "today" : `this visit, ${dateWords(x.on)}`) : dateWords(x.on)), what = m === "iop" ? "Pressure" : `Vision, ${a.kind === "va_cc" ? "with" : "without"} correction`;
  if (!rows.length) return <section className="over" data-testid={`over-${eye}`}><h3>{SIDE[eye]}</h3><p className="muted">Nothing measured at a signed visit, no drop against pressure and no treatment on file.</p></section>;
  return (
    <section className={`over e-${eye.toLowerCase()}`} data-testid={`over-${eye}`} aria-label={`${SIDE[eye]} over time`}>
      <h3>{SIDE[eye]} <span className="muted">{what}{a.top && ` · highest ${a.top.v} (${when(a.top)})`}{a.steps.length > 0 && <> · <i className="key" /> target {a.steps.map((t) => t.mmhg).join(", then ")}{a.gone && `, taken away ${dateWords(a.gone)}`}</>}</span></h3>
      {a.points.length > 1 ? <div className="plot" role="img" aria-label={`${what}, ${SIDE[eye].toLowerCase()}: ${a.points.map((p) => `${p.v} (${when(p)})`).join(", ")}.`}>
        {a.grid.map((g) => <span key={g.t} className="gl" style={{ top: P(g.y) }}><i>{g.t}</i></span>)}
        {a.years.map((y) => <span key={y.y} className="yr" style={{ left: P(y.x) }}><i>{y.y}</i></span>)}
        {a.given.flatMap((g) => g.at.map((t, i) => <span key={g.name + i} className="tk" style={{ left: P(t.x) }} title={`${g.name}, ${dateWords(t.on)}`} />))}
        {a.steps.map((t, i) => <span key={i} className="tg" style={{ left: P(t.x), width: P(t.to - t.x), top: P(t.y!) }} title={`Target ${t.mmhg}, set ${dateWords(t.on)}`} />)}
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><polyline points={a.points.map((p) => `${p.x * 100},${p.y * 100}`).join(" ")} /></svg>
        {a.points.map((p, i) => <span key={i} className={`pt${p.now ? " now" : ""}`} style={{ left: P(p.x), top: P(p.y) }} title={`${p.v}, ${when(p)}`}>{p.label && <b className={`${p.label === "below" ? "low" : ""}${p.x < 0.04 ? " first" : ""}`}>{p.v}</b>}</span>)}
      </div> : <p className="muted">{a.points.length ? `Measured once: ${a.points[0].v}, ${when(a.points[0])}.` : "Not measured at a signed visit."} A drawing needs two.</p>}
      {a.out.length > 0 && <p className="muted small" data-testid="over-out">Not in the drawing: {a.out.slice(-4).map((x) => `${x.v} (${when(x)})`).join(", ")}{a.out.length > 4 && `, and ${a.out.length - 4} earlier ones in the table`}.</p>}
      {a.lanes.length > 0 && <ul className="lanes" aria-label="Drops against pressure, and steroids">{a.lanes.map(({ d, x, to }, i) => <li key={i} data-testid="over-drop"><span className="what"><b>{dropName(d)}</b> {d.known ? dateWords(d.since) : `brought over ${dateWords(d.since)}`} to {d.until ? dateWords(d.until) : "now"}{d.why && ` (${d.why})`} · {pressures(d, dateWords)}</span>
        <span className="bar"><i className={`${d.kind}${d.known ? "" : " open"}`} style={{ left: `min(${P(x)}, calc(100% - 4px))`, width: `max(4px, ${P(to - x)})` }} /></span></li>)}</ul>}
      {a.given.length > 0 && <ul className="lanes" aria-label="Treatments">{a.given.map((g) => <li key={g.name} data-testid="over-given"><span className="what"><b>{g.name}</b> {g.kind && `${g.kind.toLowerCase()}, `}{g.at.length > 1 ? `${g.at.length} times, the last ${dateWords(g.at.at(-1)!.on)}` : dateWords(g.at[0].on)}</span><span className="bar">{g.at.map((t, i) => <i key={i} className="once" style={{ left: P(t.x) }} />)}</span></li>)}</ul>}
      <table><thead><tr><th>Day</th><th>Pressure</th><th>Vision</th><th>What was done</th></tr></thead><tbody>
        {(all ? rows : rows.slice(0, SHOWN)).map((r) => <tr key={r.on} data-testid="over-row"><td>{r.now ? (r.on === today ? "Today" : `${dateWords(r.on)}, this visit`) : dateWords(r.on)}</td>{(r.iop || r.va.length > 0) && <><td>{r.iop ?? "–"}</td><td>{r.va.length ? r.va.map((v) => <div key={v}>{v}</div>) : "–"}</td></>}<td className={r.iop || r.va.length ? "did" : "did only"} colSpan={r.iop || r.va.length ? 1 : 3}>{r.what.map((w, i) => <div key={i}>{w}</div>)}</td></tr>)}</tbody></table>
      {rows.length > SHOWN && !all && <button className="mini" onClick={() => setAll(true)} data-testid="over-all">Show all {rows.length} days</button>}
      {corrected && <p className="muted small">* That note was corrected later. The number is the one that was signed.</p>}
    </section>);
}

export function OverTime({ over, eye, first, enc, noted }: { over: Over; eye: "OD" | "OS" | null; first: Measure; enc: any; noted: Record<string, any> | null }) {
  const [m, setM] = useState(first), eyes = eye ? [eye] : (["OD", "OS"] as const);
  const now = (e: "OD" | "OS") => todays(enc.findings, noted, e, String(enc.date_of_service).slice(0, 10), enc.encounter_id), other = (e: "OD" | "OS") => (eye ? null : { data: over[e === "OD" ? "OS" : "OD"], now: now(e === "OD" ? "OS" : "OD") });
  return (
    <div data-testid="over-time">
      <div className="acts" role="group" aria-label="What is drawn"><button className="mini" aria-pressed={m === "iop"} onClick={() => setM("iop")}>Pressure</button> <button className="mini" aria-pressed={m === "va"} onClick={() => setM("va")} data-testid="over-vision">Vision</button></div>
      <div className="overs">{eyes.map((e) => <Eye key={e} data={over[e]} eye={e} m={m} now={now(e)} today={over.today} beside={other(e)} />)}</div>
      <p className="muted small">Signed visits and the lists of this chart; cc = with correction, sc = without. A drop stands from the day it was put on the medication list; whether it was used, the chart does not know. A name that is not known here as a drop against pressure or a steroid is not shown.</p>
    </div>);
}
