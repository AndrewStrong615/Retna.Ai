"use client";
// The patient at the door: who and why, the allergies on a line of their own, what they have and take, and today's measurements per eye
// with the change since the last visit. Everything shown is what the chart holds; a missing value stays visibly missing ("not recorded")
// and is never replaced by a normal one. Right eye (OD) left, left eye (OS) right, as in the exam table. Each fact appears once.
import { ageOn, mmss } from "@/lib/encounter/model";
import { clock, dateWords } from "@/lib/time";
import { LanguageChip } from "@/components/Language";
import { saidNone } from "@/components/ChartLists";

export const EyeB = ({ eye }: { eye: string }) => <span className={"eyeb " + eye.toLowerCase()} aria-label={eye === "OD" ? "right eye" : eye === "OS" ? "left eye" : "both eyes"}>{eye}</span>;
const missing = (x: unknown) => x == null || x === "";
const NR = <span className="missing">not recorded</span>;
const SAID: Record<string, RegExp> = { OD: /\bright\b|\bOD\b/i, OS: /\bleft\b|\bOS\b/i, OU: /\bboth\b|bilateral|\bOU\b/i };
// the eye after a name, unless the name says it already ("Exudative AMD left eye")
const eyeOf = (x: any, text: string) => x.eye && x.eye !== "NA" && !SAID[x.eye]?.test(text) ? <> <EyeB eye={x.eye} /></> : null;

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
          : none ? <span title={`Asked by ${none.by}`}>No known allergies · asked {none.asked_on}</span>
          : <span title="Nothing is recorded. That is not the same as 'no known allergies'.">Allergies: none recorded</span>}
      </div>
      <LanguageChip p={enc} />
      {(ctx.alerts ?? []).filter((a: any) => !a.id.startsWith("cds:recall:")).map((a: any) => <p key={a.id} className={"chartalert" + (a.severity === "info" ? "" : " warn")} title={a.source}>{a.message}</p>)}
      <dl className="known">
        <dt>Problems</dt><dd>{(ctx.problems ?? []).length ? ctx.problems.map((x: any) => <span key={x.problem_id} title={x.code ?? undefined}>{x.description}{eyeOf(x, x.description)}</span>) : <i>none recorded</i>}</dd>
        <dt>Medications</dt><dd>{(ctx.medications ?? []).length ? ctx.medications.map((x: any) => <span key={x.med_id} title={x.source}>{x.name}{eyeOf(x, x.name)}{x.sig ? ` ${x.sig}` : ""}</span>)
          : <i>{noMeds ? `none: patient asked ${noMeds.asked_on}` : "none recorded"}</i>}</dd>
      </dl>
      <Measurements enc={enc} />
    </header>
  );
}

// Per eye: the numbers a physician reads first, each with its change since the newest earlier visit that has the same measurement.
// Differences are plain numbers: nothing is coloured or called better or worse, that is the physician's to say.
const KINDS: [string, string][] = [["va_sc", "vision sc"], ["va_cc", "vision cc"], ["iop", "pressure"]];
function Measurements({ enc }: { enc: any }) {
  const f = enc.findings ?? {}, prev: any[] = enc.context.previous ?? [], el = enc.context.eligibility;
  const has = (k: string) => !missing(f[k + "_od"]) || !missing(f[k + "_os"]);
  const shown = KINDS.filter(([k]) => k === "iop" || has(k) || (k === "va_sc" && !has("va_cc")));   // vision that nobody measured is asked for once
  const base = prev[0]?.date_of_service;
  const change = (key: string, now: unknown) => {
    const p = missing(now) ? null : prev.find((x) => !missing(x[key])), was = p?.[key];
    if (!p) return null;
    const d = Number(now) - Number(was), same = key.startsWith("iop") ? d === 0 : String(now) === String(was);
    return <small className={same ? "" : "chg"}>{same ? "same" : key.startsWith("iop") && Number.isFinite(d) ? `${d > 0 ? "+" : ""}${d} from ${was}` : `was ${was}`}{p.date_of_service !== base && ` · ${dateWords(p.date_of_service)}`}</small>;
  };
  const pupils = missing(f.pupils_od) && missing(f.pupils_os) ? NR : f.pupils_od === f.pupils_os ? String(f.pupils_od)
    : <><EyeB eye="OD" /> {missing(f.pupils_od) ? NR : f.pupils_od} <EyeB eye="OS" /> {missing(f.pupils_os) ? NR : f.pupils_os}</>;
  return <>
    <section className="eyes" aria-label="Technician measurements" data-testid="strip">
      {["OD", "OS"].map((eye) => <div key={eye} className="eyecard" role="group" aria-label={eye === "OD" ? "Right eye" : "Left eye"}>
        <h2><EyeB eye={eye} /> {eye === "OD" ? "Right eye" : "Left eye"}</h2>
        <div className="vals" style={{ "--n": shown.length } as React.CSSProperties}>{shown.map(([k, label]) => { const key = `${k}_${eye.toLowerCase()}`, v = f[key];
          return <div key={k}><span className="k">{label}</span>{missing(v) ? NR : <b>{String(v)}{k === "iop" && <i> mmHg</i>}</b>}{change(key, v)}</div>; })}</div></div>)}
    </section>
    <p className="facts" data-testid="facts">
      {base && <span>Compared with {dateWords(base)}</span>}
      <span>Pupils: {pupils}</span><span>Dilated: {f.dilation_time ? clock(f.dilation_time) : NR}</span>
      {!enc.intake_done_at && <span className="missing" data-testid="intake-missing">Not finished by the technician: blank means not measured, never normal.</span>}
      {el && !el.active && <span className="bad">Insurance not active, checked {dateWords(el.checked_at)}</span>}
    </p></>;
}
