// Eye words the speech engine wrote by ear: "intermediate dreusen", "antirior chamber", "caratoconus". About 1 eye word in 5 came back like that, and a finding
// under a wrong word is not recognised, or stands in the note as heard. This writes the right word when nothing else can be meant; the page shows what was heard,
// one press puts it back (components/Heard.tsx). When unsure the word stays as heard: that costs a question, a wrong word could cost a finding. So never:
//   - over a real word, a name or a drug (WORDS, NEAR, names.ts), nor when a second eye word sounds nearly as close (RIVALS: words that are known but never written);
//   - when something else may be hidden in it: a number, an eye ("corneod" = cornea OD), a "no" ("nomeculopathy" = no maculopathy), a second word ("maculon" = macula on).
// Real words in a wrong place ("macula flap") only as the whole phrases in PHRASES. Pure text, nothing leaves the device. Checks: e2e/speech_unit.mjs.
import { AFTER, alike, BEFORE, edits, NAMED, nearestDrug, PARTS, sound } from "./names.ts";
import { NEAR } from "./near.ts";
import { WORDS } from "./words.ts";

// What may be written. Left out on purpose, because one letter turns the meaning round: esotropia / exotropia, entropion / ectropion, (non)proliferative, hyper- / hypo-.
export const EYE = `cornea corneas corneal conjunctiva conjunctival conjunctivitis macula macular maculopathy vitreous retina retinal retinopathy retinopexy periphery peripheral sclera scleral sclerosis
  drusen edema hemorrhage hemorrhages microaneurysm microaneurysms exudate exudates exudative anterior posterior inferior superior inferiorly superiorly guttata syneresis collarettes blepharitis meibomian
  telangiectasia chalazion hypopyon hyphema synechiae keratic precipitates keratitis keratopathy keratoconus keratouveitis uveitis iritis glaucoma cataract cataracts subretinal intraretinal epiretinal preretinal
  panretinal subconjunctival subcapsular capsular capsule neovascularization intravitreal intraocular extraocular iridotomy trabeculoplasty trabeculectomy vitrectomy photocoagulation phacoemulsification
  capsulotomy opacification detachment lattice degeneration horseshoe pterygium pinguecula choroidal chorioretinopathy gonioscopy pachymetry lagophthalmos trichiasis nystagmus amblyopia anisometropia cystoid
  ellipsoid punctate punctal epithelial endothelial epithelium endothelium dermatochalasis pseudoexfoliation preauricular fluorescein ophthalmicus papilledema staphyloma fovea foveal chamber nuclear cortical
  vessels assessment Schirmer Amsler`.trim().split(/\s+/);
const RIVALS = `esotropia exotropia esophoria exophoria hypertropia hypotropia hyperopia myopia astigmatism presbyopia entropion ectropion proliferative nonproliferative retinoschisis retinitis endophthalmitis
  panophthalmitis ophthalmitis episcleritis scleritis scleromalacia dacryocystitis dacryoadenitis canaliculitis cellulitis neuritis neuropathy papillitis papillae papillary papilloma papillopathy choroiditis choroidopathy choroid
  choroideremia chorioretinitis chorioretinal neuroretinitis chemosis epiphora blepharospasm blepharoplasty blepharochalasis conjunctivochalasis conjunctivoplasty photopsia photopsias photophobia metamorphopsia diplopia
  aniseikonia anisocoria aphakia aphakic pseudophakia pseudophakic phakic iridocyclitis iridectomy iridoplasty goniotomy goniosynechiae canaloplasty cyclophotocoagulation keratectomy keratoplasty
  keratometry keratotomy keratoconjunctivitis keratolysis topography tomography angiography pseudodrusen pseudohypopyon vitelliform vitritis vasculitis arteritis arteriolar cilioretinal subfoveal extrafoveal parafoveal perifoveal
  peripapillary parapapillary perivascular suprachoroidal supraciliary intrastromal intracameral intracorneal intraconal extraconal extracapsular intracapsular intracanalicular episcleral subepithelial transepithelial epitheliopathy endotheliopathy endotheliitis stromal limbal
  trabecular trabeculitis trabeculotomy sclerotomy sclerectomy vitreolysis vitreomacular vitreoretinal vitreoretinopathy hemorrhagic hematoma hyphemas hypotony revascularization postauricular periocular interocular binocular monocular
  subtarsal pretarsal tarsal retrobulbar peribulbar synechia synchysis collarette pannus follicles phlyctenule symblepharon ankyloblepharon coloboma aniridia albinism nanophthalmos microphthalmos buphthalmos enophthalmos
  exophthalmos strabismus distichiasis madarosis poliosis elschnig punctum puncta canaliculus capsulorhexis capsulectomy phacolytic phacomorphic pseudoholes telangiectatic exudation
  transudate keratin keratinized keratinization keratocyte endophytum scleroderma glaucomatous cataractous attachment reattachment keratosis keratoses papule papules papular pupil pupils retinyl perimetry calcification regeneration corona hyperemia hyperemic glioma dermatitis parotitis scoliosis drusenoid edematous foveolar foveoschisis microcystic cystic cysts cyst`.trim().split(/\s+/);
const lower = (s: string) => s.toLowerCase(), ALL = [...EYE, ...RIVALS].map((name, i) => ({ name, low: lower(name), key: sound(name), write: i < EYE.length }));
const stem = (w: string) => w.replace(/(?:al|ar|as|es|ly|a|e|s|y)+$/, "");   // cornea, corneas, corneal: one word for the question "could another one be meant?"
export const KNOWN = new Set([...ALL.map((x) => x.low), ...NEAR]);
// How alike (half by sound, half by letters), and how far ahead of every other word: by so much, or less than half as far away as the next one.
const LIKE = 0.78, LEAD = 0.15, HALF = 0.45;

// Written like this again and again, in every voice tried, but too far off for the measure above.
const OFTEN = new Map([["edimer", "edema"], ["vitreus", "vitreous"], ["vitrius", "vitreous"], ["cholorets", "collarettes"], ["cholerets", "collarettes"]]);

/** The one eye word that a word heard wrong stands for, or null. */
export function eyeWord(heard: string): string | null {
  const w = lower(heard), key = sound(w);
  if (OFTEN.has(w)) return OFTEN.get(w)!;
  if (w.length < 5 || w.length > 24 || KNOWN.has(w) || WORDS.has(w) || PARTS.has(w)) return null;
  // letters first (cheap): the sounds are compared only where the letters leave a chance
  const like = (x: (typeof ALL)[number], least: number) => { const n = Math.max(w.length, x.low.length), room = (2 - 2 * least) * n; if (Math.abs(w.length - x.low.length) > room) return 0; const e = edits(w, x.low); return e > room ? 0 : (alike(key, x.key) + 1 - e / n) / 2; };
  let top = ALL[0], best = 0; for (const x of ALL) if (x.write) { const s = like(x, LIKE); if (s > best) { best = s; top = x; } }
  const limit = Math.max(best - LEAD, 1 - (1 - best) / HALF);
  if (best < LIKE || ALL.some((x) => stem(x.low) !== stem(top.low) && like(x, limit) > limit)) return null;
  // Is it the eye word with something in front or behind? Then that would be lost.
  const e = edits(w, top.low);
  for (let k = 1; k <= 5; k++) if (edits(w.slice(k), top.low) <= e - k || (k > 1 && edits(w.slice(0, -k), top.low) <= e - k)) return null;
  if (/^micro/.test(top.low) && !/^m[iy]/.test(w)) return null;   // or a macroaneurysm
  if (/^keratiti/.test(top.low) && /o/.test(w.slice(3))) return null;   // "keratotis" may be a keratosis
  if (/^detach/.test(top.low) && !/^d/.test(w)) return null;   // "retachment" = reattachment, the opposite
  if ((/^no/.test(w) && !/^no/.test(top.low)) || (/no$/.test(w) && !/no$/.test(top.low))) return null;
  if (/o[dun]$|[aeiou]s$/.test(w) && !/[aeiou]s$|on$/.test(top.low)) return null;   // "maculos" = macula OS
  if (/o$|o[aeiou]*s+e?$|us$/.test(w) && !/[oui]s$/.test(top.low)) return null;   // "corneos", "corneose" = cornea OS, not corneas; "peripherio, D-flat" = periphery OD
  if ((/otomy$/.test(top.low) && /e[ck]?t[oa]m/.test(w)) || (/ectomy$/.test(top.low) && /o[ck]?t[oa]m/.test(w))) return null;   // "iridetomy": -otomy or -ectomy
  if (/^inferior/.test(top.low) && !/^i[nmf]/.test(w)) return null;   // "enferior": or anterior
  for (const x of ALL) if (x.low.length > 4 && w.startsWith(x.low) && WORDS.has(w.slice(x.low.length))) return null;   // "retinahole": two words
  const drug = nearestDrug(key); return drug && (drug.score + 1 - edits(w, lower(drug.name)) / Math.max(w.length, drug.name.length)) / 2 > best - LEAD ? null : top.name;
}

// Real words in the wrong place: [phrase, the part of it that was misheard, the right one]. Each only where the phrase says nothing else.
const EYES = "(?: (?:in )?(?:the )?(?:both eyes|(?:right|left) eye|O[DSU]\\b))";
// "conjunctiva is quite" may go on ("quite injected"), also after a pause: only when the next structure follows.
const NEXT = `(?=${EYES}?[.,;] (?:the )?(?:cornea|anterior|chamber|iris|lens|pupils?|macula|vitreous)\\b)`;
const PHRASES: [RegExp, string, string][] = [
  [`\\bcorny(?= (?:is |are )?clear\\b)`, "corny", "cornea"], [`\\bconjunctiva (?:is |are )?quite${NEXT}`, "quite", "quiet"], [`\\bdeep and quite${NEXT}`, "quite", "quiet"], [`(?<=(?:^|[.,;] )(?:the )?macula (?:is )?)flap(?=${EYES}?(?:[.,;]|$))`, "flap", "flat"],
  [`\\b(?:retinal|horseshoe) tier\\b`, "tier", "tear"], [`\\binterior (?:chamber|uveitis)\\b`, "interior", "anterior"], [`\\bartic nerves?\\b`, "artic", "optic"], [`\\bheart exudates(?! on)\\b`, "heart", "hard"],
  [`\\bconjunctive a(?= (?:is )?(?:clear|quiet|white|normal|trace)\\b)`, "conjunctive a", "conjunctiva"],
].map(([re, heard, right]) => [new RegExp(re, "gi"), heard, right]);

const SURGERY = /\b(?:holes?|peel\w*|graft\w*|invert\w*|ILM|vitrectomy|surgery)\b/i;   // where a macular flap is a real one
const EXAM = /\b(?:vitreous|periphery|vessels|discs?|nerves?|retina|lens|cornea|chamber|iris)\b/i;
const TESTS = /^(?:['’]?s)? (?:tests?|grids?|strips?|testing|scores?)\b/i;
export const SHE = /^ (?:is here|says|said|comes|came|has (?:been|had)|presents|returns|reports|states|denies|complains|lives|works|takes)\b/;
export type Fix = { start: number; end: number; heard: string; name: string };
/** The places in `text` where an eye word was misheard and only one can be meant. */
export function eyeWords(text: string): Fix[] {
  const out: Fix[] = [], big = (heard: string, name: string) => (/^[A-Z]/.test(heard) ? name[0].toUpperCase() + name.slice(1) : name);
  const add = (start: number, heard: string, name: string) => out.push({ start, end: start + heard.length, heard, name: big(heard, name) });
  for (const [re, part, right] of PHRASES) for (const m of text.matchAll(re)) if (!NAMED.test(text.slice(Math.max(0, m.index - 60), m.index)) && !(right === "flat" && (SURGERY.test(text) || !EXAM.test(text)))) { const i = m.index + lower(m[0]).lastIndexOf(part); add(i, text.slice(i, i + part.length), right); }
  for (const m of text.matchAll(/(?<![\w'’])[A-Za-z][a-z]{4,}(?![\w'’])/g)) {
    const ahead = text.slice(Math.max(0, m.index - 60), m.index), after = text.slice(m.index + m[0].length).slice(0, 60), name = eyeWord(m[0]);
    if (!name || out.some((o) => o.start <= m.index && m.index < o.end) || NAMED.test(ahead)) continue;
    if (/^[A-Z]/.test(m[0]) && !/(?:^|[.?!:\]]\s*)$/.test(ahead) && !/^[A-Z]/.test(name)) continue;   // a capital inside a sentence: the engine took it for a name
    if (/^[A-Z]/.test(name) ? !TESTS.test(after) : /^[A-Z]/.test(m[0]) && SHE.test(after)) continue;   // "Edelma is here", "John Schurmer"
    // a word that belongs to another place: a red conjunctiva is no blood in the chamber, "enterior rectus" may be the inferior one
    if ((name.toLowerCase() === "hyphema" && /conjunctiv\w*\W+$/i.test(ahead)) || (/^inferior/i.test(name) && /^ chamber/.test(after)) || (/^e/i.test(m[0]) && name === "anterior" && !/^ (?:chamber|segment|uveitis)/.test(after))) continue;
    if ((BEFORE.test(ahead) || AFTER.test(after)) && (nearestDrug(sound(m[0]))?.score ?? 0) > 0.62) continue;   // where a drug is spoken of: names.ts asks
    add(m.index, m[0], name);
  }
  return out.sort((a, b) => a.start - b.start);
}
