"use client";
// The patient at the door: who and why, the allergies on a line of their own, what they have and take, and today's measurements per eye
// with the change since the last visit. Everything shown is what the chart holds; a missing value stays visibly missing ("not recorded")
// and is never replaced by a normal one. Right eye (OD) left, left eye (OS) right, as in the exam table. Each fact appears once.
import { ageOn, mmss } from "@/lib/encounter/model";
import { clock, dateWords } from "@/lib/time";
import { LanguageChip } from "@/components/Language";
import { saidNone } from "@/components/ChartLists";
import { byEye, what } from "@/lib/encounter/treatments";
import { otherKind, trends, under } from "@/lib/encounter/trend";
import { UrgentLine } from "@/components/UrgentLine";
import { Trend } from "./Trend";

export const EyeB = ({ eye }: { eye: string }) => <span className={"eyeb " + eye.toLowerCase()} aria-label={eye === "OD" ? "right eye" : eye === "OS" ? "left eye" : "both eyes"}>{eye}</span>;
const missing = (x: unknown) => x == null || x === "";
const many = (l?: any[]) => (l?.length ?? 0) > 5 ? "many" : undefined;   // a long list: one per line, so none is read past
const NR = <span className="missing">not recorded</span>;
const SAID: Record<string, RegExp> = { OD: /\bright\b|\bOD\b/i, OS: /\bleft\b|\bOS\b/i, OU: /\bboth\b|bilateral|\bOU\b/i };
// the eye after a name, unless the name says exactly that eye already ("Exudative AMD left eye"; "right greater than left" keeps its mark)
const eyeOf = (x: any, text: string) => x.eye && x.eye !== "NA" && Object.keys(SAID).filter((e) => SAID[e].test(text)).join() !== x.eye ? <> <EyeB eye={x.eye} /></> : null;

export function Header({ enc, open, secs, provider, refresh }: { enc: any; open: boolean; secs: number; provider: boolean; refresh: (background?: boolean) => unknown }) {
  const ctx = enc.context, age = ageOn(enc.dob), none = saidNone(ctx, "allergies"), noMeds = saidNone(ctx, "medications");
  const status = enc.status === "cancelled" ? "Cancelled" : !open ? (enc.status === "billed" ? "Signed · billed" : "Signed") : enc.intake_done_at ? null : "Intake not finished";
  const born = enc.dob ? new Date(enc.dob + "T12:00:00").toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" }) : null;
  // the visit's own day is said when it is not today: an unsigned visit from last week, or an old signed one opened from the chart
  const now = new Date(), today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`, day = String(enc.date_of_service).slice(0, 10);
  return (
    <header className="head" aria-label="Patient" data-testid="patient-header">
      <div className="who2">
        <span className="pav" aria-hidden="true">{enc.first_name?.[0]}{enc.last_name?.[0]}</span>
        <div className="whom"><div className="nmline"><h1 data-testid="patient-name">{enc.first_name} {enc.last_name}</h1>
          <span className="meta">{age != null && <>{age} y · </>}<span title={`DOB ${enc.dob}`}>born {born}</span></span></div>
          <p className="reason">{day !== today && <b className={open ? "warn" : ""} data-testid="visit-day">Visit of {dateWords(day)} · </b>}<span className="sr">Reason for visit: </span>{enc.chief_complaint ?? <i className="missing">no reason given</i>}</p></div>
        {status && <span className={"pill " + (open ? "warn" : "")} data-testid="status">{status}</span>}
        {open && provider && <span className="tmr" title="Your active time on this visit, counted only while this page is visible and in use">{mmss(secs)}</span>}
      </div>
      {open && <UrgentLine enc={enc} provider={provider} refresh={refresh} />}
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
const Value = ({ v, unit, urgent, over }: { v: string; unit: string; urgent?: boolean; over?: boolean }) => { const at = v.indexOf(" ");
  return <b className={urgent ? "urgv" : over ? "overv" : undefined}><span className="v">{at < 0 ? v : v.slice(0, at)}{at >= 0 && <i>{v.slice(at)}</i>}</span>{unit && <i> {unit}</i>}</b>; };
// Only for glaucoma (backend/app/pressure.py): the target the physician named last, in signed words, and the highest pressure measured here. The one judgement
// is "above target", and the target is the physician's own. `unsure`: newer words about a target that could not be read for sure; they are shown, and nothing is compared.
type Goal = { target: { mmhg: number; text: string; said: string; on: string } | null; unsure: { said: string; on: string } | null; highest: { mmhg: number; on: string; amended: boolean } | null };
const above = (g: Goal | undefined, v: unknown) => !missing(v) && !!g?.target && !g.unsure && Number(v) > g.target.mmhg;
function PressureGoal({ g, v, eye, before }: { g: Goal; v: unknown; eye: string; before: boolean }) {
  const { target: t, unsure: u, highest: h } = g, over = above(g, v), long = u && u.said.length > 90;
  return !t && !u && !h ? null : <p className="goal" data-testid={"goal-" + eye.toLowerCase()}>
    {before && <span>Before this visit:</span>}
    {t && <span className={over ? "over" : undefined} title={t.said}>{over ? "Pressure above target" : "Target pressure"} {t.text} · {dateWords(t.on)}</span>}
    {u && <span title={u.said}>{t && "Later: "}“{long ? u.said.slice(0, 87) + "…" : u.said}” · {dateWords(u.on)}</span>}
    {h && <span>Highest here {h.mmhg}{h.amended && " (note amended later)"} · {dateWords(h.on)}</span>}</p>;
}
const KINDS: [string, string][] = [["va_sc", "vision sc"], ["va_cc", "vision cc"], ["iop", "pressure"]];
// chart: on the full chart it shows the last signed visit that measured something, not today's (DoctorChart.tsx)
export function Measurements({ enc, chart }: { enc: any; chart?: boolean }) {
  const f = enc.findings ?? {}, trend: any[] = enc.context.trend ?? [], el = enc.context.eligibility, goals: Record<string, Goal> | null = enc.context.pressure ?? null;
  const has = (k: string) => !missing(f[k + "_od"]) || !missing(f[k + "_os"]);
  const usual = under(["va_cc_od", "va_cc_os", "va_sc_od", "va_sc_os"], trend)?.key.slice(0, 5) ?? "va_sc";
  const shown = KINDS.filter(([k]) => k === "iop" || has(k) || (k === usual && !has("va_sc") && !has("va_cc")));   // vision that nobody measured is asked for once, the way it was measured last
  // the earlier number under each one; an eye without vision today shows its last one, whichever kind that was
  const was = Object.fromEntries(shown.flatMap(([k]) => ["_od", "_os"].map((e) => { const o = otherKind(k); return [k + e, under(missing(f[k + e]) && o !== k && !shown.some(([s]) => s === o) ? [k + e, o + e] : [k + e], trend)]; })));
  // and when the last visit measured vision the other way, that number stands there too: "20/80" alone would hide the 20/20 of last week
  const also = Object.fromEntries(Object.entries(was).map(([key, w]) => { const o = otherKind(key), u = missing(f[key]) || o === key || o in was ? null : under([o], trend); return [key, u && (!w || trend.indexOf(u.row) < trend.indexOf(w.row)) ? u : null]; }));
  const printed = [...Object.values(was), ...Object.values(also)];
  const last = (key: string, from: string, p: any) => <small className="chg">last {from !== key && `${from.slice(3, 5)} `}{String(p[from])}{star(p)} · {dateWords(p.date_of_service)}</small>;
  const star = (p: any) => (p.amended ? "*" : "");
  // most numbers share one comparison date: it is said once below, and only a number compared with another visit carries its own
  const base = Object.keys(was).filter((k) => !missing(f[k])).map((k) => was[k]?.row.date_of_service).filter(Boolean).sort().pop();
  const change = (key: string, now: unknown) => {
    if (!was[key]) return null;
    const { row: p, key: from } = was[key], old = p[from];
    if (missing(now)) return last(key, from, p);
    const d = Number(now) - Number(old), same = key.startsWith("iop") ? d === 0 : String(now) === String(old);
    return <small className={same ? "" : "chg"}>{same ? "same" : key.startsWith("iop") && Number.isFinite(d) ? `${d > 0 ? "+" : ""}${d} from ${old}` : `was ${old}`}{star(p)}{p.date_of_service !== base && ` · ${dateWords(p.date_of_service)}`}</small>;
  };
  // the direction over the last visits, once there are three values (lib/encounter/trend.ts)
  const past = byEye(enc.context.treatments, chart ? { ...enc, encounter_id: "" } : enc), given = (key: string) => past.find((g) => g.eye === key.slice(-2).toUpperCase())?.rows ?? [];
  const lines = trends([...new Set(Object.keys(was).concat(Object.values(was).flatMap((w) => (w ? [w.key, otherKind(w.key)] : []))))].filter((k) => k in was || missing(f[k]) && missing(f[otherKind(k)])), trend, { ...f, encounter_id: enc.encounter_id, date_of_service: enc.date_of_service, amended: (enc.notes ?? []).some((n: any) => n.kind === "amendment") }, given, (key) => printed.find((w) => w?.key === key)?.row), drawn = Object.entries(lines?.lines ?? {});
  const open = drawn.some(([, l]) => l.runs.flat().some((p) => p.amended)), stars = drawn.some(([, l]) => l.first.amended || l.far.some((p) => p.amended)) || printed.some((w) => w?.row.amended);
  const pupils = missing(f.pupils_od) && missing(f.pupils_os) ? NR : f.pupils_od === f.pupils_os ? String(f.pupils_od)
    : <><EyeB eye="OD" /> {missing(f.pupils_od) ? NR : f.pupils_od} <EyeB eye="OS" /> {missing(f.pupils_os) ? NR : f.pupils_os}</>;
  return <>
    <section className="eyes" aria-label="Technician measurements" data-testid="strip">
      {["OD", "OS"].map((eye) => <div key={eye} className="eyecard" role="group" aria-label={eye === "OD" ? "Right eye" : "Left eye"}>
        <h2><EyeB eye={eye} /> {eye === "OD" ? "Right eye" : "Left eye"}</h2>
        <div className="vals" style={{ "--n": shown.length } as React.CSSProperties}>{shown.map(([k, label]) => { const key = `${k}_${eye.toLowerCase()}`, v = f[key];
          return <div key={k}><span className="k">{label}</span>{missing(v) ? NR : <Value v={String(v)} unit={k === "iop" ? "mmHg" : ""} urgent={(enc.urgent?.reasons ?? []).some((r: any) => r.field === key)} over={k === "iop" && above(goals?.[eye], v)} />}{change(key, v)}{also[key] && last(key, also[key].key, also[key].row)}</div>; })}
          {KINDS.map(([k, label]) => { const key = `${k}_${eye.toLowerCase()}`, line = lines?.lines[key];
            return line && <Trend key={key} now={chart ? dateWords(enc.date_of_service) : undefined} line={line} eye={eye.toLowerCase() as "od" | "os"} label={label} kind={k !== "iop" && (shown.length > 2 || !(key in was)) ? label.slice(-2) : undefined}
              treatments={given(key).filter((t) => t.done_on >= line.first.date).reverse().map((t) => `${what(t)} (${dateWords(t.done_on)})`)} />; })}</div>
        {goals && <PressureGoal g={goals[eye]} v={f["iop_" + eye.toLowerCase()]} eye={eye} before={!chart && ["signed", "billed"].includes(enc.status)} />}</div>)}
    </section>
    <p className="facts" data-testid="facts">
      {chart && <b data-testid="as-of">Measured {dateWords(enc.date_of_service)}{enc.notes.length > 0 && ", note amended later"}</b>}
      {base && <span>Compared with {dateWords(base)}</span>}
      {(lines || stars) && <span data-testid="trend-key">{lines && `Lines since ${dateWords(lines.since)}`}{drawn.some(([, l]) => l.marks.length) && <> · <i className="given" aria-hidden="true" /> treatment</>}{drawn.some(([k]) => k.startsWith("va")) && " · vision: up is better"}{drawn.some(([, l]) => l.runs.length > 1 || l.last) && " · gap: not measured"}{(open || stars) && `${lines ? " · " : ""}${[open && "hollow dot", stars && "*"].filter(Boolean).join(", ")}: note amended later`}</span>}
      {!chart && <><span>Pupils: {pupils}</span><span>Dilated: {f.dilation_time ? clock(f.dilation_time) : NR}</span></>}
      {!chart && !enc.intake_done_at && <span className="missing" data-testid="intake-missing">Not finished by the technician: blank means not measured, never normal.</span>}
      {el && !el.active && <span className="bad">Insurance not active, checked {dateWords(el.checked_at)}</span>}
    </p></>;
}
