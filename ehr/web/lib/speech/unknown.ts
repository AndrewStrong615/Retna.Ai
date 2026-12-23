// Dictated words that are no words ("earthermice and ointment"): one quiet line names them (components/Heard.tsx). It changes nothing and holds nothing up; a wrong word that
// is a real word is not found, so no line is no promise. In doubt a word is NOT named: a line that names correct words is soon read by nobody.
// The list (275,000 English words, npm an-array-of-english-words, MIT) is 3 MB and comes with the first use of the microphone, never with a page. Checks: e2e/speech_unit.mjs.
import { EYE, KNOWN, SHE } from "./eyewords.ts";
import { alike, edits, NAMED, nearestDrug, PARTS, sound } from "./names.ts";
import { WORDS } from "./words.ts";

// Real words the English list does not have: eye terms, names in medicine, clinic words. A correct word that was named belongs in here.
const TERMS = `
  aberrometry ablepharon acanthamebiasis acanthamebic acanthamoeba aciol adie aetna african ahmed airbag airbags ajcc albipunctate alcon allen allergan allergically alzheimer
  amblyogenic amelanotic american aminoglycoside angioid anophthalmic anophthalmos anticoagulated anticoagulation antiplatelet approx argyrosis arlt arterior arteritic asian
  autofluorescence autorefract autorefraction autorefractor avellino axenfeld baerveldt bagolini bausch bcva behcet bergmeister bernard bielschowsky bilat bimedial biomicroscope
  biomicroscopic biomicroscopy biosimilar birectus bitemporal bitot bjerrum blebitis blepharoconjunctivitis blepharophimosis blepharoptosis blephex boxcarring brao bruch
  brunescence brunescens brushfield brvo bulbi busacca calcerous california candlewax cantholysis canthoplasty canthotomy capsulorrhexis cardioembolic caucasian cecocentral
  centrocecal cerebri chalcosis charles checkbox chemotic chicago choriocapillaris choriocapillaritis choriocapillary choristoma chrysotherapy cigna cloquet cogan comitant
  commotio comorbidities comorbidity complicata cont contagiosum corectopia costco covid coxsackievirus crao cribrosa crohn crvo cryo cryopexy cryptophthalmos culbertsoni
  cyclitis cycloablation cyclocryotherapy cyclopenalization cyclophoria cycloplege cyclotropia dacryocystocele dacryocystorhinostomy dacryolith dacryopericystitis dacryops dalk
  dallas decentration dellen demodex dept dermanyssus dermolipoma descemet descemetocele deutan dmek doppler downregulators drance dsaek duane dubium duction dyschromatopsia
  dyscoria dyspigmentation dysport elasticum electroepilation email emoji endokeratoplasty endolaser endotamponade endothelialitis epiblepharon epicanthal epitheliopathies
  erythematosus european excyclotorsion exocyclotorsion exophthalmometer exophthalmometry eyedrop farnsworth fibroplasia fick fleischer florida fluorophotometry fluoroquinolone
  folliculorum foveation freq frisen frontalis fruste fugax gallinae genentech glaukomflecken glycated goldmann gonio goniolens goosebumps govt granulomatosis gtts gunn gvhd
  haab halloween hamartoma harada headedness heerfordt heidelberg hemangioblastoma hematocornea hemicentral hemifacial hemifield hemiretinal hemophthalmos herick herpesviral
  hertel heterochromia heterochromic heterophoria heterotropia hidradenoma hidrocystoma hirschberg hispanic hollenhorst humana hutchinson hyalosis hydrocystoma hydrodissection
  hydrophthalmos hydrus hyfrecation hyperautofluorescence hyperautofluorescent hyperfluorescence hyperfluorescent hypermature hyperperfusion hyperphoria hyperreflectivity
  hypertelorism hypertrichosis hypoautofluorescence hypoautofluorescent hypochlor hypoesthesia hypofluorescence hypofluorescent hypoperfusion hypophoria hypopigmentation
  hypopigmented hyporeflective hypotonous hypotrichosis hypovitaminosis icare illinois imbert incisional incomitant incyclotorsion indian inferonasal inferonasally
  inferotemporally inflammadry intacs intraepithelial intralesional intraoperative iolmaster ipad iphone iridocorneal iridodialysis iridodonesis iridoschisis iridotrabecular
  irvine ishihara isoreflective istent italian japanese juxtafoveal juxtapapillary kaposi kayser kearns keith kennedy keratoacanthoma keratoglobus keratograph keratomalacia
  keratometric keratomileusis keratoprosthesis khodadoust koeppe korean koyanagi krimsky kroger krukenberg kyrieleis lancaster lasek lasik latan leber lensometer lensometry
  lenstar leucocoria leukocoria limbally limbar lipiflow lipofuscin liponyssoides lisch lissamine lomb longstanding lymphangioma macroaneurysm macrocornea macrophthalmos
  maculopathies maculotoxicity maddox malpositioned malyugin marcus marfan medicamentosa medrol medtronic meesmann megalocornea meibography meibomitis meibum melanocytic
  melanocytoma merkel mexican microaneurysmal microblading microcornea microcyst microcystoid microembolism microhyphema microphakia microphthalmic micropulse micropulsed
  microtropia microvasculopathy midperipheral midperiphery migrainosus misc mittendorf mobius moebius mohs molteno monocryl monofixation monofocal mooren morgagnian mucocele
  munsell munson myokymia neonatorum neovascularized neuroimaging neuroophthalmologist neuroophthalmology neuroprotective neuroretinal newcastle nightlight nodosa nonadherence
  nonadherent nonadhering nonclearing noncomitancies noncystic nongranulomatous nonhealing nonischemic nonoccludable nonpatent nonperfused nonperfusion nonrhegmatogenous
  nonstaining novartis npdr nsaid occludable oculoplastic offsite online onsite ophthalmoparesis ophthalmopathy ophthalmoplegic optociliary optomap orbitopathy orbscan orig
  orthokeratology orthophoria orthophoric oscillopsia overfiltering overfiltration overminused overrefract overrefraction pachy pachymetric panuveitis papillophlebitis
  paracentral paracentrally paramacular paratrachoma parinaud parkinson pavingstone pentacam periarterial perilesional perilimbal perioral periph periphlebitis perivasculitis
  perivenous perrla phaco phacoantigenic phacodonesis phacoemulsified pharyngoconjunctivitis phlyctenular phlyctenulosis phoria photokeratitis phototherapeutic pingueculitis
  plana planitis plano pneumotonometry polyangiitis polyarthritis polycoria polymyalgia polypoidal popup portuguese posner postinflammatory postprocedural prehypertension
  preproliferative preseptal preserflo prokera prolene proptotic protan pseudocyst pseudodendrite pseudomembranous pseudopapilledema pseudophacodonesis pseudopterygium
  pseudoptosis pseudostrabismus pseudotumor publix punctoplasty purtscher quadrantanopia quadrantanopsia radiosurgery randot rebled rebleed rebleeding recklinghausen redetached
  redetachment reepithelialized regeneron reperfused reperfusion resp retinochoroiditis retinotoxicity retreatment retrocorneal retrolenticular rhegmatogenous rheumatica rieger
  rittler rizzuti robertson roth rubeosis rubeotic russian safeway salus salzmann sampaolesi sanguineus sarcoidal sayre scheie schlossman schnyder schwalbe schwannoma
  schwannomatosis scintillans sciol sclerally sclerotenonitis screenwriting senilis serms seroma serrata shafer sicca sightread simultanagnosia situ slideshow slitlamp
  smartwatch snellen snowbanking soemmering soemmerring solumedrol sonophobia spaeth spanish spectralis spherophakia spondyloarthropathy staehli standalone stargardt stepdad
  stepdaughter stepmom stepson sturge subchoroidal subhyaloid subhyaloidal sublaminar subluxed submacular subtenon superonasal superonasally superotemporally supranuclear
  synechial synechialysis synechiolysis syneretic syringoma tapetoretinal tarsoconjunctival tarsorrhaphy tearfilm technicolor telecanthus teleophthalmology tenonitis terrien
  terson thygeson thyrotoxic titmus tolosa tomographer topcon toremifene touchscreen toxo trab trabectome translaminar trantas tricare trichiatic tritan tritanomaly
  trombiculosis tropia tubulo tyndall undercorrected undercorrection underminused unitedhealthcare unoperated untaped uveae uveitides uveoparotid valsalva vanc vasculitic
  vasculopathic vasculopathy vegf versa verticillata vicryl vietnamese viscocanalostomy vitreal vitrector vitreo vitreofoveal vitreopapillary vogt vossius wagener walgreens
  walmart wegener wessely xanthelasma zeiss zonulopathy zonulysis`.trim().split(/\s+/);
export const loadWords = async () => new Set<string>([...(await import("an-array-of-english-words/index.json", { with: { type: "json" } })).default, ...TERMS, ...WORDS, ...KNOWN, ...PARTS]);

const FAMILY = /\b(?:daughter|son|wife|husband|mother|father|sister|brother|friend|partner|caregiver|named)\s+$/i;
const PREFIX = /^(?:non|pre|post|re|un|sub|supra|peri|para|intra|extra|hyper|hypo|micro|macro|pseudo|mid|over|under|infero|supero)(?=[a-z]{5})/;
const EYES = EYE.map((x) => ({ low: x.toLowerCase(), key: sound(x) }));
/** Does it sound like an eye word or a drug (half by sound, half by letters)? "Horifery" does, 9 of 10 family names do not. */
const eyeLike = (w: string) => { const key = sound(w), drug = nearestDrug(key), near = (low: string, like: number) => (like + 1 - edits(w, low) / Math.max(w.length, low.length)) / 2 >= 0.65;
  return EYES.some((x) => near(x.low, alike(key, x.key))) || (!!drug && near(drug.name.toLowerCase(), drug.score)); };
export type Unknown = { word: string; start: number };
/** The words of `text` that are in no list, each once. */
export function unknown(text: string, list: Set<string>): Unknown[] {
  const has = (w: string) => list.has(w) || (w.endsWith("s") && list.has(w.slice(0, -1))), out: Unknown[] = [];
  for (const m of text.matchAll(/(?<![\w'’])[A-Za-z]+(?=(?:['’][a-z]*)?(?![\w'’]))/g)) {
    const word = m[0], w = word.toLowerCase(), ahead = text.slice(Math.max(0, m.index - 60), m.index);
    if (w.length < 4 || /.[A-Z]/.test(word) || has(w) || has(w.replace(PREFIX, "")) || out.some((o) => o.word.toLowerCase() === w)) continue;
    // a name of a person or a place: after "Dr." or "her daughter", or a capital inside a sentence that sounds like no eye word and no drug
    if (NAMED.test(ahead) || (/^[A-Z]/.test(word) && (FAMILY.test(ahead) || SHE.test(text.slice(m.index + word.length)) || (!/(?:^|[.?!:\]]\s*)$/.test(ahead) && !eyeLike(w))))) continue;
    out.push({ word, start: m.index });
  }
  return out;
}
