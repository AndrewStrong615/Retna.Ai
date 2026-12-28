// "Save this plan as my dry eye plan", "do my usual dry eye plan", "my plans": the doctor's own plans (backend/app/own_plans.py, components/encounter/MyPlans.tsx).
// Pure (e2e/assistant_unit.mjs). It only finds out WHICH card is meant; what is kept and what is filed stands on that card and waits for its press. While dictating only a whole
// known wording counts: everything else stays in the text, where nothing is lost.
import { bare, hangs, WAKE } from "./ask.ts";
import { LEAD, onlyEye, type Side } from "./doing.ts";
import { sentences } from "./press.ts";

export type Plan = { plan_id: string; name: string; eyed: boolean; rows: string[] };
/** plan null: said like an own plan, but none has this name. also: what was said behind the name in the same sentence. */
export type Own = { do: "list" } | { do: "save"; name: string; also: string } | { do: "use"; name: string; plan: Plan | null; eye: Side | null; also: string };

const TAIL = "(?:plans?|protocols?|templates?|sets?)", CARE = "(?:work-?ups?|work ups|regimens?|routines?|orders|drops|meds|testing|follow[ -]?up)", KIND = `(?:${TAIL}|${CARE})`;
/** One name however it is written: the same as key() in backend/app/own_plans.py. "Step 1.5" is not "step 15". */
export const flat = (s: string) => (s.toLowerCase().normalize("NFKD").replace(/\p{M}/gu, "").replace(/['\u2019]/g, "").match(/\d+(?:\.\d+)*|\p{L}+/gu) ?? []).map((w) => w.replace(/(?<=[a-z]{3})s$/, "")).join("");
const cut = (s: string, tail: string) => s.replace(new RegExp(`(?:(?:^|\\s+)${tail})+$`, "i"), "").trim(), ends = (s: string, tail: string) => new RegExp(`(?:^|\\s)${tail}$`, "i").test(s);
const what = (s: string) => flat(new RegExp(`(?:^|\\s)(${CARE})$`, "i").exec(cut(s, TAIL))?.[1] ?? "");
/** One plan of this name, or none. `loose`: also without "workup", "drops" and the like, when only one can be meant; "glaucoma drops" is never the "glaucoma workup". */
export function named(name: string, plans: Plan[], loose = false): Plan | null {
  const one = (all: Plan[], f: (s: string) => string) => { const k = flat(f(name)), hit = k ? all.filter((p) => flat(f(p.name)) === k) : []; return hit.length === 1 ? hit[0] : null; }, k = what(name);
  return one(plans, (s) => cut(s, TAIL)) ?? (loose ? one(plans.filter((p) => !k || !what(p.name) || what(p.name) === k), (s) => cut(s, KIND)) : null);
}

const SIDE = "(?:right eye|left eye|both eyes|right side|left side|bilateral(?:ly)?|O\\.?D\\.?|O\\.?S\\.?|O\\.?U\\.?)", EYE = new RegExp(`(?:,\\s*|\\s+)(?:only )?(?:(?:in|for|on|to) )?(?:the )?(${SIDE})(?:,? only)?$`, "i");
const sideOf = (s: string): Side => (/right|d/i.test(s.replace(/side/i, "")) ? "OD" : /left|s\.?$/i.test(s) && !/eyes/i.test(s) ? "OS" : "OU");
const LIST = /^(?:(?:show|open|list|see|edit|manage|give)(?: me)? |what are |which are )?(?:all )?(?:(?:of )?my (?:own |saved |usual )*(?:plans|protocols|templates)|(?:the )?(?:own|saved) plans)$|^(?:what|which) (?:plans|protocols|templates) (?:do i have|have i saved|did i save)(?: saved)?$/i;
const LOOK = /^(?:what(?:'|\u2019)?s|what is|what was) in my .{2,60} (?:plans?|protocols?|templates?)$|^(?:edit|change|delete|remove|rename) (?:one of )?my (?:(?!.*\b(?:in|from|of|about) )[^,;:]{2,60} )?(?:plans?|protocols?|templates?)$|^(?:list|show) (?:the )?plans$/i;
const THIS = "(?:this|it|that|these|the|today(?:'|\\u2019)?s)(?: (?:(?:whole |entire |current |treatment )?plan|note|one|orders|set|regimen))?", MINE = "(?:(my|our) |an? |the )?((?:usual |own |standard |new )*)";
const SAVE = new RegExp(`^(save|keep|store|remember|call|make) (?:${THIS} )?(?:(?:as|under|(?:under|with|by) the name(?: of)?|(?:plan )?called) |(?<=^(?:call|make) (?:this|it)(?: plan)? ))${MINE}(.+)$`, "i");
/** "Save this plan for dry eye", "save my dry eye plan", "update my dry eye plan": only typed or asked by a press. */
const SAVE_TOO = [new RegExp(`^(?:save|keep|store|remember) (?:this|the|today(?:'|\\u2019)?s) (?:plan|orders) (?:for|called|named) ${MINE}(.+)$`, "i"), new RegExp(`^(?:update|replace|overwrite|save (?:this|it) over) ${MINE}(.+? ${TAIL})(?: with (?:this|it)(?: (?:one|plan|note))?)?$`, "i"),
  new RegExp(`^(?:save|store) (?:plan as )?${MINE}(.+ ${TAIL})$`, "i"), new RegExp(`^(?:save|store|keep) (?:my |the )?plan as ${MINE}(.+)$`, "i"), new RegExp(`^(?:create|make|build) (?:a |my )?(?:new )?plan (?:called|named|for) ${MINE}(.+)$`, "i"), new RegExp(`^(?:create|build|(?:turn|make) this into) ${MINE}(.+ ${TAIL})$`, "i"),
  new RegExp(`^(?:save|store|name|call) (?:this|it)(?: plan)?(?:,? and)? call it ${MINE}(.+)$`, "i"), new RegExp(`^name this(?: plan)? ${MINE}(.+)$`, "i"), new RegExp(`^(?:make|save) ${MINE}(.+ ${TAIL}) (?:out of|from) (?:this|it)(?: (?:note|plan|visit))?$`, "i")];
const SAVE_ONLY = /^(?:save|store|keep) (?:this|the|today(?:'|\u2019)?s|my)(?: current| whole| entire| treatment)? plan(?: (?:for (?:later|next time|other patients|future patients|reuse)|to my plans))?$|^add (?:this|it) to my plans$|^(?:create|make) (?:a |an? new |an own )(?:plan|template)(?: (?:from|out of) (?:this|it)(?: note| plan)?)?$|^(?:save|keep|store) (?:this|it) (?:as a plan|(?:as one of|in|to|under|with) my plans)$/i;
const NO_NAME = /^(?:plan (?:to|for|text)|create|make|build|is|it is|are|was|draft|final|needed|before|above|below|pdf|long|soon|well|usual|baseline|her|his|their|(?:the )?last|previous|prior|old|current|now|(?:the )?next|later|tomorrow|today|her|him|them|(?:this|the) patient|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b/i;
const NEXT = /,\s*|;\s*|\s+(?=(?:and|then) (?:order|start|stop|sign|return|refer|prescribe|see|send|refill|repeat|tell|print|add|give|do|make|have|call|get|schedule|book|close|finish|put)\b)|\s+(?=(?:then|without|minus|except|but)\b)/i;
const USE = /^((?:load|pull up|bring up|get|fill in|i want|i(?:'|\u2019)?d like|give me|treat with|start (?:her|him|them|the patient) on|do|use|add|start|begin|apply|file|open|insert|enter|order|run|follow|go with|put in|show(?: me)?|give (?:her|him|them|the patient)|put (?:her|him|them|the patient) on) )?((?:my|our|the) )?((?:(?:usual|own|standard|regular|normal|typical|saved) )*)(.+?)((?:,? (?:as usual|as always|like always|again|please|today|now|here|for (?:her|him|them|this patient|the patient)))*)$/i;

/** "dry eye plan for both eyes, and order an OCT": the name, and what is none of it. No eye is kept with a plan, so one is not asked about either. */
function saved(x: string): { name: string; also: string } {
  // "dry eye, severe": how bad belongs to the name; "my plan for dry eye" is called dry eye
  const t = x.replace(/["\u201c\u201d]/g, "").replace(/,\s*(?=(?:mild|moderate|severe|bad|early|advanced|acute|chronic|recurrent)$)/i, " ").replace(/ again$/i, "").replace(new RegExp(`^${TAIL} for `, "i"), "").trim(), m = NEXT.exec(t), first = m ? t.slice(0, m.index) : t, e = EYE.exec(first);
  return { name: cut((e ? first.slice(0, e.index) : first).replace(/^(?:(?:my|our|usual|own|an?|the) )+/i, ""), TAIL), also: m ? t.slice(m.index).replace(/^[\s,;]+/, "") : "" };
}
/** One sentence, without "Chart". `strict` (said while dictating): only a whole wording with a name that is saved. */
export function ownPlan(sentence: string, plans: Plan[], strict = false): Own | null {
  const s = bare(sentence).replace(/[\s.!?]+$/, "").replace(/[\s,]+(?:please|thanks|thank you)$/i, "").replace(LEAD, "").replace(/\s+/g, " ").trim();
  if (!s || s.length > 200) return null;
  // while dictating only a plan that is saved: "delete my line about the pressure of 32 in the plan" is no plan's name
  const gone = /^(?:delete|remove|rename) my (.+)$/i.exec(s);
  if (LIST.test(s) || (strict ? gone && ends(gone[1], TAIL) && named(gone[1], plans) : LOOK.test(s))) return { do: "list" };
  const asks = /\?\s*$/.test(sentence) && !/^\W*(?:(?:can|could|would|will) you|(?:can|could) we)\b/i.test(bare(sentence));      // "Did my dry eye plan help?"; "my dry eye plan?" is the plan all the same
  if (!asks) {
    if (SAVE_ONLY.test(s)) return { do: "save", name: "", also: "" };
    const m = SAVE.exec(s);
    if (m) {
      const mine = !!m[2] || !!m[3], tail = ends(m[4], TAIL);
      // while dictating a name ends in "plan" and nothing else is said with it: "keep it as my baseline, pressure 24 right eye" is a finding
      if (strict) return tail && !/^(?:call|make)/i.test(s) && (mine || /^(?:save|store)/i.test(s)) && !/[,;:\d]/.test(m[4]) && !EYE.test(m[4]) && m[4].split(" ").length <= 6 && !NO_NAME.test(m[4]) ? { do: "save", ...saved(m[4]) } : null;
      if (!NO_NAME.test(m[4]) && (tail || (!/^(?:call|make)/i.test(s) && (mine || /^(?:save|remember)\b/i.test(s))) || ends(saved(m[4]).name + " plan", TAIL) && new RegExp(`${TAIL}\\b`, "i").test(m[4]))) return { do: "save", ...saved(m[4]) };
      return null;
    }
    if (!strict) for (const f of SAVE_TOO) { const m = f.exec(s); if (m && !NO_NAME.test(m[3])) return { do: "save", ...saved(m[3]) }; }
  }
  const e = EYE.exec(s), t = e ? s.slice(0, e.index).trim() : s, of = /^((?:do|use|add|start|apply|open|load|follow|go with|show(?: me)?) )?((?:my|our) )((?:(?:usual|own|standard|regular|saved) )*)(plan|protocol|workup|routine|regimen) (?:for (?:an? |the )?|called )(.+)$/i.exec(t);
  const m = USE.exec(of ? `${of[1] ?? ""}${of[2]}${of[3]}${of[5]} ${of[4]}` : t); if (!m) return null;
  const [, verb, whose, usual, x, always] = m, my = /^(?:my|our)/i.test(whose ?? ""), mine = my || /usual|own|saved/i.test(usual) || !!always, tail = ends(x, TAIL);
  if (strict && usual && !mine) return null;      // "normal glaucoma workup" is what the exam showed
  // "dry eye", "add blepharitis", "show me the OCT", "start latanoprost" are about the patient, whatever a plan is called: it is a plan when it is called one, or is the doctor's
  if (!(tail || (mine && ends(x, KIND)) || (verb && ends(x, "(?:work-?ups?|work ups|regimens?|routines?)")) || (my && !strict))) return null;
  const plan = named(x, plans, mine); if (plan) return { do: "use", name: plan.name, plan, eye: e ? sideOf(e[1]) : null, also: "" };
  if (strict || asks) return null;
  // "my dry eye plan, but not in the left eye": the name first, the rest is said on the card, and an eye in it is chosen there and never here
  const u = USE.exec(s)!;
  for (const c of u[4].matchAll(/,\s*|\s+(?=(?:and|but|not|no|with|without|except|minus|plus|then|for|in|only)\b)/gi)) {
    const p = named(u[4].slice(0, c.index), plans, mine); if (p && (mine || ends(u[4].slice(0, c.index), TAIL))) return { do: "use", name: p.name, plan: p, eye: null, also: (u[4].slice(c.index + c[0].length) + u[5]).trim() };
  }
  if (new RegExp(`^${KIND}$`, "i").test(x)) return mine && tail ? { do: "list" } : null;      // "do my usual plan": which one?
  return (my || usual || (always && tail)) && ends(x, KIND) && !/[,;:]|\b(?:patients?|and|but|with|she|he|her|his|is|was)\b/i.test(x) && !NO_NAME.test(x) && cut(x, TAIL).length <= 60 && x.split(" ").length <= 7 ? { do: "use", name: cut(x, TAIL), plan: null, eye: e ? sideOf(e[1]) : null, also: "" } : null;
}

/** Asked by a press while somebody dictates: what is not the plan's name must reach the text, so only a plan that is saved, or a name with nothing else in it, counts. */
const sure = (o: Own, said: string, plans: Plan[]) => {
  const t = bare(said).replace(/^chart\W*/i, "").replace(/[\s.!?]+$/, "").replace(/,? please$/i, "");
  if (o.do === "list") return !EYE.test(t);
  if (ownPlan(said, plans, true)) return true;
  if (o.do === "use") return !!o.plan || (!o.also && ends(t.replace(EYE, ""), KIND) && o.name.split(" ").length <= 5);
  // the name is all that stands behind "as": it ends in "plan" ("... as my stye plan cornea clear" does not), or it is as short as a name is
  const words = o.name.split(" ");
  return !o.also && !/[,;:\d]/.test(t) && !EYE.test(t) && !/\b(?:and|but|with|no|not|she|he|her|his)\b/i.test(o.name) && !new RegExp(`\\b${TAIL}\\b`, "i").test(o.name) && words.length <= (ends(t, TAIL) ? 5 : /\bplan\b/i.test(t) ? 2 : 0);
};

/** The own plans named in a text, and the rest of it. `before`: it was dictated behind this text, and only what begins with "Chart" is taken out. An eye in a sentence of its own belongs to the
 *  plan only when it was typed and nothing follows ("My dry eye plan. Both eyes."): while somebody dictates (`live`) it is the heading of what comes next. */
export function ownIn(text: string, plans: Plan[], { before, live = false }: { before?: string; live?: boolean } = {}): { own: Own[]; rest: string } {
  const own: Own[] = [], rest: string[] = [], all = sentences(text), dictated = before !== undefined, call = new RegExp(`^\\s*${WAKE}\\s*[,.:?]*\\s*$`, "i"), wake = new RegExp(`^\\s*${WAKE}\\b`, "i");
  for (let i = 0; i < all.length; i++) {
    const { s, raw } = all[i], lost = /[\ue000-\uf8ff]/.test(raw), alone = !!s && call.test(s) && !!all[i + 1]?.s, last = own.at(-1);
    const eye = s && !dictated && !live && i === all.length - 1 && last?.do === "use" && !last.eye && !last.also && !rest.length ? onlyEye(s) : null; if (eye && last?.do === "use") { last.eye = eye; continue; }
    if (s && !dictated && !live && last && last.do !== "list" && !rest.length && /^(?:not|no|nothing|but|except|only|without|skip|leave out)\b/i.test(s)) { last.also = [last.also, s].filter(Boolean).join(" "); continue; }
    if (dictated && !(alone || wake.test(s)) || lost || (dictated && !i && hangs(before, text, { start: 0 }))) { rest.push(raw); continue; }
    const said = alone ? all[i + 1].s : s, got = ownPlan(said, plans, dictated) ?? null; if (!got || (live && !sure(got, said, plans))) { rest.push(raw); continue; }
    if (alone) i++; own.push(got);
    // what was said behind the name while somebody dictates may be a finding: it stands on the card and in the text ("my dry eye plan, and the disc is pink")
    if (live && got.do === "use" && got.also) rest.push(got.also[0].toUpperCase() + got.also.slice(1).replace(/[\s.!?]*$/, "."));
    // "Chart, my dry eye plan, left eye. Corneal ulcer 2 mm.": the eye may be the heading of the finding, so it stays in the text and is chosen on the card
    if ((dictated || live) && got.do === "use" && got.eye && all.slice(i + 1).some((x) => x.s && !wake.test(x.s))) { const e = EYE.exec(said.replace(/[\s.!?]+$/, "")); if (e) { rest.push(e[1][0].toUpperCase() + e[1].slice(1) + "."); got.eye = null; } }
  }
  return own.length ? { own, rest: rest.join(" ").replace(/[ \t]+/g, " ").trim() } : { own, rest: text };
}
