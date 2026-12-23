// Drug names in dictated text. The speech engine writes many of them by ear ("Latin operas", "brimminating"). This file finds
// such places and says which known name they sound like. It never decides alone what the physician meant:
//   - `known`:  the name is on this patient's chart, and no other known drug sounds nearly as close. The page writes it in, shows
//               what was heard, and one press puts that back.
//   - otherwise the page asks: the names that fit (at most three), or keep the words as heard.
// Pure text, no browser, no server, nothing leaves the device. Checks: e2e/speech_unit.mjs.

import { WORDS } from "./words.ts";

// Eye drugs, generic and brand. A name missing here is simply never offered (the words stay as heard).
export const DRUGS = [
  "latanoprost", "bimatoprost", "travoprost", "tafluprost", "timolol", "betaxolol", "levobunolol", "carteolol", "brimonidine", "apraclonidine", "dorzolamide",
  "brinzolamide", "acetazolamide", "methazolamide", "netarsudil", "pilocarpine", "prednisolone", "prednisone", "difluprednate", "loteprednol", "fluorometholone", "dexamethasone",
  "triamcinolone", "moxifloxacin", "ofloxacin", "ciprofloxacin", "gatifloxacin", "besifloxacin", "levofloxacin", "erythromycin", "azithromycin", "tobramycin", "gentamicin", "vancomycin", "bacitracin",
  "natamycin", "voriconazole", "doxycycline", "amoxicillin", "cephalexin", "ketorolac", "bromfenac", "nepafenac", "diclofenac", "cyclosporine", "lifitegrast", "olopatadine", "ketotifen", "azelastine",
  "atropine", "cyclopentolate", "tropicamide", "phenylephrine", "homatropine", "valacyclovir", "acyclovir", "ganciclovir", "trifluridine", "aflibercept", "faricimab", "bevacizumab", "ranibizumab",
  "brolucizumab", "pegcetacoplan", "avacincaptad", "hydroxychloroquine", "methotrexate", "adalimumab", "tamsulosin", "varenicline", "perfluorohexyloctane",
  "Xalatan", "Lumigan", "Travatan", "Vyzulta", "Rocklatan", "Rhopressa", "Zioptan", "Timoptic", "Istalol", "Cosopt", "Combigan", "Alphagan", "Simbrinza", "Trusopt", "Azopt", "Diamox",
  "Pred Forte", "Durezol", "Lotemax", "Tobradex", "Maxitrol", "Zylet", "Vigamox", "Ocuflox", "Besivance", "Polytrim", "Acular", "Prolensa", "Ilevro", "Restasis", "Cequa", "Xiidra", "Miebo", "Tyrvaya",
  "Pataday", "Zaditor", "Eylea", "Vabysmo", "Avastin", "Lucentis", "Beovu", "Byooviz", "Cimerli", "Pavblu", "Syfovre", "Izervay", "Ozurdex", "Iluvien", "Yutiq", "Triesence", "Kenalog", "Susvimo", "Plaquenil", "Humira", "Flomax",
  "AREDS",
];

// ---- how a word sounds, roughly ---------------------------------------------------------------------------------------------------
// One letter per sound. Vowels are all "a": the engine and speakers vary them most. Spaces fall away: it often cuts one name into several words.
export function sound(s: string): string {
  let w = s.toLowerCase().normalize("NFD").replace(/[^a-z]/g, "");
  w = w.replace(/^x/, "z").replace(/^ps/, "s").replace(/^rh/, "r").replace(/^wr/, "r");
  for (const [a, b] of [["tion", "san"], ["sch", "sk"], ["sh", "s"], ["ch", "k"], ["ph", "f"], ["th", "t"], ["gh", "g"], ["ck", "k"], ["qu", "kw"], ["x", "ks"], ["ce", "se"], ["ci", "si"], ["cy", "si"], ["c", "k"], ["q", "k"], ["j", "g"], ["z", "s"], ["ing", "an"]] as const) w = w.split(a).join(b);
  w = w.replace(/(?<=[aeiouy])h/g, "").replace(/w/g, "");
  return w.replace(/[aeiouy]+/g, "a").replace(/(.)\1+/g, "$1");
}
const NEAR = ["bp", "dt", "gk", "fvb", "mn", "lr", "sk"];   // sounds that are easily taken for each other
const swap = (a: string, b: string) => a === b ? 0 : NEAR.some((g) => g.includes(a) && g.includes(b)) ? 0.4 : a === "a" || b === "a" ? 1.2 : 1;
const gone = (c: string) => (c === "a" ? 0.35 : "lrnmht".includes(c) ? 0.7 : 1);
// 1 = sounds the same, 0 = nothing in common
export function alike(a: string, b: string): number {
  let row = [0]; for (let j = 0; j < b.length; j++) row.push(row[j] + gone(b[j]));
  for (let i = 0; i < a.length; i++) {
    const next = [row[0] + gone(a[i])];
    for (let j = 0; j < b.length; j++) next.push(Math.min(row[j] + swap(a[i], b[j]), row[j + 1] + gone(a[i]), next[j] + gone(b[j])));
    row = next;
  }
  const size = Math.max(...[a, b].map((x) => [...x].reduce((n, c) => n + gone(c), 0)));
  return size ? 1 - row[b.length] / size : 0;
}

// ---- finding the places ----------------------------------------------------------------------------------------------------------------
export type Place = { start: number; end: number; heard: string; options: string[]; known: boolean };   // options: nearest first
const ALL = DRUGS.map((name) => ({ name, key: sound(name) }));
const lower = (s: string) => s.toLowerCase();
const PARTS = new Set(DRUGS.flatMap((d) => lower(d).split(" ")));
// Words that are never part of a misheard name: instructions, doses, eyes.
const FIXED = new Set(("stop start stopped started continue keep using use take taking takes took refill taper add begin switch switched hold increase decrease restart resume give gave given inject injected tolerating tolerated prescribe the to "
  + "right left both eye eyes od os ou once twice three four five daily day days week weeks month months every at bedtime night morning hours milligram milligrams mg percent drop drops ointment gel injection implant and or because plan assessment them they it this that she he him her his with without").split(" "));
// Everyday eye words that sound like a brand (Acular, Vyzulta, Avastin, AREDS, Zylet): never asked about.
const EYE_WORDS = new Set("macula macular visual vision visit visits lid lids shield pciol slit brvo".split(" "));
const BEFORE = /\b(?:stop(?:ped|ping)?|start(?:ed|ing)?|continu(?:e|ed|ing)|keep(?: \w+)?|using|use|uses|on|tak(?:e|es|ing)|took|refill(?:ed)?|taper(?:ed|ing)?|add(?:ed)?|begin|began|switch(?:ed)? (?:\w+ ){0,3}(?:to|from)|hold|restart(?:ed)?|resume|g[ai]ve(?:n)?|inject(?:ed)?|intravitreal|prescribed?|allerg(?:ic|y) to|like|tolerat(?:e|es|ed|ing)|increase|decrease|with|then)(?: (?:the|her|his|their|on|an?|some|more|back|today))*\s*$/i;
const AFTER = /^\s*,?\s*(?:\d|(?:ointment|drops?|gel|injection|implant|vitamins?|acetate|once|twice|one|two|three|four|five|six|every|nightly|daily|weekly|at (?:bedtime|night)|q[a-z]*|b\.?i\.?d|t\.?i\.?d|milligrams?|mgs?|percent|point)\b|(?:both|right|left) eyes?,? (?:once|twice|every|at|daily|today|\w+ times)|(?:(?:was|is) (?:not covered|denied|too expensive)|(?:has )?caused|burns))/i;
const GLUED = /^(stop|start|add|refill|begin|hold|taper|continue)(?=[a-z]{6})/i;   // "Addorzolamide": the instruction must survive

/** Places in `text` that sound like a drug name but are not one. `chart` = names on this patient's chart (medications, treatments, allergies). */
export function findNames(text: string, chart: string[] = []): Place[] {
  const words = [...text.matchAll(/[A-Za-z][A-Za-z'’]*/g)].map((m) => ({ w: lower(m[0]), at: m.index, end: m.index + m[0].length }));
  const mine = new Set(ALL.filter((d) => chart.some((c) => lower(c).includes(lower(d.name)))).map((d) => d.name));
  const found: (Place & { score: number })[] = [];
  for (let i = 0; i < words.length; i++) for (let n = 1; n <= 4 && i + n <= words.length; n++) {
    const last = words[i + n - 1];
    if (PARTS.has(last.w) || FIXED.has(last.w) || EYE_WORDS.has(last.w)) break;
    let start = words[i].at; const end = last.end;
    if (n > 1 && /[^A-Za-z'’\s-]/.test(text.slice(words[i + n - 2].end, last.at))) break;   // never across a comma, a full stop or a number
    const glued = n === 1 ? GLUED.exec(last.w) : null;
    if (glued) start += glued[0].length;
    const heard = text.slice(start, end), key = sound(heard);
    if (key.length < 4) continue;
    const strong = !!glued || BEFORE.test(text.slice(Math.max(0, start - 60), start)) || AFTER.test(text.slice(end, end + 60));
    const ordinary = !glued && words.slice(i, i + n).every((x) => WORDS.has(x.w.replace(/['’].*$/, "")) || WORDS.has(x.w.replace(/(?:s|es|ed|d|ing|ly)$/, "")));
    if (ordinary && !strong) continue;
    const near = ALL.map((d) => ({ name: d.name, score: alike(key, d.key) })).sort((a, b) => b.score - a.score || +mine.has(b.name) - +mine.has(a.name));
    const best = near[0].score;
    if (best < (ordinary ? 0.74 : strong ? 0.62 : 0.78)) continue;
    const chartName = near.find((x) => mine.has(x.name));
    // a longer name that begins like it is as likely: "dorzol" may be Durezol or the start of dorzolamide
    const longer = key.length >= 5 ? ALL.filter((d) => d.key.length > key.length && d.key.startsWith(key)).map((d) => d.name) : [];
    const known = longer.every((d) => d === chartName?.name) && !!chartName && chartName.score >= 0.74 && near.every((x) => mine.has(x.name) && x.score < chartName.score || x === chartName || x.score <= chartName.score - 0.12);
    const options = near.filter((x) => x.score >= Math.min(best - 0.1, chartName && chartName.score >= 0.62 ? chartName.score : 1)).slice(0, 3).map((x) => x.name);
    for (const d of longer) if (!options.includes(d) && options.length < 3) options.push(d);
    found.push({ start, end, heard, options: known ? [chartName!.name] : options, known, score: best + n * 0.001 });
  }
  const out: Place[] = [];
  for (const { score, ...p } of found.sort((a, b) => b.score - a.score)) if (!out.some((o) => p.start < o.end && o.start < p.end)) out.push(p);
  return out.sort((a, b) => a.start - b.start);
}
