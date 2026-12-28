// What the assistant answers, from the chart that is on this page already (GET /encounters/{id}, `context`): nothing is asked of a server, nothing is written.
// `say` = the sounds (clips.json), `lines` = the same on the screen. Whatever could mislead when only heard (a value corrected later, two dates, a word the
// voice does not have, anything a patient should not hear first from a machine) is not said: "Please look at the screen." Pure (e2e/assistant_unit.mjs).
import { byEye, daysBetween, isInjection, span, type Given } from "../encounter/treatments.ts";
import { under, type Past } from "../encounter/trend.ts";
import { readAs } from "./facts.ts";
import { clock } from "../time.ts";
import type { SaidToday } from "../encounter/adapter.ts";
import type { Ask, What } from "./ask.ts";

const DEMO = process.env.NEXT_PUBLIC_DEMO === "1";      // the public demo has neither

export type Clip = string;
export type Show = "visit" | "exam" | "medicines" | "treatments" | "oct" | "photo" | "field" | "report" | "before" | "pressures" | "visions" | null;
export type Answer = { say: Clip[]; lines: string[]; show: Show; eye?: "OD" | "OS" | null };
const NAME = { OD: "Right eye", OS: "Left eye" } as const, SIDES = ["OD", "OS"] as const;
const SHOWS: Partial<Record<What, Show>> = { visit: "visit", exam: "exam", medicines: "medicines", treatments: "treatments", oct: "oct", photo: "photo", field: "field", report: "report", before: "before", pressures: "pressures", visions: "visions" };
const LINES = [10, 12, 13, 15, 16, 20, 25, 30, 32, 40, 50, 60, 63, 70, 80, 100, 125, 150, 160, 200, 250, 300, 320, 400];
const DRUGS: [RegExp, Clip][] = [[/^aflibercept(?: 2 ?mg)?$/i, "drug_aflibercept"], [/^(?:aflibercept(?: 2 ?mg)? \(eylea\)|eylea(?: 2 ?mg)?)$/i, "drug_eylea"], [/^(?:aflibercept 8 ?mg(?: \(eylea hd\))?|eylea hd)$/i, "drug_eylea_hd"],
  [/^bevacizumab$/i, "drug_bevacizumab"], [/^(?:bevacizumab \(avastin\)|avastin)$/i, "drug_avastin"], [/^ranibizumab$/i, "drug_ranibizumab"], [/^(?:ranibizumab \(lucentis\)|lucentis)$/i, "drug_lucentis"],
  [/^faricimab(?:-svoa)?$/i, "drug_faricimab"], [/^(?:faricimab(?:-svoa)? \(vabysmo\)|vabysmo)$/i, "drug_vabysmo"]];      // the whole entry, or it is not said: a biosimilar or another strength is another drug
const blank = (v: unknown) => v == null || String(v).trim() === "";
const day = (d: string) => String(d).slice(0, 10);

/** 2005 would be heard as "twenty five": older years are read on the screen. */
const sayable = (d: string) => Number(day(d).slice(0, 4)) >= 2010;
/** A date as it is spoken: with the year when it is not the visit's. */
export function dateClips(d: string, visitDay: string): Clip[] {
  const [y, m, n] = day(d).split("-").map(Number);
  return [`m${m}`, `d${n}`, ...(y === Number(visitDay.slice(0, 4)) ? [] : [`n${Math.floor(y / 100)}`, `n${y % 100}`])];
}
/** The clips of a short answer (backend/app/short_answer.py). null: a date the voice has no year for. */
export function shortClips(say: string[], visitDay: string): Clip[] | null {
  const days = say.filter((c) => c.startsWith("d:")).map((c) => c.slice(2));
  return days.every(sayable) ? say.flatMap((c) => (c.startsWith("d:") ? dateClips(c.slice(2), visitDay) : [c])) : null;
}
/** How long ago, only when it is exactly that: 27 days are not "three weeks" between two injections. The screen has it to the day. */
export const agoClips = (days: number): Clip[] => (days < 1 ? [] : days < 14 ? [`n${days}`, days === 1 ? "day_ago" : "days_ago"] : days % 7 === 0 && days <= 182 ? [`n${days / 7}`, "weeks_ago"] : []);
/** "20/25 -2" as clips; null = not a value the voice may say (counting fingers and worse, or written another way). */
export function acuity(v: unknown): Clip[] | null {
  const m = /^20\/(\d{2,3})(?: ([+-])(\d))?$/.exec(String(v ?? "").trim());
  return m && LINES.includes(+m[1]) ? ["n20", `n${+m[1]}`, ...(m[2] ? [m[2] === "-" ? "minus" : "plus", `n${m[3]}`] : [])] : null;
}
const pressure = (v: unknown): Clip[] | null => (/^\d{1,2}$/.test(String(v ?? "").trim()) ? [`n${Number(v)}`] : null);

type Visit = any;       // GET /encounters/{id}
export type Said = { assessment: boolean; plan: boolean; back: boolean; noted?: Record<string, any> | null; allergy?: boolean; today?: SaidToday | null; /** an allergy stands in the words in front of this very question */ more?: boolean };      // noted: the findings of today's note, once there is one; allergy: a reaction may have been spoken of today; today: what the server read in it (useListening.ts), when it knows these very words
/** Records that may belong to somebody else, or a visit that is not the newest one: nothing is said from memory of them, the page has the warning. */
export const unsure = (enc: Visit): string | null => (enc.context?.mixed_up ? "This chart may hold entries of another person." : enc.context?.other_charts?.length ? "This patient may have a second chart." : enc.context?.newer_visit ? "A newer visit was signed since this one." : null);
const MANY = 8;             // the page has the numbers of so many signed visits: "nothing" is certain only when there are fewer

function measured(enc: Visit, keys: Record<string, string>, clips: (v: unknown) => Clip[] | null, eyes: readonly ("OD" | "OS")[], dates: (d: string) => string, noted?: Record<string, any> | null): Pick<Answer, "say" | "lines"> {
  const say: Clip[] = [], lines: string[] = [], trend: Past[] = enc.context?.trend ?? [], visit = day(enc.date_of_service);
  for (const eye of eyes) {
    const side = eye.toLowerCase(), kinds = Object.keys(keys), out: Clip[] = [], text: string[] = []; let look = false;
    const now = kinds.filter((k) => !blank(enc.findings?.[`${k}_${side}`])), last = under(kinds.map((k) => `${k}_${side}`), trend);
    const add = (key: string, v: unknown, tail: Clip[], when: string, doubt: boolean) => {
      const c = clips(v), kind = keys[key.slice(0, -3)];
      if (!c || doubt) look = true; else out.push(...c, ...(kind ? [kind] : []), ...tail);
      text.push(`${v}${kind ? (kind === "cc" ? " with correction" : " without correction") : ""} ${when}${doubt ? " (that note was corrected later)" : ""}`);
    };
    for (const k of now) add(`${k}_${side}`, enc.findings[`${k}_${side}`], ["today"], "today", false);
    for (const k of kinds) { const key = `${k}_${side}`, mine = noted?.[key]; if (!blank(mine) && String(mine).trim() !== String(enc.findings?.[key] ?? "").trim()) { look = true; text.unshift(`${mine} in today's note`); } }
    if (last) add(last.key, last.row[last.key], ["on", ...dateClips(last.row.date_of_service, visit)], `on ${dates(last.row.date_of_service)}`, !!last.row.amended);
    if (last && !sayable(last.row.date_of_service)) look = true;
    if (!text.length && trend.length >= MANY) { look = true; text.push(`not measured at the last ${MANY} visits; look in older ones`); }
    // one doubtful value and the whole eye is left to the screen: half an answer would be taken for all of it
    say.push(eye, ...(!text.length ? ["none"] : look ? ["look"] : out)); lines.push(`${NAME[eye]}: ${text.join(", ") || "nothing on file"}`);
  }
  return { say, lines };
}

/** Never said aloud, "none" least of all: nobody can be sure that no reaction was mentioned a moment ago. */
function allergyLines(ctx: any, heard: Said, dates: (d: string) => string): string[] {
  const none = !ctx.allergies?.length && ctx.asked?.allergies?.known_none, t = heard.today, held = (x: string) => [readAs(x).is, readAs(x).was].some((n) => n && (ctx.allergies ?? []).some((a: any) => ` ${String(a.substance).toLowerCase()} `.includes(` ${n} `))), named = t && [...t.allergies.filter((x) => !held(x)), ...t.unread.map((x) => `${x} (the drug checks cannot read it)`)];
  const more = named?.length && !heard.more ? [`Said today, not on the list: ${named.join(", ")}. See your text.`] : heard.allergy ? [...(named?.length ? [`Said today, not on the list: ${named.join(", ")}.`] : []), "A reaction or an allergy was spoken of today: see your text."] : [];
  return [...(ctx.allergies?.length ? ctx.allergies.map((a: any) => `Allergy: ${a.substance}${a.reaction ? ` (${a.reaction})` : ""}`)
    : [none ? `No known allergies, asked ${dates(ctx.asked.allergies.asked_on)}` : "No allergies recorded. That is not the same as no known allergies."]), ...more];
}

/** Why the patient is here and all that the technician wrote down, as it was written. */
const WRITTEN: [string, string][] = [["va_sc", "Vision without correction"], ["va_cc", "Vision with correction"], ["iop", "Pressure"], ["refraction", "Glasses measurement"], ["pupils", "Pupils"], ["visual_fields", "Visual fields"]];
function today(enc: Visit): string[] {
  const f = enc.findings ?? {}, rows = WRITTEN.filter(([k]) => !blank(f[`${k}_od`]) || !blank(f[`${k}_os`])).map(([k, label]) => `${label}: right eye ${blank(f[`${k}_od`]) ? "not written" : f[`${k}_od`]}, left eye ${blank(f[`${k}_os`]) ? "not written" : f[`${k}_os`]}`);
  if (!blank(f.eom)) rows.push(`Eye movements: ${f.eom}`);
  return [`Reason for this visit: ${blank(enc.chief_complaint) ? "none written down" : enc.chief_complaint}`, ...(rows.length ? rows : ["No measurement is written down yet."]), f.dilation_time ? `Dilating drops: given at ${clock(f.dilation_time)}` : "Dilating drops: none written down"];
}

/** `heard`: what of the note was said so far, for "what is still missing". `dates`: how the page writes a day. */
export function answer(ask: Ask, enc: Visit, heard: Said, dates: (d: string) => string): Answer {
  const eyes = ask.eye === "OD" || ask.eye === "OS" ? [ask.eye] : SIDES, visit = day(enc.date_of_service), ctx = enc.context ?? {}, doubt = unsure(enc);
  const eye = ask.eye === "OU" ? null : ask.eye;
  if (ask.what === "missing") {
    const no = ([["assessment", "assessment"], ["plan", "plan"], ["back", "return visit"]] as const).filter(([k]) => !heard[k]);
    return { show: null, say: no.length ? ["not_heard", ...no.map(([k]) => (k === "back" ? "return" : k))] : ["look"], lines: [no.length ? `Not heard yet: ${no.map(([, t]) => t).join(", ")}` : "An assessment, a plan and a return visit seem to be there. Please check the text."] };
  }
  const show = SHOWS[ask.what] ?? null;
  if (ask.what === "before") {
    // the record beside the needle: aloud only the last injection, then always the screen. It never says that all is well. A chart in doubt hides nothing here: an allergy counts whoever wrote it
    const last = answer({ what: "injection", eye: ask.eye }, enc, heard, dates), now = eyes.map((e) => [e, enc.findings?.[`iop_${e.toLowerCase()}`]]).filter(([, v]) => !blank(v)).map(([e, v]) => `Pressure today, ${e === "OD" ? "right" : "left"} eye: ${v}`);
    const p = doubt ? now : answer({ what: "pressure", eye: ask.eye }, enc, heard, dates).lines.map((l) => `Pressure, ${l[0].toLowerCase()}${l.slice(1)}`);
    return { say: ask.quiet ? ["look"] : last.say.at(-1) === "look" ? last.say : [...last.say, "look"], lines: [...allergyLines(ctx, heard, dates), ...last.lines, ...p], show: "before", eye };
  }
  if (ask.what === "today") return { say: ["look"], lines: today(enc), show: null };      // of this visit alone: a doubt about older entries does not touch it
  if (doubt) return { say: ["look"], lines: [`${doubt} Please read it on the page.`], show, eye };
  if (ask.what === "pressure") { const m = measured(enc, { iop: "" }, pressure, eyes, dates, heard.noted); return { ...m, say: ["pressure", ...m.say], show: null }; }
  if (ask.what === "vision") { const m = measured(enc, { va_cc: "cc", va_sc: "sc" }, acuity, eyes, dates, heard.noted); return { ...m, say: ["vision", ...m.say], show: null }; }
  if (ask.what === "target" || ask.what === "highest") {
    const say: Clip[] = [ask.what], lines: string[] = [], p = ctx.pressure;
    if (!p && ask.what === "target") return { say: ["none"], lines: [DEMO ? "Target pressures are not in this demo." : "No target on file. Targets are kept for patients with glaucoma."], show: null };
    if (!p) {                          // the highest of all visits is worked out for glaucoma only; here it is that of the visits on this page
      for (const e of eyes) {
        const key = `iop_${e.toLowerCase()}`, all = [{ v: enc.findings?.[key], when: "today" }, { v: heard.noted?.[key], when: "in today's note" }, ...(ctx.trend ?? []).map((x: any) => ({ v: x[key], when: `on ${dates(x.date_of_service)}${x.amended ? " (that note was corrected later)" : ""}` }))].filter((x) => !blank(x.v) && Number.isFinite(Number(x.v)));
        const top = all.sort((a, b) => Number(b.v) - Number(a.v))[0]; lines.push(`${NAME[e]}: ${top ? `${top.v} ${top.when}` : "nothing on file"}`);
      }
      return { say: ["look"], lines: [...lines, `Of the last ${MANY} signed visits${enc.encounter_id === null ? "" : " and today"}.`], show: null };
    }
    // newer signed words about a target may change it: they stand under the eye cards, and the number alone would hide them
    const words: any[] = p.words ?? [];
    for (const e of eyes) {
      const g = ask.what === "target" ? p[e]?.target : p[e]?.highest, now = Number(enc.findings?.[`iop_${e.toLowerCase()}`]) || 0, c = pressure(g?.mmhg);
      const noted = ask.what === "highest" ? Number(heard.noted?.[`iop_${e.toLowerCase()}`]) || 0 : 0, over = noted && noted !== now && Math.max(noted, now) > (g?.mmhg ?? 0) ? noted : 0;      // the note says another number than the technician, and it matters
      const look = over > 0 || (!!g && (!c || !!g.amended || !sayable(g.on))) || (ask.what === "target" && words.length > 0);
      const today = ask.what === "highest" && now > (g?.mmhg ?? 0) && now > 0 ? now : 0;
      say.push(e, ...(look ? ["look"] : today ? [...(pressure(today) ?? ["look"]), "today"] : !g ? ["none"] : [...c!, "on", ...dateClips(g.on, visit)]));
      lines.push(`${NAME[e]}: ${over ? `${over} in today's note, ` : ""}${today ? `${today} today` : g ? `${g.mmhg}, ${ask.what === "target" ? "set" : "on"} ${dates(g.on)}${g.amended ? " (that note was corrected later)" : ""}` : "nothing on file"}`);
    }
    if (ask.what === "target") for (const w of words) lines.push(`Note of ${dates(w.on)}: “${w.said}”`);
    return { say, lines, show: null };
  }
  if (ask.what === "thickness") {
    if (!ctx.pressure) return { say: ["look"], lines: [DEMO ? "Corneal thickness is not in this demo." : "Corneal thickness is at hand here for patients with glaucoma only. Look in the earlier notes."], show: null };
    const words = (ctx.pressure?.tests ?? []).filter((w: any) => /thick|pachy|\bcct\b|micron/i.test(w.said));      // the note's own words: which number is which eye's is for the doctor to read
    return words.length ? { say: ["look"], lines: words.map((w: any) => `Note of ${dates(w.on)}${w.amended ? " (corrected later)" : ""}: “${w.said}”`), show: null } : { say: ["none"], lines: ["No corneal thickness in the signed notes."], show: null };
  }
  if (ask.what === "injection") {
    const past = byEye(ctx.treatments as Given[], enc), of = (e: string) => (past.find((g) => g.eye === e)?.rows ?? []).filter(isInjection), nobody = of("NA").length > 0;
    const odd = (past.flatMap((g) => g.rows)).filter((x) => !x.code && !isInjection(x));       // typed in by hand under a name of its own ("Avastin OS"): it may be the last injection
    const say: Clip[] = ["last_injection"], lines: string[] = [];
    for (const e of eyes) {
      const t = of(e)[0], same = t ? of(e).filter((x) => day(x.done_on) === day(t.done_on)) : [], drug = t && DRUGS.find(([re]) => re.test((t.drug ?? "").trim()))?.[1];
      const other = odd.filter((x) => (x.eye === e || x.eye === "NA") && (!t || day(x.done_on) >= day(t.done_on)));
      if (t) { say.push(e, ...(drug && same.length === 1 && !nobody && !other.length && sayable(t.done_on) ? [drug, ...dateClips(t.done_on, visit), ...agoClips(daysBetween(day(t.done_on), visit))] : ["look"]));
        lines.push(...same.map((x) => `${NAME[e]}: ${x.drug ?? "drug not recorded"}, ${dates(x.done_on)} (${span(daysBetween(day(x.done_on), visit))} ${enc.encounter_id === null ? "ago" : "before this visit"})`)); }
      else { say.push(e, nobody || other.length ? "look" : "none"); lines.push(`${NAME[e]}: no injection on file`); }
      for (const x of other.slice(0, 3)) lines.push(`Also on file: ${x.name}${x.drug ? ` (${x.drug})` : ""}, ${dates(x.done_on)}`);
    }
    for (const x of of("NA").slice(0, 1)) lines.push(`No eye recorded: ${x.drug ?? "drug not recorded"}, ${dates(x.done_on)}`);
    return { say, lines, show: null };
  }
  if (ask.what === "allergies") return { say: ["look"], lines: allergyLines(ctx, heard, dates), show: null };
  if (ask.what === "visit" || ask.what === "exam") {
    const last = ask.what === "visit" ? ctx.previous?.[0]?.date_of_service : ctx.last_exam?.on;
    return last ? { say: ["on_screen"], lines: [`${ask.what === "visit" ? "Last visit" : "Last exam"}: ${dates(last)}`], show } : { say: ["none"], lines: [ask.what === "exam" && ctx.previous?.length ? "No exam in the earlier visits here." : enc.encounter_id === null ? "No signed visit here yet." : "No signed visit before this one."], show: null };
  }
  if (ask.what === "medicines") return { say: ["on_screen"], lines: ["Medication list"], show };
  if (ask.what === "treatments") return byEye(ctx.treatments, enc).length ? { say: ["on_screen"], lines: ["Treatments"], show } : { say: ["none"], lines: ["No treatment on file."], show: null };
  return { say: [], lines: [], show, eye };        // a scan: said once it is known whether there is one (useAssistant.ts)
}

/** What of a note has been said, for "what is still missing": the note's own boxes once it is made, before that the headings ("Assessment.", "Plan:"), not every mention of the words. */
export function heardSoFar(text: string, note?: { findings: Record<string, any>; follow_up?: string | null } | null): Said {
  const f = note?.findings ?? {}, plan = String(f.plan_text ?? ""), rest = { noted: note?.findings ?? null, allergy: REACTION.test(text) };
  if (note) return { assessment: !blank(f.assessment_text), plan: !blank(plan), back: !blank(note.follow_up) || BACK.test(plan), ...rest };
  return { assessment: /(?:^|[.,;:!?\n]\s*)(?:assessment|impression(?! ton)|diagnos[ie]s(?! of))\b/i.test(text), plan: /(?:^|[.,;:!?\n]\s*)(?:the )?(?:assessment and )?plan\b/i.test(text), back: BACK.test(text), ...rest };
}
const REACTION = /\b(?:al+erg\w*|hives|anaphyl\w*|rash\w*|react(?:s|ed|ions?)?|swell\w*|swollen|itch\w*|intoleran\w*|sensitiv\w*|(?:can ?not|can['’]?t|could ?n['’]?t) (?:take|tolerate|have))\b/i;
const BACK = /\b(?:return(?:s|ing)?|rtc|follow[- ]?up (?:in|with|at|on)|come back|see (?:her |him |them |you |me )?(?:back|again|in)|back in|recheck|next visit|as needed|prn)\b/i;
