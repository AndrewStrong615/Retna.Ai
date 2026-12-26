// "Show the patient": the whole screen for the person in the chair, with their own numbers or pictures, large and in plain words (lib/encounter/forPatient.ts).
// It covers everything else of the page: the list of today's patients, the note, what the doctor asks meanwhile.
import { ImageTile, useLinks } from "@/components/Imaging";
import { forPatient } from "@/lib/encounter/forPatient";
import { todays, type EyeData, type Measure, type Visit } from "@/lib/encounter/overTime";
import type { Facing } from "@/lib/assistant/useAssistant";
import { takenOn } from "@/lib/assistant/useAssistant";
import { dateWords } from "@/lib/time";
import { useState } from "react";
import type { Helper } from "./Assistant";
import { Modal } from "./Modal";

const SIDE: Record<string, string> = { OD: "Right eye", OS: "Left eye", OU: "Both eyes", NA: "Your eye" }, KIND: Record<string, string> = { oct_macula: "Scan of the retina", oct_nerve: "Scan of the optic nerve", fundus_photo: "Photo of the back of the eye", visual_field: "Test of side vision" }, P = (n: number) => `${n * 100}%`;

function Eye({ data, eye, m, now, today, beside, sure }: { data: EyeData; eye: "OD" | "OS"; m: Measure; now: Visit | null; today: string; beside: { data: EyeData; now: Visit | null } | null; sure: boolean }) {
  const x = forPatient(data, m, now, today, dateWords, beside, sure), a = x.a;
  return (
    <section className={`over e-${eye.toLowerCase()}`} data-testid={`pt-${eye}`} aria-label={SIDE[eye]}>
      <h2>{SIDE[eye]}</h2>
      {x.newest ? <p className="num">{x.title}: <b>{x.newest.v}</b> {x.newest.when}</p> : <p className="num">{x.title}: not measured here yet</p>}
      {x.goal !== null && <p><i className="key" /> Goal: {x.goal}</p>}
      {a.points.length > 1 && <div className="plot" role="img" aria-label={`${SIDE[eye]}: ${a.points.map((p) => `${p.v}, ${p.now && p.on === today ? "today" : dateWords(p.on)}`).join("; ")}.`}>
        {a.grid.map((g) => <span key={g.t} className="gl" style={{ top: P(g.y) }}><i>{g.t}</i></span>)}
        {a.years.map((y) => <span key={y.y} className="yr" style={{ left: P(y.x) }}><i>{y.y}</i></span>)}
        {!a.years.length && <><span className="yr" style={{ left: 0 }}><i className="from">{dateWords(a.from)}</i></span><span className="yr" style={{ left: "100%" }}><i className="till">today</i></span></>}
        {a.given.flatMap((g) => g.at.map((t, i) => <span key={g.name + i} className="tk" style={{ left: P(t.x) }} />))}
        {x.line && <span className="tg" style={{ left: P(x.line.x), width: P(1 - x.line.x), top: P(x.line.y) }} />}
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><polyline points={a.points.map((p) => `${p.x * 100},${p.y * 100}`).join(" ")} /></svg>
        {a.points.map((p, i) => <span key={i} className={`pt${p.now ? " now" : ""}`} style={{ left: P(p.x), top: P(p.y) }}>{p.label && <b className={`${p.label === "below" ? "low" : ""}${p.x < 0.04 ? " first" : ""}`}>{p.v}</b>}</span>)}
      </div>}
      {x.given.length > 0 && <ul>{x.given.map((g) => <li key={g}>{a.points.length > 1 && <i className="tkey" aria-hidden="true" />}{g}</li>)}</ul>}
      {x.out.length > 0 && <p className="muted">Also measured: {x.out.join(", ")}</p>}
      {x.codes.length > 0 && <p className="muted">{x.codes.join(" · ")}</p>}
      {x.corrected && <p className="muted">* That visit&rsquo;s note was corrected later.</p>}
    </section>);
}

export function ForPatient({ a, enc, f }: { a: Helper; enc: any; f: NonNullable<Facing> }) {
  const sure = !enc.context?.pressure?.words?.length;      // newer signed words about a target may have changed it
  const [m, setM] = useState<Measure>(f.show === "visions" ? "va" : "iop"), { urls, get } = useLinks(), eyes = f.eye === "OD" || f.eye === "OS" ? [f.eye] : (["OD", "OS"] as const);
  const now = (e: "OD" | "OS") => todays(enc.findings, a.noted, e, String(enc.date_of_service).slice(0, 10), enc.encounter_id), other = (e: "OD" | "OS") => { const o = e === "OD" ? "OS" : "OD"; return eyes.length > 1 ? { data: f.over![o], now: now(o) } : null; };
  return (
    <Modal label="For the patient" onClose={a.unface} testId="for-patient" className="forpt">
      {/* what was open is not to be shown any more (visit signed elsewhere, a second chart turned up): empty, never the doctor's page in front of the patient */}
      {a.blank ? <p className="eyes" data-testid="pt-blank">Please give the screen back.</p> : f.over ? <div className="eyes">{eyes.map((e) => <Eye key={e} data={f.over![e]} eye={e} m={m} now={now(e)} today={f.over!.today} beside={other(e)} sure={sure} />)}</div>
        : <div className="shots">{f.scans!.map((x) => <section key={x.s.study_id + x.eye}><h2>{SIDE[x.eye] ?? SIDE.NA}</h2><p>{KIND[x.s.kind] ?? "Picture"}, {takenOn(x.s)}{x.newest ? "" : ", the time before"}</p>{x.imgs.map((i) => <ImageTile key={i.instance_id} i={i} urls={urls} get={get} big lean />)}</section>)}</div>}
      <div className="foot">{f.over && !a.blank && <><button aria-pressed={m === "iop"} onClick={() => setM("iop")}>Eye pressure</button><button aria-pressed={m === "va"} onClick={() => setM("va")} data-testid="pt-vision">Vision</button></>}
        {a.waiting && !a.blank && <span className="muted small" role="status" data-testid="pt-waiting">An answer is waiting behind this page.</span>}<button className="back" onClick={a.unface} data-testid="pt-back">Back to the chart</button></div>
    </Modal>);
}
