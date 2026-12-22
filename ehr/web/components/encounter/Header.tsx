"use client";
// Persistent patient header: who, why, allergies, today's technician measurements and what changed since the last visit, in two
// compact lines. Everything shown is what the chart holds; a missing value stays visibly missing ("not recorded") and is never
// replaced by a normal one. OD is always shown before OS, in the same colours as the exam table and the imaging.
import { ageOn, changesSince, mmss } from "@/lib/encounter/model";
import { clock } from "@/lib/time";
import { day } from "@/components/Shell";
import { LanguageChip } from "@/components/Language";
import { saidNone } from "@/components/ChartLists";
const short = (s?: string | null) => (s ? new Date(String(s).slice(0, 10) + "T12:00:00").toLocaleDateString([], { day: "numeric", month: "short" }) : "");

export const EyeB = ({ eye }: { eye: string }) => <span className={"eyeb " + eye.toLowerCase()} aria-label={eye === "OD" ? "right eye" : eye === "OS" ? "left eye" : "both eyes"}>{eye}</span>;
const hhmm = (s?: string | null) => (s ? new Date(s).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : null);
const missing = (x: unknown) => x == null || x === "";
const hm = (s?: string | null) => clock(s);

export function Header({ enc, open, secs, provider }: { enc: any; open: boolean; secs: number; provider: boolean }) {
  const ctx = enc.context, f = enc.findings ?? {};
  const age = ageOn(enc.dob);
  const status = enc.status === "cancelled" ? "Cancelled" : !open ? (enc.status === "billed" ? "Signed · billed" : "Signed") : enc.intake_done_at ? "Intake complete" : "Intake not finished";
  const changes = changesSince(f, ctx.previous);
  // the four numbers a physician reads first, as tiles (2026-12-18 redesign); the rest stays on one small line below them
  const delta = (eye: string, k: string) => changes.find((c) => c.eye === eye && c.label === ({ iop: "IOP mmHg", va_sc: "VA (uncorrected)", va_cc: "VA (corrected)" } as any)[k]);
  const Tile = ({ eye, k }: { eye: string; k: "iop" | "va_sc" | "va_cc" }) => {
    const v = f[`${k}_${eye.toLowerCase()}`], iop = k === "iop", unit = iop ? "mmHg" : null, label = { iop: "pressure", va_sc: "vision sc", va_cc: "vision cc" }[k];
    const d = delta(eye, k), up = d?.delta?.startsWith("+");
    return <div className="tile2" role="group" aria-label={`${label} ${eye}`}><span className="tl"><EyeB eye={eye} /> {label}</span>
      {missing(v) ? <span className="missing">not recorded</span> : <b className="tv">{String(v)}{unit && <small> {unit}</small>}</b>}
      {d ? <span className={"td " + (iop ? (up ? "up" : d.delta === "no change" ? "" : "dn") : "")}>{iop ? `${d.delta} since ${short(d.since)}` : `was ${d.before}`}</span>
        : !iop && !missing(v) && (ctx.previous ?? []).some((p: any) => !missing(p[`${k}_${eye.toLowerCase()}`])) ? <span className="td">same</span> : null}</div>;
  };
  // measured only with glasses on: that number, under its own name, instead of "not recorded" (both kinds: "Vision cc" is in Facts)
  const va = (e: string) => (missing(f[`va_sc_${e}`]) && !missing(f[`va_cc_${e}`]) ? "va_cc" : "va_sc");
  const initials = `${enc.first_name?.[0] ?? ""}${enc.last_name?.[0] ?? ""}`;
  const prev = ctx.previous?.[0];
  const born = enc.dob ? new Date(enc.dob + "T12:00:00").toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" }) : null;
  const shortDx = (x: string) => x.split(",")[0];
  return (
    <header className="head" aria-label="Patient" data-testid="patient-header">
      <div className="who2">
        <span className="pav" aria-hidden="true">{initials}</span>
        <div><h1 data-testid="patient-name">{enc.first_name} {enc.last_name}</h1>
          <span className="meta">{age != null && <span>{age} y</span>}<span title={`DOB ${enc.dob}`}>born {born}</span>
            <span className="reason" title="Reason for visit"><span className="lbl-inline">Reason</span> {enc.chief_complaint ?? <i className="missing">no reason given</i>}</span>
            {prev && <span title={prev.assessment_text ?? ""}>last seen {short(prev.date_of_service)}{prev.assessment_text ? `: ${String(prev.assessment_text).slice(0, 48)}${String(prev.assessment_text).length > 48 ? "…" : ""}` : ""}</span>}</span></div>
        <span className="grow" />
        {open && provider && <span className="tmr" title="Your active time on this visit, counted only while this page is visible and in use">{mmss(secs)} active</span>}
      </div>
      <div className="id">
        <span className="chips">
          <LanguageChip p={enc} />
          {ctx.allergies.length ? ctx.allergies.map((a: any) => <span key={a.allergy_id} className="chip bad">Allergy · {a.substance}{a.reaction ? ` (${a.reaction})` : ""}</span>)
            : saidNone(ctx, "allergies") ? <span className="chip" title={`Asked by ${saidNone(ctx, "allergies").by}`}>No known allergies · asked {saidNone(ctx, "allergies").asked_on}</span>
            : <span className="chip warn" title="Nothing is recorded. That is not the same as 'no known allergies'.">Allergies: none recorded</span>}
          {(ctx.problems ?? []).length > 0 && <span className="clbl" aria-hidden="true">Problems</span>}
          {(ctx.problems ?? []).map((x: any) => <span key={x.problem_id} className="chip" title={x.description}>{shortDx(x.description)}{x.eye && x.eye !== "NA" ? ` ${x.eye}` : ""}{x.code ? ` · ${x.code}` : ""}</span>)}
          {(ctx.medications ?? []).length > 0 && <span className="clbl" aria-hidden="true">Medications</span>}
          {(ctx.medications ?? []).map((x: any) => <span key={x.med_id} className="chip">{x.name}{x.eye && x.eye !== "NA" ? ` ${x.eye}` : ""}{x.sig ? ` ${x.sig}` : ""}</span>)}
          {ctx.alerts.map((a: any) => <span key={a.id} className={"chip " + (a.severity === "info" ? "" : "warn")} title={a.source}>{a.message}</span>)}
          <span className={"pill " + (open ? (enc.intake_done_at ? "ok" : "warn") : "")} data-testid="status" title={enc.intake_done_at ? `Technician intake completed ${hhmm(enc.intake_done_at)}` : undefined}>{open && enc.intake_done_at ? `Intake done ${hm(enc.intake_done_at)}` : status}</span>
        </span>
      </div>
      <section className="strip" aria-label="Technician measurements" data-testid="strip">
        <div className="eyetiles">
          <Tile eye="OD" k="iop" /><Tile eye="OS" k="iop" />
          <Tile eye="OD" k={va("od")} /><Tile eye="OS" k={va("os")} />
        </div>
      </section>
    </header>
  );
}

// The rest of the technician's numbers, what changed since the last visit, insurance and what happened today: a quiet key/value
// list beside the note (in the margin on wide screens, under the review on narrow ones).
export function Facts({ enc, draft }: { enc: any; draft?: { version: number; words: number; from?: string } | null }) {
  const ctx = enc.context, f = enc.findings ?? {};
  const changes = changesSince(f, ctx.previous);
  const since = changes[0]?.since;
  const pupilsSame = !missing(f.pupils_od) && f.pupils_od === f.pupils_os;
  const nr = <span className="missing">not recorded</span>;
  const pair = (od: unknown, os: unknown) => missing(od) && missing(os) ? nr : <><EyeB eye="OD" /> {missing(od) ? nr : String(od)} <EyeB eye="OS" /> {missing(os) ? nr : String(os)}</>;
  const el = ctx.eligibility;
  return (
    <section className="facts" aria-label="Measurements and changes" data-testid="facts">
      <div className="kv"><span>Vision cc</span><span>{pair(f.va_cc_od, f.va_cc_os)}</span></div>
      <div className="kv"><span>Pupils</span><span>{pupilsSame ? String(f.pupils_od) : pair(f.pupils_od, f.pupils_os)}</span></div>
      <div className="kv"><span>Dilation</span><span>{f.dilation_time ? hhmm(f.dilation_time) : nr}</span></div>
      {!enc.intake_done_at && <div className="kv"><span>Intake</span><span className="missing" data-testid="intake-missing">Not finished by the technician</span></div>}
      {el && <div className="kv"><span>Insurance</span><span className={el.active ? "" : "bad"}>{el.active ? "Active" : "Not active"} · checked {short(el.checked_at)}</span></div>}
      <div className="kv chgs" aria-label="Changes since the last visit"><span>{since ? `Since ${short(since)}` : "Since last visit"}</span>
        <span>{changes.length ? changes.map((c, i) => <span key={i} className="chg"><EyeB eye={c.eye} /> {c.label.replace(" mmHg", "").replace(" (uncorrected)", " sc").replace(" (corrected)", " cc")}: {c.before} → <b>{c.now}</b>{c.delta ? ` (${c.delta})` : ""}{c.since !== since ? ` vs ${day(c.since)}` : ""}</span>)
          : <span className="muted">{ctx.previous.length ? "no comparable earlier value" : "no earlier visit on file"}</span>}</span></div>
      <div className="act">
        {enc.intake_done_at && <div>{hm(enc.intake_done_at)} Technician finished intake</div>}
        {draft && <div>Draft v{draft.version} made from {draft.from ?? "dictation"} ({draft.words} words)</div>}
      </div>
    </section>
  );
}
