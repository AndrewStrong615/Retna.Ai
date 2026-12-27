// "Save this plan as my dry eye plan", "do my usual dry eye plan", "my plans": the doctor's own plans (backend/app/own_plans.py, components/encounter/MyPlans.tsx).
// Pure (e2e/assistant_unit.mjs). It only finds out WHICH card is meant; what is kept and what is filed stands on that card and waits for its press.
import { bare, hangs, WAKE } from "./ask.ts";
import { LEAD, onlyEye, type Side } from "./doing.ts";
import { sentences } from "./press.ts";

export type Plan = { plan_id: string; name: string; eyed: boolean; rows: string[] };
/** plan null: said like an own plan, but none has this name. also: what was said behind the name in the same sentence. */
export type Own = { do: "list" } | { do: "save"; name: string } | { do: "use"; name: string; plan: Plan | null; eye: Side | null; also: string };

const TAIL = "(?:plans?|protocols?|templates?|sets?)", KIND = `(?:${TAIL}|work-?ups?|work ups|regimens?|routines?|orders|drops|meds|testing|follow[ -]?up)`;
const flat = (s: string) => s.toLowerCase().replace(/[\u2019']s\b/g, "").replace(/[^\p{L}\p{N}]+/gu, " ").trim().split(" ").map((w) => (w.length > 3 ? w.replace(/s$/, "") : w)).join("");
const cut = (s: string, tail: string) => s.replace(new RegExp(`(?:(?:^|\\s+)${tail})+$`, "i"), "").trim();
/** One plan of this name, or none. `loose`: also without "workup", "drops" and the like, when only one can be meant. */
export function named(name: string, plans: Plan[], loose = false): Plan | null {
  const one = (f: (s: string) => string) => { const k = flat(f(name)), hit = k ? plans.filter((p) => flat(f(p.name)) === k) : []; return hit.length === 1 ? hit[0] : null; };
  return one((s) => cut(s, TAIL)) ?? (loose ? one((s) => cut(s, KIND)) : null);
}

const EYE = /(?:,?\s*(?:(?:in|for|on|to) )?(?:the )?(right eye|left eye|both eyes|right side|left side|bilateral(?:ly)?)|,?\s+(OD|OS|OU))$/i;
const LIST = /^(?:(?:show|open|list|see|edit|manage|give)(?: me)? |what are |which are )?(?:all )?(?:(?:of )?my (?:own |saved |usual )*(?:plans|protocols|templates)|(?:the )?(?:own|saved) plans)$|^(?:what|which) (?:plans|protocols|templates) (?:do i have|have i saved|did i save)(?: saved)?$|^(?:delete|remove|rename|change|edit) (?:one of )?my (?:.{2,60} )?(?:plans?|protocols?|templates?)$/i;
const SAVE = new RegExp(`^(?:(?:save|keep|store|remember) (?:(?:this|it|that|the|today(?:'|\\u2019)?s|her|his)(?: (?:note|plan|one))? )?as|(?:call|make) (?:this|it)(?: plan)?) (?:(my|our) |an? |the )?((?:usual |own |standard |new )*)(.+)$`, "i");
const SAVE_ONLY = /^(?:save|store) (?:this|the|today(?:'|\u2019)?s|my)(?: current)? plan(?: (?:for (?:later|next time|other patients|reuse)|to my plans))?$|^(?:save|keep|store) (?:this|it) (?:as a plan|(?:as one of|in|to|under|with) my plans)$/i;
const USE = /^((?:do|use|add|start|begin|apply|file|open|insert|enter|order|run|follow|go with|put in|show(?: me)?|give (?:her|him|them|the patient)|put (?:her|him|them|the patient) on) )?((?:my|our|the) )?((?:(?:usual|own|standard|regular|normal|typical|saved) )*)(.+?)((?:,? (?:as usual|as always|like always|again|please))*)$/i;

/** One sentence, without "Chart". `strict` (said while dictating): only a whole wording with a name that is saved. */
export function ownPlan(sentence: string, plans: Plan[], strict = false): Own | null {
  const s = bare(sentence).replace(/[\s.!?]+$/, "").replace(/[\s,]+(?:please|thanks|thank you)$/i, "").replace(LEAD, "").replace(/\s+/g, " ").trim();
  if (!s || s.length > 200) return null;
  if (LIST.test(s)) return { do: "list" };
  if (/\?\s*$/.test(sentence) && !/^\W*(?:(?:can|could|would|will) you|(?:can|could) we)\b/i.test(bare(sentence))) return null;      // "Did my dry eye plan help?"
  if (SAVE_ONLY.test(s)) return { do: "save", name: "" };
  let m = SAVE.exec(s);
  if (m) { const mine = !!m[1] || !!m[2], tail = new RegExp(`\\b${TAIL}$`, "i").test(m[3]); return (mine || tail || /^save\b/i.test(s)) && !/^(?:is|draft|final|needed|before|a?bove|pdf)\b/i.test(m[3]) ? { do: "save", name: cut(m[3], TAIL) } : null; }
  const e = EYE.exec(s), eye: Side | null = !e ? null : /right/i.test(e[1] ?? "") ? "OD" : /left/i.test(e[1] ?? "") ? "OS" : e[1] ? "OU" : (e[2].toUpperCase() as Side), t = e ? s.slice(0, e.index).trim() : s;
  if (!(m = USE.exec(t))) return null;
  const [, verb, whose, usual, x, always] = m, mine = /^(?:my|our)/i.test(whose ?? "") || !!usual || !!always, tail = new RegExp(`\\b${TAIL}$`, "i").test(x);
  if (!mine && !verb && !tail) return null;      // "dry eye" by itself is a question about the record
  const plan = named(x, plans, mine); if (plan) return { do: "use", name: plan.name, plan, eye, also: "" };
  if (strict) return null;
  // "my dry eye plan, but without the ointment": the name first, the rest is said on the card
  for (const c of x.matchAll(/,\s*|\s+(?=(?:and|but|with|without|except|minus|plus|then|for|in)\b)/gi)) {
    const p = named(x.slice(0, c.index), plans, mine); if (p) return { do: "use", name: p.name, plan: p, eye, also: x.slice(c.index + c[0].length).trim() };
  }
  if (new RegExp(`^${KIND}$`, "i").test(x)) return mine && tail ? { do: "list" } : null;      // "do my usual plan": which one?
  return (/^(?:my|our)/i.test(whose ?? "") || usual || (always && tail)) && new RegExp(`\\b${KIND}$`, "i").test(x) && !/[,;]/.test(x) && cut(x, TAIL).length <= 60 ? { do: "use", name: cut(x, TAIL), plan: null, eye, also: "" } : null;
}

/** The own plans named in a text, and the rest of it. "My dry eye plan. Both eyes." is one. `dictated`: `before` = the text it was said behind; only what begins with "Chart" is taken out. */
export function ownIn(text: string, plans: Plan[], dictated?: { before: string }): { own: Own[]; rest: string } {
  const own: Own[] = [], rest: string[] = [], all = sentences(text), call = new RegExp(`^\\s*${WAKE}\\s*[,.:?]*\\s*$`, "i"), wake = new RegExp(`^\\s*${WAKE}\\b`, "i");
  for (let i = 0; i < all.length; i++) {
    const { s, raw } = all[i], lost = /[\ue000-\uf8ff]/.test(raw), alone = !!s && call.test(s) && !!all[i + 1]?.s, last = own.at(-1);
    const eye = s && last?.do === "use" && !last.eye && all.slice(0, i).at(-1)?.s && rest.length === 0 ? onlyEye(s) : null; if (eye && last?.do === "use") { last.eye = eye; continue; }
    if (dictated && !(alone || wake.test(s)) || lost || (dictated && !i && hangs(dictated.before, text, { start: 0 }))) { rest.push(raw); continue; }
    const got = ownPlan(alone ? all[i + 1].s : s, plans, !!dictated); if (!got) { rest.push(raw); continue; }
    if (alone) i++; own.push(got);
  }
  return own.length ? { own, rest: rest.join(" ").replace(/[ \t]+/g, " ").trim() } : { own, rest: text };
}
