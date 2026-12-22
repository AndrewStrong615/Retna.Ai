"use client";
// The patient at the door: who and why, the allergies on a line of their own, what they have and take, and today's measurements per eye
// with the change since the last visit. Everything shown is what the chart holds; a missing value stays visibly missing ("not recorded")
// and is never replaced by a normal one. Right eye (OD) left, left eye (OS) right, as in the exam table. Each fact appears once.
import { ageOn, mmss } from "@/lib/encounter/model";
import { clock, dateWords } from "@/lib/time";
import { LanguageChip } from "@/components/Language";
import { saidNone } from "@/components/ChartLists";
import { byEye, what } from "@/lib/encounter/treatments";
import { trends } from "@/lib/encounter/trend";
import { Trend } from "./Trend";

export const EyeB = ({ eye }: { eye: string }) => <span className={"eyeb " + eye.toLowerCase()} aria-label={eye === "OD" ? "right eye" : eye === "OS" ? "left eye" : "both eyes"}>{eye}</span>;
const missing = (x: unknown) => x == null || x === "";
const many = (l?: any[]) => (l?.length ?? 0) > 5 ? "many" : undefined;   // a long list: one per line, so none is read past
const NR = <span className="missing">not recorded</span>;
const SAID: Record<string, RegExp> = { OD: /\bright\b|\bOD\b/i, OS: /\bleft\b|\bOS\b/i, OU: /\bboth\b|bilateral|\bOU\b/i };
// the eye after a name, unless the name says exactly that eye already ("Exudative AMD left eye"; "right greater than left" keeps its mark)
const eyeOf = (x: any, text: string) => x.eye && x.eye !== "NA" && Object.keys(SAID).filter((e) => SAID[e].test(text)).join() !== x.eye ? <> <EyeB eye={x.eye} /></> : null;

export function Header({ enc, open, secs, provider }: { enc: any; open: boolean; secs: number; provider: boolean }) {
  const ctx = enc.context, age = ageOn(enc.dob), none = saidNone(ctx, "allergies"), noMeds = saidNone(ctx, "medications");
  const status = enc.status === "cancelled" ? "Cancelled" : !open ? (enc.status === "billed" ? "Signed · billed" : "Signed") : enc.intake_done_at ? null : "Intake not finished";
  const born = enc.dob ? new Date(enc.dob + "T12:00:00").toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" }) : null;
  return (
    <header className="head" aria-label="Patient" data-testid="patient-header">
      <div className="who2">
        <span className="pav" aria-hidden="true">{enc.first_name?.[0]}{enc.last_name?.[0]}</span>
        <div className="whom"><div className="nmline"><h1 data-testid="patient-name">{enc.first_name} {enc.last_name}</h1>
          <span className="meta">{age != null && <>{age} y · </>}<span title={`DOB ${enc.dob}`}>born {born}</span></span></div>
          <p className="reason"><span className="sr">Reason for visit: </span>{enc.chief_complaint ?? <i className="missing">no reason given</i>}</p></div>
        {status && <span className={"pill " + (open ? "warn" : "")} data-testid="status">{status}</span>}
        {open && provider && <span className="tmr" title="Your active time on this visit, counted only while this page is visible and in use">{mmss(secs)}</span>}
      </div>
      <div className={"allergy " + (ctx.allergies.length ? "bad" : none ? "calm" : "warn")} data-testid="allergies">
        {ctx.allergies.length ? ctx.allergies.map((a: any) => <b key={a.allergy_id}>Allergy · {a.substance}{a.reaction ? ` (${a.reaction})` : ""}</b>)
          : none ? <span title={`Asked by ${none.by}`}>No known allergies · asked {dateWords(none.asked_on)}</span>
          : <span title="Nothing is recorded. That is not the same as 'no known allergies'.">Allergies: none recorded</span>}
      </div>
      <LanguageChip p={enc} />
      {open && ctx.newer_visit && <p className="chartalert warn" data-testid="newer-visit">A newer visit was signed on {dateWords(ctx.newer_visit)}. This one is compared only with the visits before it.</p>}
      {/* a missed follow-up is marked under "Follow-ups" (Context.tsx) or beside its tick box (Note.tsx), the insurance under the measurements: each once */}
      {(ctx.alerts ?? []).filter((a: any) => !a.id.startsWith("cds:recall:") && a.id !== "elig").map((a: any) => <p key={a.id} className={"chartalert" + (a.severity === "info" ? "" : " warn")} title={a.source}>{a.message}</p>)}
      <dl className="known">
        <dt>Problems</dt><dd className={many(ctx.problems)}>{(ctx.problems ?? []).length ? ctx.problems.map((x: any) => <span key={x.problem_id} title={x.code ?? undefined}>{x.description}{eyeOf(x, x.description)}</span>) : <i>none recorded</i>}</dd>
        <dt>Medications</dt><dd className={many(ctx.medications)}>{(ctx.medications ?? []).length ? ctx.medications.map((x: any) => <span key={x.med_id} title={x.source}>{x.name}{eyeOf(x, x.name)}{x.sig ? ` ${x.sig}` : ""}</span>)
          : <i>{noMeds ? `none: patient asked ${dateWords(noMeds.asked_on)}` : "none recorded"}</i>}</dd>
      </dl>
      <Measurements enc={enc} />
    </header>
  );
}

// Per eye: the numbers a physician reads first, each with its change since the newest earlier visit that has the same measurement.
// Differences are plain numbers: nothing is coloured or called better or worse, that is the physician's to say.
// "20/25 -2": the line large, the letters missed (or the distance of "CF 3 FT") small beside it, never apart from it
const Value = ({ v, unit }: { v: string; unit: string }) => { const at = v.indexOf(" ");
  return <b><span className="v">{at < 0 ? v : v.slice(0, at)}{at >= 0 && <i>{v.slice(at)}</i>}</span>{unit && <i> {unit}</i>}</b>; };
const KINDS: [string, string][] = [["va_sc", "vision sc"], ["va_cc", "vision cc"], ["iop", "pressure"]];
function Measurements({ enc }: { enc: any }) {
  const f = enc.findings ?? {}, prev: any[] = enc.context.previous ?? [], el = enc.context.eligibility;
  const has = (k: string) => !missing(f[k + "_od"]) || !missing(f[k + "_os"]);
  const shown = KINDS.filter(([k]) => k === "iop" || has(k) || (k === "va_sc" && !has("va_cc")));   // vision that nobody measured is asked for once
  const earlier = (key: string) => missing(f[key]) ? null : prev.find((x) => !missing(x[key]));   // the visit a number is compared with
  // most numbers share one comparison date: it is said once below, and only a number compared with another visit carries its own
  const base = shown.flatMap(([k]) => [k + "_od", k + "_os"]).map((k) => earlier(k)?.date_of_service).filter(Boolean).sort().pop();
  const change = (key: string, now: unknown) => {
    const p = earlier(key), was = p?.[key];
    if (!p) return null;
    const d = Number(now) - Number(was), same = key.startsWith("iop") ? d === 0 : String(now) === String(was);
    return <small className={same ? "" : "chg"}>{same ? "same" : key.startsWith("iop") && Number.isFinite(d) ? `${d > 0 ? "+" : ""}${d} from ${was}` : `was ${was}`}{p.date_of_service !== base && ` · ${dateWords(p.date_of_service)}`}</small>;
  };
  // the direction over the last visits, once there are three values (lib/encounter/trend.ts)
  const past = byEye(enc.context.treatments, enc), given = (key: string) => past.find((g) => g.eye === key.slice(-2).toUpperCase())?.rows ?? [];
  const lines = trends(shown.flatMap(([k]) => [k + "_od", k + "_os"]), enc.context.trend ?? [], { ...f, encounter_id: enc.encounter_id, date_of_service: enc.date_of_service, amended: (enc.notes ?? []).some((n: any) => n.kind === "amendment") }, given), drawn = Object.entries(lines?.lines ?? {});
  const pupils = missing(f.pupils_od) && missing(f.pupils_os) ? NR : f.pupils_od === f.pupils_os ? String(f.pupils_od)
    : <><EyeB eye="OD" /> {missing(f.pupils_od) ? NR : f.pupils_od} <EyeB eye="OS" /> {missing(f.pupils_os) ? NR : f.pupils_os}</>;
  return <>
    <section className="eyes" aria-label="Technician measurements" data-testid="strip">
      {["OD", "OS"].map((eye) => <div key={eye} className="eyecard" role="group" aria-label={eye === "OD" ? "Right eye" : "Left eye"}>
        <h2><EyeB eye={eye} /> {eye === "OD" ? "Right eye" : "Left eye"}</h2>
        <div className="vals" style={{ "--n": shown.length } as React.CSSProperties}>{shown.map(([k, label]) => { const key = `${k}_${eye.toLowerCase()}`, v = f[key];
          return <div key={k}><span className="k">{label}</span>{missing(v) ? NR : <Value v={String(v)} unit={k === "iop" ? "mmHg" : ""} />}{change(key, v)}{missing(v) && lines?.lines[key]?.last && <small className="chg">last {lines.lines[key].last.v} · {dateWords(lines.lines[key].last.date)}</small>}</div>; })}
          {shown.map(([k, label]) => { const key = `${k}_${eye.toLowerCase()}`, line = lines?.lines[key];
            return line && <Trend key={key} line={line} eye={eye.toLowerCase() as "od" | "os"} label={label} kind={shown.length > 2 && k !== "iop" ? label.slice(-2) : undefined}
              treatments={given(key).filter((t) => t.done_on >= line.first.date).reverse().map((t) => `${what(t)} (${dateWords(t.done_on)})`)} />; })}</div></div>)}
    </section>
    <p className="facts" data-testid="facts">
      {base && <span>Compared with {dateWords(base)}</span>}
      {lines && <span data-testid="trend-key">Lines since {dateWords(lines.since)}{drawn.some(([, l]) => l.marks.length) && <> · <i className="given" aria-hidden="true" /> treatment</>}{drawn.some(([k]) => k.startsWith("va")) && " · vision: up is better"}{drawn.some(([, l]) => l.runs.length > 1 || l.last) && " · gap: not measured"}{drawn.some(([, l]) => l.runs.flat().some((p) => p.amended)) && " · hollow dot, *: note amended later"}</span>}
      <span>Pupils: {pupils}</span><span>Dilated: {f.dilation_time ? clock(f.dilation_time) : NR}</span>
      {!enc.intake_done_at && <span className="missing" data-testid="intake-missing">Not finished by the technician: blank means not measured, never normal.</span>}
      {el && !el.active && <span className="bad">Insurance not active, checked {dateWords(el.checked_at)}</span>}
    </p></>;
}
