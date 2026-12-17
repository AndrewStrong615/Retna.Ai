"use client";
// Persistent patient header: who, why, allergies, today's technician measurements and what changed since the last visit, in two
// compact lines. Everything shown is what the chart holds; a missing value stays visibly missing ("not recorded") and is never
// replaced by a normal one. OD is always shown before OS, in the same colours as the exam table and the imaging.
import { ageOn, changesSince, mmss } from "@/lib/encounter/model";
import { day } from "@/components/Shell";

export const EyeB = ({ eye }: { eye: string }) => <span className={"eyeb " + eye.toLowerCase()} aria-label={eye === "OD" ? "right eye" : eye === "OS" ? "left eye" : "both eyes"}>{eye}</span>;
const hhmm = (s?: string | null) => (s ? new Date(s).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : null);
const missing = (x: unknown) => x == null || x === "";

function Pair({ label, od, os, unit, testid }: { label: string; od: unknown; os: unknown; unit?: string; testid?: string }) {
  const v = (x: unknown) => (missing(x) ? <span className="missing">not recorded</span> : <b>{String(x)}{unit && <small>{unit}</small>}</b>);
  return <div className="m" role="group" aria-label={label} data-testid={testid}><span className="lbl">{label}</span>
    <span className="vals"><EyeB eye="OD" /> {v(od)} <EyeB eye="OS" /> {v(os)}</span></div>;
}

export function Header({ enc, open, secs, provider }: { enc: any; open: boolean; secs: number; provider: boolean }) {
  const ctx = enc.context, f = enc.findings ?? {};
  const age = ageOn(enc.dob);
  const status = !open ? (enc.status === "billed" ? "Signed · billed" : "Signed") : enc.intake_done_at ? "Intake complete" : "Intake not finished";
  const changes = changesSince(f, ctx.previous);
  const since = changes[0]?.since;
  const pupilsSame = !missing(f.pupils_od) && f.pupils_od === f.pupils_os;
  return (
    <header className="head" aria-label="Patient" data-testid="patient-header">
      <div className="id">
        <h1 data-testid="patient-name">{enc.last_name}, {enc.first_name}</h1>
        <span className="meta">{age != null && <span>{age} y</span>}<span>DOB {enc.dob}</span>
          <span className="reason" title="Reason for visit"><span className="lbl-inline">Reason</span> {enc.chief_complaint ?? <i className="missing">not given</i>}</span></span>
        <span className="chips">
          {ctx.allergies.length ? ctx.allergies.map((a: any) => <span key={a.allergy_id} className="chip bad">Allergy: {a.substance}{a.reaction ? ` (${a.reaction})` : ""}</span>)
            : <span className="chip warn" title="Nothing is recorded. That is not the same as 'no known allergies'.">Allergies: none recorded</span>}
          {ctx.alerts.map((a: any) => <span key={a.id} className={"chip " + (a.severity === "info" ? "" : "warn")} title={a.source}>{a.message}</span>)}
        </span>
        <span className="grow" />
        <span className={"pill " + (open ? (enc.intake_done_at ? "ok" : "warn") : "")} data-testid="status" title={enc.intake_done_at ? `Technician intake completed ${hhmm(enc.intake_done_at)}` : undefined}>{status}</span>
        {open && provider && <span className="tmr" title="Your active time on this visit, counted only while this page is visible and in use">{mmss(secs)} active</span>}
      </div>
      <section className="strip" aria-label="Technician measurements" data-testid="strip">
        <Pair label="VA sc" od={f.va_sc_od} os={f.va_sc_os} />
        <Pair label="VA cc" od={f.va_cc_od} os={f.va_cc_os} />
        <Pair label="IOP" od={f.iop_od} os={f.iop_os} unit=" mmHg" />
        {pupilsSame ? <div className="m" role="group" aria-label="Pupils"><span className="lbl">Pupils</span><span className="vals"><EyeB eye="OU" /> <b className="txt">{f.pupils_od}</b></span></div>
          : <Pair label="Pupils" od={f.pupils_od} os={f.pupils_os} />}
        <div className="m"><span className="lbl">Dilation</span><span className="vals">{f.dilation_time ? <b className="txt">{hhmm(f.dilation_time)}</b> : <span className="missing">not recorded</span>}</span></div>
        {!enc.intake_done_at && <div className="m"><span className="lbl">Intake</span><span className="vals"><span className="missing" data-testid="intake-missing">Not finished by the technician</span></span></div>}
        <div className="changes" aria-label="Changes since the last visit">
          {changes.length ? <><span className="lbl">Since {day(since)}</span> {changes.map((c, i) => <span key={i} className="chg"><EyeB eye={c.eye} /> {c.label.replace(" mmHg", "")}: {c.before} → <b>{c.now}</b>{c.delta ? ` (${c.delta})` : ""}{c.since !== since ? ` vs ${day(c.since)}` : ""}</span>)}</>
            : <span className="muted">{ctx.previous.length ? "No comparable earlier value for the eyes measured today." : "No earlier visit on file."}</span>}
        </div>
      </section>
    </header>
  );
}
