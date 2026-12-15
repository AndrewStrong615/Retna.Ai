"use client";
// Persistent patient header, technician measurement strip and "changes since last visit". Everything shown is what the
// chart holds; a missing value stays visibly missing and is never replaced by a normal one.
import { ageOn, changesSince, mmss } from "@/lib/encounter/model";
import { day } from "@/components/Shell";

export const EyeB = ({ eye }: { eye: string }) => <span className={"eyeb " + eye.toLowerCase()} aria-label={eye === "OD" ? "right eye" : eye === "OS" ? "left eye" : "both eyes"}>{eye}</span>;
const hhmm = (s?: string | null) => (s ? new Date(s).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : null);

function Pair({ label, od, os, unit }: { label: string; od: unknown; os: unknown; unit?: string }) {
  const v = (x: unknown) => (x == null || x === "" ? <b className="missing">not recorded</b> : <b>{String(x)}{unit}</b>);
  return <div className="m" role="group" aria-label={label}><span>{label}</span>
    <div><EyeB eye="OD" /> {v(od)}</div><div><EyeB eye="OS" /> {v(os)}</div></div>;
}

export function Header({ enc, open, secs, provider }: { enc: any; open: boolean; secs: number; provider: boolean }) {
  const ctx = enc.context, f = enc.findings ?? {};
  const age = ageOn(enc.dob);
  const status = !open ? enc.status : enc.intake_done_at ? "Intake complete" : "Intake not finished";
  const changes = changesSince(f, ctx.previous);
  return (
    <>
      <header className="card head" aria-label="Patient">
        <div className="row between" style={{ flexWrap: "nowrap" }}>
          <div style={{ minWidth: 0 }}>
            <h1 data-testid="patient-name">{enc.last_name}, {enc.first_name}</h1>
            <div className="meta">
              <span>{age != null ? `${age} y · ` : ""}DOB {enc.dob}</span>
              <span title="No medical record number is stored yet; this is the start of the system patient id">ID {String(enc.patient_id).slice(0, 8)} (no MRN on file)</span>
              <span>Visit {enc.date_of_service}</span><span>Reason: {enc.chief_complaint ?? "not given"}</span>
              <span className={"pill " + (open ? (enc.intake_done_at ? "ok" : "warn") : "")} data-testid="status">{status}</span>
            </div>
          </div>
          {open && provider && <div className="tmr" title="Your active time on this visit, only while this page is visible">{mmss(secs)} active</div>}
        </div>
        <div className="row" style={{ marginTop: 6, gap: 6 }}>
          {ctx.allergies.length ? ctx.allergies.map((a: any) => <span key={a.allergy_id} className="chip bad">Allergy: {a.substance}{a.reaction ? ` (${a.reaction})` : ""}</span>)
            : <span className="chip warn" title="Nothing is recorded. That is not the same as 'no known allergies'.">Allergies: none recorded</span>}
          {ctx.alerts.map((a: any) => <span key={a.id} className={"chip " + (a.severity === "info" ? "" : "warn")} title={a.source}>{a.message}</span>)}
        </div>
      </header>
      <section className="card strip" aria-label="Technician measurements" data-testid="strip">
        <Pair label="VA uncorrected" od={f.va_sc_od} os={f.va_sc_os} />
        <Pair label="VA corrected" od={f.va_cc_od} os={f.va_cc_os} />
        <Pair label="IOP" od={f.iop_od} os={f.iop_os} unit=" mmHg" />
        <Pair label="Pupils" od={f.pupils_od} os={f.pupils_os} />
        <div className="m"><span>Dilation</span>{f.dilation_time ? <b>{hhmm(f.dilation_time)}</b> : <b className="missing">not recorded</b>}</div>
        <div className="m"><span>Intake</span>{enc.intake_done_at ? <><b>Complete</b><small>Technician · {hhmm(enc.intake_done_at)}</small></> : <b className="missing" data-testid="intake-missing">Not finished by the technician</b>}</div>
        <div className="changes" aria-label="Changes since the last visit">
          <h3>Since last visit</h3>
          {changes.length ? <ul>{changes.map((c, i) => <li key={i}><EyeB eye={c.eye} /> {c.label}: {c.before} → <b>{c.now}</b>{c.delta ? ` (${c.delta})` : ""} <span className="src">vs {day(c.since)}</span></li>)}</ul>
            : <p className="muted" style={{ margin: 0 }}>{ctx.previous.length ? "No comparable earlier value for the eyes measured today." : "No earlier visit on file."}</p>}
        </div>
      </section>
    </>
  );
}
