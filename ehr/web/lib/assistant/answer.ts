// What the assistant answers, from the chart that is on this page already (GET /encounters/{id}, `context`): nothing is asked of a server, nothing is written.
// `say` = the sounds (clips.json), `lines` = the same on the screen. Whatever could mislead when only heard (a value corrected later, two dates, a word the
// voice does not have, anything a patient should not hear first from a machine) is not said: "Please look at the screen." Pure (e2e/assistant_unit.mjs).
import { byEye, daysBetween, isInjection, type Given } from "../encounter/treatments.ts";
import { under, type Past } from "../encounter/trend.ts";
import type { Ask, What } from "./ask.ts";

export type Clip = string;
export type Show = "visit" | "exam" | "medicines" | "treatments" | "oct" | "photo" | "field" | "report" | null;
export type Answer = { say: Clip[]; lines: string[]; show: Show; eye?: "OD" | "OS" | null };
const NAME = { OD: "Right eye", OS: "Left eye" } as const, SIDES = ["OD", "OS"] as const;
const SHOWS: Partial<Record<What, Show>> = { visit: "visit", exam: "exam", medicines: "medicines", treatments: "treatments", oct: "oct", photo: "photo", field: "field", report: "report" };
const LINES = [10, 12, 13, 15, 16, 20, 25, 30, 32, 40, 50, 60, 63, 70, 80, 100, 125, 150, 160, 200, 250, 300, 320, 400];
const DRUGS: [RegExp, Clip][] = [[/^aflibercept(?: 2 ?mg)?$/i, "drug_aflibercept"], [/^(?:aflibercept(?: 2 ?mg)? \(eylea\)|eylea(?: 2 ?mg)?)$/i, "drug_eylea"], [/^(?:aflibercept 8 ?mg(?: \(eylea hd\))?|eylea hd)$/i, "drug_eylea_hd"],
  [/^bevacizumab$/i, "drug_bevacizumab"], [/^(?:bevacizumab \(avastin\)|avastin)$/i, "drug_avastin"], [/^ranibizumab$/i, "drug_ranibizumab"], [/^(?:ranibizumab \(lucentis\)|lucentis)$/i, "drug_lucentis"],
  [/^faricimab(?:-svoa)?$/i, "drug_faricimab"], [/^(?:faricimab(?:-svoa)? \(vabysmo\)|vabysmo)$/i, "drug_vabysmo"]];      // the whole entry, or it is not said: a biosimilar or another strength is another drug
const blank = (v: unknown) => v == null || String(v).trim() === "";
const day = (d: string) => String(d).slice(0, 10);

/** A date as it is spoken: with the year when it is not the visit's. */
export function dateClips(d: string, visitDay: string): Clip[] {
  const [y, m, n] = day(d).split("-").map(Number);
  return [`m${m}`, `d${n}`, ...(y === Number(visitDay.slice(0, 4)) ? [] : [`n${Math.floor(y / 100)}`, `n${y % 100}`])];
}
export function agoClips(days: number): Clip[] {
  if (days < 14) return [`n${days}`, days === 1 ? "day_ago" : "days_ago"];
  const weeks = Math.floor(days / 7);
  return weeks <= 26 ? [`n${weeks}`, "weeks_ago"] : days <= 730 ? [`n${Math.floor(days / 30.44)}`, "months_ago"] : [];
}
/** "20/25 -2" as clips; null = not a value the voice may say (counting fingers and worse, or written another way). */
export function acuity(v: unknown): Clip[] | null {
  const m = /^20\/(\d{2,3})(?: ([+-])(\d))?$/.exec(String(v ?? "").trim());
  return m && LINES.includes(+m[1]) ? ["n20", `n${+m[1]}`, ...(m[2] ? [m[2] === "-" ? "minus" : "plus", `n${m[3]}`] : [])] : null;
}
const pressure = (v: unknown): Clip[] | null => (/^\d{1,2}$/.test(String(v ?? "").trim()) ? [`n${Number(v)}`] : null);

type Visit = any;       // GET /encounters/{id}
export type Said = { assessment: boolean; plan: boolean; back: boolean; noted?: Record<string, any> | null; allergy?: boolean };      // noted: the findings of today's note, once there is one; allergy: spoken of today
/** Records that may belong to somebody else, or a visit that is not the newest one: nothing is said from memory of them, the page has the warning. */
export const unsure = (enc: Visit): string | null => (enc.context?.mixed_up ? "This chart may hold entries of another person." : enc.context?.newer_visit ? "A newer visit was signed since this one." : null);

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
    // one doubtful value and the whole eye is left to the screen: half an answer would be taken for all of it
    say.push(eye, ...(!text.length ? ["none"] : look ? ["look"] : out)); lines.push(`${NAME[eye]}: ${text.join(", ") || "nothing on file"}`);
  }
  return { say, lines };
}

/** `heard`: what of the note was said so far, for "what is still missing". `dates`: how the page writes a day. */
export function answer(ask: Ask, enc: Visit, heard: Said, dates: (d: string) => string): Answer {
  const eyes = ask.eye === "OD" || ask.eye === "OS" ? [ask.eye] : SIDES, visit = day(enc.date_of_service), ctx = enc.context ?? {}, doubt = unsure(enc);
  const eye = ask.eye === "OU" ? null : ask.eye;
  if (ask.what === "missing") {
    const no = ([["assessment", "assessment"], ["plan", "plan"], ["back", "return visit"]] as const).filter(([k]) => !heard[k]);
    return { show: null, say: no.length ? ["not_heard", ...no.map(([k]) => (k === "back" ? "return" : k))] : ["all_heard"], lines: [no.length ? `Not heard yet: ${no.map(([, t]) => t).join(", ")}` : "Assessment, plan and return visit were heard."] };
  }
  const show = SHOWS[ask.what] ?? null;
  if (doubt) return { say: ["look"], lines: [`${doubt} Please read it on the page.`], show, eye };
  if (ask.what === "pressure") { const m = measured(enc, { iop: "" }, pressure, eyes, dates, heard.noted); return { ...m, say: ["pressure", ...m.say], show: null }; }
  if (ask.what === "vision") { const m = measured(enc, { va_cc: "cc", va_sc: "sc" }, acuity, eyes, dates, heard.noted); return { ...m, say: ["vision", ...m.say], show: null }; }
  if (ask.what === "target" || ask.what === "highest") {
    const say: Clip[] = [ask.what], lines: string[] = [], p = ctx.pressure;
    if (!p) return { say: ["none"], lines: ["Nothing on file. Target and highest pressure are kept for patients with glaucoma."], show: null };
    // newer signed words about a target may change it: they stand under the eye cards, and the number alone would hide them
    const words: any[] = p.words ?? [];
    for (const e of eyes) {
      const g = ask.what === "target" ? p[e]?.target : p[e]?.highest, now = Number(enc.findings?.[`iop_${e.toLowerCase()}`]) || 0, c = pressure(g?.mmhg);
      const look = !!g && (!c || !!g.amended || (ask.what === "target" && words.length > 0));
      const today = ask.what === "highest" && now > (g?.mmhg ?? 0) && now > 0 ? now : 0;
      say.push(e, ...(today ? [...(pressure(today) ?? ["look"]), "today"] : !g ? ["none"] : look ? ["look"] : [...c!, "on", ...dateClips(g.on, visit)]));
      lines.push(`${NAME[e]}: ${today ? `${today} today` : g ? `${g.mmhg}, ${ask.what === "target" ? "set" : "on"} ${dates(g.on)}${g.amended ? " (that note was corrected later)" : ""}` : "nothing on file"}`);
    }
    if (ask.what === "target") for (const w of words) lines.push(`Note of ${dates(w.on)}: “${w.said}”`);
    return { say, lines, show: null };
  }
  if (ask.what === "thickness") {
    const words = (ctx.pressure?.tests ?? []).filter((w: any) => /thick|pachy|\bcct\b|micron/i.test(w.said));      // the note's own words: which number is which eye's is for the doctor to read
    return words.length ? { say: ["look"], lines: words.map((w: any) => `Note of ${dates(w.on)}${w.amended ? " (corrected later)" : ""}: “${w.said}”`), show: null } : { say: ["none"], lines: ["No corneal thickness on file."], show: null };
  }
  if (ask.what === "injection") {
    const past = byEye(ctx.treatments as Given[], enc), of = (e: string) => (past.find((g) => g.eye === e)?.rows ?? []).filter(isInjection), nobody = of("NA").length > 0;
    const say: Clip[] = ["last_injection"], lines: string[] = [];
    for (const e of eyes) {
      const t = of(e)[0], same = t ? of(e).filter((x) => day(x.done_on) === day(t.done_on)) : [], drug = t && DRUGS.find(([re]) => re.test((t.drug ?? "").trim()))?.[1];
      if (t) { say.push(e, ...(drug && same.length === 1 && !nobody ? [drug, ...dateClips(t.done_on, visit), ...agoClips(daysBetween(day(t.done_on), visit))] : ["look"]));
        lines.push(...same.map((x) => `${NAME[e]}: ${x.drug ?? "drug not recorded"}, ${dates(x.done_on)}`)); }
      else { say.push(e, nobody ? "look" : "none"); lines.push(`${NAME[e]}: no injection on file`); }
    }
    for (const x of of("NA").slice(0, 1)) lines.push(`No eye recorded: ${x.drug ?? "drug not recorded"}, ${dates(x.done_on)}`);
    return { say, lines, show: null };
  }
  if (ask.what === "allergies") {
    const none = !ctx.allergies?.length && ctx.asked?.allergies?.known_none && !heard.allergy;
    return none ? { say: ["no_allergies"], lines: [`No known allergies, asked ${dates(ctx.asked.allergies.asked_on)}`], show: null }
      : ctx.allergies?.length ? { say: ["look"], lines: ctx.allergies.map((a: any) => `Allergy: ${a.substance}${a.reaction ? ` (${a.reaction})` : ""}`), show: null } : { say: ["look"], lines: ["No allergies recorded. That is not the same as no known allergies."], show: null };
  }
  if (ask.what === "visit" || ask.what === "exam") {
    const last = ask.what === "visit" ? ctx.previous?.[0]?.date_of_service : ctx.last_exam?.on;
    return last ? { say: ["last_visit", ...dateClips(last, visit), "on_screen"], lines: [`${ask.what === "visit" ? "Last visit" : "Last exam"}: ${dates(last)}`], show } : { say: ["none"], lines: ["No signed visit before this one."], show: null };
  }
  if (ask.what === "medicines") return { say: ["on_screen"], lines: ["Medication list"], show };
  if (ask.what === "treatments") return byEye(ctx.treatments, enc).length ? { say: ["on_screen"], lines: ["Treatments"], show } : { say: ["none"], lines: ["No treatment on file."], show: null };
  return { say: [], lines: [], show, eye };        // a scan: said once it is known whether there is one (useAssistant.ts)
}

/** What of a note has been said, for "what is still missing": headings, or the note's own boxes once it is made. */
export function heardSoFar(text: string, note?: { findings: Record<string, any>; follow_up?: string | null } | null): Said {
  const f = note?.findings ?? {}, plan = String(f.plan_text ?? "");
  return { assessment: !blank(f.assessment_text) || /\b(?:assessment|impression|diagnosis)\b/i.test(text), plan: !blank(plan) || /\bplan\b/i.test(text), back: !blank(note?.follow_up) || BACK.test(plan) || BACK.test(text), noted: note?.findings ?? null, allergy: /\ballerg/i.test(text) };
}
const BACK = /\b(?:return(?:s|ing)?|follow[- ]?up|come back|see (?:her|him|them|you) (?:back|again|in)|back in|recheck|next visit|as needed|prn)\b/i;
