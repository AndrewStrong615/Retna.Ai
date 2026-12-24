// Drug names in dictated text. The speech engine writes many of them by ear ("Latin operas", "brimminating"). This file finds
// such places and says which known name they sound like. It never decides alone what the physician meant:
//   - `known`:  a spelling slip of a name on this patient's chart ("latanaprost"): one word, the same first letter, at most two letters off, where a drug is spoken
//               of, among ordinary words, and no other known name (here or in other.ts) comes near. The page writes it, shows what was heard, one press puts that back.
//               Anything looser wrote wrong drugs in three reviews in a row (Demerol -> timolol): sounding alike is only a reason to ask.
//   - otherwise the page asks: the names that fit (at most three), or keep the words as heard.
// Pure text, no browser, no server, nothing leaves the device. Checks: e2e/speech_unit.mjs.

import { OTHER } from "./other.ts";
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
// Every pair of letters once: this runs over all names for every new word, also while the physician types.
const LETTERS = 26, code = (s: string) => Uint8Array.from(s, (c) => c.charCodeAt(0) - 97), chr = (i: number) => String.fromCharCode(97 + i);
const GONE = Float64Array.from({ length: LETTERS }, (_, i) => gone(chr(i))), SWAP = Float64Array.from({ length: LETTERS * LETTERS }, (_, i) => swap(chr(Math.floor(i / LETTERS)), chr(i % LETTERS)));
type Key = { letters: Uint8Array; size: number };
const keyOf = (s: string): Key => { const letters = code(s); return { letters, size: letters.reduce((n, c) => n + GONE[c], 0) }; };
const row = new Float64Array(400);
function same(a: Key, b: Key, least = 0): number {
  const size = Math.max(a.size, b.size); if (!size || Math.min(a.size, b.size) / size <= least) return 0;   // the lengths alone say no
  const A = a.letters, B = b.letters; row[0] = 0; for (let j = 0; j < B.length; j++) row[j + 1] = row[j] + GONE[B[j]];
  for (let i = 0; i < A.length; i++) {
    let left = row[0]; row[0] += GONE[A[i]];   // `left` = the old value one place to the left
    for (let j = 0; j < B.length; j++) { const old = row[j + 1]; row[j + 1] = Math.min(left + SWAP[A[i] * LETTERS + B[j]], old + GONE[A[i]], row[j] + GONE[B[j]]); left = old; }
  }
  return 1 - row[B.length] / size;
}
/** 1 = sounds the same, 0 = nothing in common. */
export const alike = (a: string, b: string): number => same(keyOf(a), keyOf(b));

const EYLEA = /^(?:(?:e[iy]?|a[iey]|i)l(?:[ei]|ee|[ei]y|ie|y)a|(?:i|hi|high|eye|ay) ?l(?:eah?|ia|y a))$/i;   // too short for sounds: "Ilea", "Aylia", "I Leah". Only where an injection may be meant: Elia is a daughter too
const SHOT = /\b(?:inject(?:ed|ion)?(?: (?:of|with))?|intravitreal|continu(?:e|ed|ing)|on|treated with|received|gave|given|repeat(?:ed)?|switch(?:ed)? (?:\w+ ){0,3}(?:to|from))(?: (?:the|her|his|their|on))*\s*$/i, SHOT_AFTER = /^\s*,?\s*(?:injections?\b|every \w+ weeks|(?:(?:in|to) )?(?:the )?(?:right|left|both) eyes?\b|\d+ milligrams?|today\b)/i;
/** How many letters differ. */
export function edits(a: string, b: string): number {
  let row = Array.from({ length: b.length + 1 }, (_, j) => j);
  for (let i = 0; i < a.length; i++) { const next = [i + 1]; for (let j = 0; j < b.length; j++) next.push(Math.min(row[j] + +(a[i] !== b[j]), row[j + 1] + 1, next[j] + 1)); row = next; }
  return row[b.length];
}
// ---- finding the places ----------------------------------------------------------------------------------------------------------------
export type Place = { start: number; end: number; heard: string; options: string[]; known: boolean };   // options: nearest first
const ALL = [...DRUGS.map((name) => ({ name, key: sound(name), eye: true })), ...OTHER.map((name) => ({ name, key: sound(name), eye: false })).filter((d) => d.key.length > 4)].map((d) => ({ ...d, snd: keyOf(d.key) }));
const lower = (s: string) => s.toLowerCase();
const JOINED = new Map(DRUGS.map((d) => [lower(d), d]));
export const PARTS = new Set([...DRUGS.flatMap((d) => lower(d).split(" ")), ...OTHER.map(lower)]);   // written correctly: nothing to do
const AUTO = 0.8, CLEAR = 0.12;   // written without asking only when this alike, and this much more alike than every other name
// One slip of the tongue apart from another name (prednisone / prednisolone): never written without asking, however well it fits.
export const twin = (d: string) => ALL.some((o) => lower(o.name) !== lower(d) && lower(o.name).endsWith(lower(d))) || nearest(sound(d)).some((o) => lower(o.name) !== lower(d) && o.score >= 0.85);   // or the end of a longer name (ofloxacin: moxifl-, levofl-). Worked out only when asked: for all names at once it held every page load up for seconds
/** Known names in what the chart says ("Latanoprost 0.005% ophthalmic solution" -> latanoprost), whole words only: "Ciprofloxacin" is not ofloxacin. */
const WHOLE = DRUGS.map((d) => [d, new RegExp(`\\b${d}\\b`, "i")] as const);
export const chartNames = (chart: string[]) => WHOLE.filter(([, re]) => chart.some((c) => re.test(c))).map(([d]) => d);
const rank = new Map<string, { name: string; score: number; eye: boolean }[]>();   // the same sounds come back at every key press
function nearest(key: string) {
  let r = rank.get(key);
  if (!r) { if (rank.size > 20000) rank.clear(); const k = keyOf(key.slice(0, 390)); rank.set(key, r = ALL.map((d) => ({ name: d.name, eye: d.eye, score: same(k, d.snd, 0.45) })).filter((d) => d.score > 0.45).sort((a, b) => b.score - a.score)); }
  return r;
}
/** The drug name of all that sounds most like it. */
export const nearestDrug = (key: string) => nearest(key)[0] as { name: string; score: number } | undefined;
// Words that are never part of a misheard name: instructions, doses, eyes.
const FIXED = new Set(("stop start stopped started continue keep using use take taking takes took refill taper add begin switch switched hold increase decrease restart resume give gave given inject injected tolerating tolerated prescribe the to "
  + "right left both eye eyes od os ou once twice three four five six seven eight nine ten daily day days week weeks month months every at bedtime night morning hours milligram milligrams mg percent drop drops ointment gel injection implant and or because plan assessment them they it this that she he him her his with without no not now out off too ok okay only").split(" "));
// Small words that a misheard name may hold in its middle but not at its edge ("There is a", "attack in").
const EDGE = new Set("is in on as by was were are be been has have had of at for from uses used".split(" "));
export const NAMED = /\b(?:doctor|dr|professor|nurse|mr|mrs|ms|miss)\.?\s+(?:[a-z]+\s+)?$/i;   // a person
// Everyday eye words that sound like a brand (Acular, Vyzulta, Avastin, AREDS, Zylet): never asked about.
const EYE_WORDS = new Set("macula macular visual vision visit visits lid lids shield pciol slit brvo entropion ectropion trichiasis polycarbonate microtropia exotropia esotropia autofluorescence hemoglobin haemoglobin angiogram interval bulb bulbs lasik prk rheumatology observation cherry attack attacks above terminal shorten shortens shortening examination refraction cycloplegia cortical mean deviation dialysis baby son daughter rubeosis cannulation instilled sample plus statin ipad wipes reassess snellen alcon bausch aciclovir topical lubricant lubrication lubricating combination beta blocker prostaglandin analog analogue carbonic anhydrase inhibitor agonist alpha rho kinase miotic miotics rosacea subtenon inflammation presentation nutritional cylinder serum steroid steroids antibiotic antibiotics antiviral tear tears correction hi spherical cylinders axis axes vertex balance balanced dioptre dioptres bifocals myopic".split(" "));
export const BEFORE = /\b(?:stop(?:ped|ping)?|start(?:ed|ing)?|continu(?:e|ed|ing)|keep(?: \w+)?|using|use|uses|on|tak(?:e|es|ing)|took|refill(?:ed)?|taper(?:ed|ing)?|add(?:ed)?|begin|began|switch(?:ed)? (?:\w+ ){0,3}(?:to|from)|hold|restart(?:ed)?|resume|g[ai]ve(?:n)?|inject(?:ed)?|intravitreal|prescribed?|allerg(?:ic|y) to|tolerat(?:e|es|ed|ing)|increase|decrease|(?:treated|managed|controlled) with)(?: (?:the|her|his|their|on|an?|some|more|back|today))*\s*$/i;
export const AFTER = /^\s*,?\s*(?:\d|(?:ointment|drops?|gel|injection|implant|vitamins?|acetate|once|twice|one|two|three|four|five|six|every|nightly|daily|weekly|at (?:bedtime|night)|q[a-z]*|b\.?i\.?d|t\.?i\.?d|milligrams?|mgs?|percent|point)\b|(?:both|right|left) eyes?,? (?:once|twice|every|at|daily|today|\w+ times)|(?:(?:was|is) (?:not covered|denied|too expensive)|(?:has )?caused|burns))/i;
const GLUED = /^(stop|start|add|refill|begin|hold|taper|continue)(?=[a-z]{6})/i;   // "Addorzolamide": the instruction must survive

/** Places in `text` that sound like a drug name but are not one. `chart` = names on this patient's chart (medications, treatments, allergies). */
export function findNames(text: string, chart: string[] = []): Place[] {
  const words = [...text.matchAll(/[A-Za-z][A-Za-z'’]*/g)].map((m) => ({ w: lower(m[0]), at: m.index, end: m.index + m[0].length }));
  const mine = new Set(chartNames(chart));
  const found: (Place & { score: number })[] = [];
  for (let i = 0; i < words.length; i++) for (let n = 1; n <= 4 && i + n <= words.length; n++) {
    const last = words[i + n - 1], whole = n > 1 && n < 4 ? JOINED.get(words[i].w + words[i + 1].w + (n > 2 ? last.w : "")) : undefined;
    if (whole && /^[A-Za-z\s-]+$/.test(text.slice(words[i].at, last.end))) { found.push({ start: words[i].at, end: last.end, heard: text.slice(words[i].at, last.end), options: [whole], known: false, score: 1.1 }); break; }   // "hydroxy chloroquine": written apart
    if (PARTS.has(last.w) || FIXED.has(last.w) || EYE_WORDS.has(last.w)) break;
    if (/^sphere?o?s?$/.test(last.w) && !BEFORE.test(text.slice(Math.max(0, words[i].at - 60), last.at))) break;   // glasses ("minus 2.25 sphere"); only "injected sphere" may be Syfovre
    let start = words[i].at; const end = last.end;
    if (n > 1 && /[^A-Za-z'’\s-]/.test(text.slice(words[i + n - 2].end, last.at))) break;   // never across a comma, a full stop or a number
    const glued = n === 1 ? GLUED.exec(last.w) : null;
    if (glued) start += glued[0].length;
    const heard = text.slice(start, end), key = sound(heard);
    if (n < 3 && EYLEA.test(heard)) { if (!NAMED.test(text.slice(0, start)) && (SHOT.test(text.slice(Math.max(0, start - 60), start)) ? !/^\s*(?:,|and\b|who\b)/.test(text.slice(end)) : !/\bwith\s*$/i.test(text.slice(0, start)) && SHOT_AFTER.test(text.slice(end)))) found.push({ start, end, heard, options: ["Eylea"], known: false, score: 1 }); continue; }
    if (key.length < 4 || EDGE.has(last.w) || last.w === "a" || last.w === "an" || (n > 1 && EDGE.has(words[i].w))) continue;
    const ahead = text.slice(Math.max(0, start - 60), start), after = AFTER.exec(text.slice(end, end + 60));
    if (NAMED.test(ahead)) continue;
    const ordinary = !glued && words.slice(i, i + n).every((x) => WORDS.has(x.w.replace(/['’].*$/, "")) || WORDS.has(x.w.replace(/(?:s|es|ed|d|ing|ly)$/, "")));
    const strong = !!glued || BEFORE.test(ahead) || (!!after && !(ordinary && /\d/.test(after[0])));   // "above 5 mm": a number alone does not make an ordinary word a drug
    if (ordinary && !strong) continue;
    const near = nearest(key).filter((d) => d.eye || !ordinary), best = near[0]?.score ?? 0;   // near[0] = the nearest name of all
    // Only an eye drug makes a question, or a very near other name where a medicine is spoken of; the other names always take part in the answer.
    if (!((near.find((d) => d.eye)?.score ?? 0) >= (ordinary ? 0.74 : strong ? 0.62 : 0.78) || (strong && key.length > 5 && best >= 0.8))) continue;
    const chartName = near.find((x) => mine.has(x.name));
    // a longer name that begins like it is as likely: "dorzol" may be Durezol or the start of dorzolamide
    const longer = key.length >= 5 ? ALL.filter((d) => d.eye && d.key.length > key.length && d.key.startsWith(key)).map((d) => d.name) : [];
    const spelt = n === 1 && heard.length >= 7 && !!chartName && heard[0].toLowerCase() === lower(chartName.name)[0] && edits(lower(heard), lower(chartName.name)) <= 2;
    // a strange word beside it may be the other half of another drug ("levo ofloxasin", "latanoprostin bunod")
    const plain = (x?: (typeof words)[number], gap = "") => !x || /[^A-Za-z'’,\s-]/.test(gap) || WORDS.has(x.w) || FIXED.has(x.w) || EDGE.has(x.w) || (PARTS.has(x.w) && gap.includes(","));
    const known = spelt && strong && !ordinary && (!!glued || plain(words[i - 1], text.slice(words[i - 1]?.end, start))) && plain(words[i + n], text.slice(end, words[i + n]?.at)) && !!chartName && !twin(chartName.name) && chartName.score >= AUTO && longer.every((d) => d === chartName.name) && near.every((x) => x === chartName || x.score <= chartName.score - CLEAR);
    const options = near.filter((x) => x.score >= Math.min(best - 0.1, chartName && chartName.score >= 0.62 ? chartName.score : 1)).sort((a, b) => b.score + +mine.has(b.name) * 0.05 - a.score - +mine.has(a.name) * 0.05).slice(0, longer.length ? 2 : 3).map((x) => x.name);
    for (const d of longer) if (!options.includes(d) && options.length < 3) options.push(d);
    found.push({ start, end, heard, options: known ? [chartName!.name] : options, known, score: best + n * 0.001 });
  }
  const out: Place[] = [];
  for (const { score, ...p } of found.sort((a, b) => b.score - a.score)) if (!out.some((o) => p.start < o.end && o.start < p.end)) out.push(p);
  return out.sort((a, b) => a.start - b.start);
}
