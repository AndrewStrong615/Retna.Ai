// Dictated words that are no words ("earthermice and ointment"): one quiet line names them (components/Heard.tsx). It changes nothing and holds nothing up; a wrong word that
// is a real word is not found, so no line is no promise. In doubt a word is NOT named: a line that names correct words is soon read by nobody.
// The list (275,000 English words, npm an-array-of-english-words, MIT) is 3 MB and comes with the first use of the microphone, never with a page. Checks: e2e/speech_unit.mjs.
import { EYE, KNOWN, SHE } from "./eyewords.ts";
import { alike, edits, NAMED, nearestDrug, PARTS, sound } from "./names.ts";
import { WORDS } from "./words.ts";

// Real words the English list does not have: eye terms, names in medicine, clinic words. A correct word that was named belongs in here.
const TERMS = `
  aberrometry ablepharon acanthamebiasis acanthamebic acanthamoeba acetylcysteine aciol acuvue adaptometry addison adie aetna afib african ahmed airbag airbags airpods ajcc
  albipunctate alcon aldi allen allergan allergically alport alstrom alzheimer ambiodisk amblyogenic amblyoscope amelanotic american aminoglycoside amniograft angioid
  anophthalmic anophthalmos anticoagulated anticoagulation antiphospholipid antiplatelet approx argos argyrosis arlt arterior arteritic asian aspart auth autodrop
  autofluorescence autorefract autorefraction autorefractor avellino axenfeld baerveldt bagolini balint bardet barrett bartonella bausch bcva behcet bergmeister bernard biedl
  bielschowsky bilat bimedial biometrist biomicroscope biomicroscopic biomicroscopy biosimilar bipap birectus bitemporal bitot bjerrum blebitis blepharoconjunctivitis
  blepharokeratoconjunctivitis blepharophimosis blepharoptosis blephex bluetooth boxcarring brao bruch brunescence brunescens brushfield brvo bulbi busacca cadasil calcerous
  california canaliculotomy candlewax cantholysis canthoplasty canthotomy capsulorrhexis capsulotomised cardiff cardioembolic caucasian cecocentral centrocecal cerebri
  cevimeline chalcosis charles checkbox chemotic chicago chikungunya choriocapillaris choriocapillaritis choriocapillary chorioretinopathies choristoma choroidopathies
  chrysotherapy churg cigna circumferentially clarus cloquet cogan comitant commotio comorbidities comorbidity complicata conjunctivalization conjunctivalized
  conjunctivomullerectomy cont contagiosum copd corectopia cornelia corneoscleral corvis costco costcos covid coxsackievirus cpap crao crawford cribrosa crohn crouzon crvo cryo
  cryopexy cryptophthalmos csme culbertsoni cushing cutibacterium cyclitis cycloablation cyclocryotherapy cyclomydril cyclopenalization cyclophoria cycloplege cyclorefraction
  cyclotropia dacryocystocele dacryocystorhinostomy dacryolith dacryopericystitis dacryops dalk dallas danlos davis decentration degludec dellen demodex dept dermanyssus
  dermolipoma descemet descemetocele descemetorhexis descemets detemir deutan dexcom dmek doordash doppler dorc downbeating downgaze downregulators drance dsaek duane dubium
  duction dupuytren dyschromatopsia dyscoria dyslipidemia dysphotopsia dyspigmentation dysport eaton ebola ehlers eidon elasticum elastometry electroepilation email emoji
  endocyclophotocoagulation endokeratoplasty endolaser endotamponade endothelialitis epiblepharon epibulbar epicanthal episclera epithelialisation epitheliopathies erythematosus
  etdrs european evoxac excyclotorsion exocyclotorsion exophthalmometer exophthalmometry extrafoveally eyedrop eyeline eyemed fabry faden farnsworth fibroplasia fick fingerstick
  fitbit fleischer florida fluorophotometry fluoroquinolone folliculorum foveation freq frisen frontalis frontotemporal fruste fugax fundoscopic fundoscopy funduscopic
  funduscopy gallinae gastroparesis genentech gerd glargine glaukomflecken glycated goldenhar goldmann gonio goniolens gonorrhoeae goosebumps govt granulomatosis gtts guillain
  gunn gvhd haab haemophilus halloween hamartoma hangback harada hashimoto headedness heerfordt heidelberg hemangioblastoma hemangiomatosis hematocornea hemi hemicentral
  hemifacial hemifield hemiparesis hemiretinal hemophilus hemophthalmos herick hermansky herpesviral hertel heterochromia heterochromic heterophoria heterotropia hidradenoma
  hidrocystoma hirschberg hispanic hodgkin hollenhorst homocystinuria hotv humana hutchinson hyalosis hydrocystoma hydrodelineation hydrodissection hydrophthalmos hydrus
  hyfrecation hyperautofluorescence hyperautofluorescent hyperfluorescence hyperfluorescent hyperkalemia hypermature hyperperfusion hyperphoria hyperreflectivity hypertelorism
  hypertrichosis hypertriglyceridemia hyphaema hypoautofluorescence hypoautofluorescent hypochlor hypoesthesia hypofluorescence hypofluorescent hyponatremia hypoperfusion
  hypophoria hypopigmentation hypopigmented hyporeflective hypotonous hypotrichosis hypovitaminosis icare iheezo illinois imbert incisional incomitant incyclotorsion indian
  inferonasal inferonasally inferotemporally inflammadry instacart intacs intracamerally intraepithelial intralesional intraoperative intraoperatively intravitreally iolmaster
  ipad iphone iridocorneal iridodialysis iridodonesis iridoschisis iridotrabecular irvine ishihara isocoric isoreflective istent italian japanese joubert juxtafoveal
  juxtafoveally juxtapapillary kahook kaposi kayser kearns keith kennedy keratoacanthoma keratoglobus keratograph keratolimbal keratomalacia keratometric keratomileusis
  keratoprosthesis keratoscope khodadoust klinefelter kmax knobloch koeppe korean koyanagi krimsky kroger krukenberg kyrieleis lancaster lasek lasik latan leber lenscrafters
  lensometer lensometry lenstar leucocoria leukocoria libre limbally limbar limbectomy lipiflow lipiscan lipofuscin liponyssoides lisch lispro lissamine logmar lomb longstanding
  lyft lymphangioma macroaneurysm macrocornea macrophthalmos maculopathies maculoschisis maculotoxicity maddox malpositioned malyugin marcus marfan marsupialization
  medicamentosa medpor medrol medtronic meesmann megalocornea meibography meibomitis meibum meijer melanocytic melanocytoma melanocytomas meniere merkel mesopic mexican
  microaneurysmal microblading microcornea microcyst microcystoid microembolism microhyphema microperimetry microphakia microphthalmic micropulse micropulsed microsporidia
  microsporidial microtropia microvasculopathy midperipheral midperipherally midperiphery migrainosus millijoule misc mittendorf mobius moebius mofetil mohs molteno monkeypox
  monocryl monofixation monofocal mooren moraxella morgagnian mpox mucocele multidose munsell munson mychart mydfrin myectomy myokymia myotomy nasolacrimally neonatorum
  neovascularisation neovascularized netflix neuroimaging neuromyelitis neuroophthalmologist neuroophthalmology neuroprotective neuroretinal newcastle nightlight nile nocardia
  nodosa nonadherence nonadherent nonadhering nonclearing noncomitancies noncystic nongranulomatous nonhealing nonischemic nonoccludable nonpatent nonperfused nonperfusion
  nonrhegmatogenous nonstaining noonan normochromic norrie novartis npdr nsaid occludable oculoplastic offsite onabotulinumtoxin online onsite ophthalmoparesis ophthalmopathy
  ophthalmoplegic optica optociliary optomap optotype orbitopathy orbscan orig orthok orthokeratology orthophoria orthophoric oscillopsia osco osteopenia overfiltering
  overfiltration overminused overplussed overrefract overrefraction pacg pachy pachychoroid pachymetric paget panretinopathy panuveitis papilloedema papillophlebitis paracentral
  paracentrally parafoveally paramacular paratrachoma paremyd parinaud parkinson pavingstone pearle pentacam periarterial perifoveally perilesional perilimbal perimacular
  perimetrist perioral periph periphlebitis perivasculitis perivenous periventricular perrla pfeiffer phaco phacoantigenic phacodonesis phacoemulsified pharyngoconjunctivitis
  phlyctenular phlyctenulosis phoria photobiomodulation photokeratitis phototherapeutic pickleball pingueculitis pinholed placido plana planitis plano pneumotonometry poag
  polyangiitis polyarthritis polycoria polymyalgia polypoidal polysomnography polysulfate popup portuguese posner postinflammatory postprocedural preauth preauthorization
  preauthorized prehypertension preproliferative preseptal preserflo prokera prolene propionibacterium proptotic protan proxymetacaine pseudocyst pseudodendrite pseudomembranous
  pseudopapilledema pseudophacodonesis pseudopterygium pseudoptosis pseudostrabismus pseudotumor publix pudlak punctoplasty pupilloplasty purtscher quadrantanopia
  quadrantanopsia quadrantic quantiferon radiculopathy radiosurgery ramsay randot raynaud rebled rebleed rebleeding recklinghausen redetached redetachment reepithelialized
  refsum regeneron reperfused reperfusion resp retinochoroiditis retinocytoma retinotoxicity retreatment retrocorneal retrolenticular rhegmatogenous rheumatica rieger rittler
  rizzuti robertson rollator romberg roth rubeosis rubeotic russian safeway salagen salus salzmann sampaolesi sanguineus sarcoidal sayre scheie scheimpflug schlossman schnyder
  schwalbe schwannoma schwannomatosis scintillans sciol sclerally sclerotenonitis screenwriting semiscleral senilis serms seroma serrata serratia sezary shafer sicca sightread
  simultanagnosia situ slideshow slitlamp smartwatch snellen snowbanking soemmering soemmerring solumedrol sonophobia spaeth spanish specsavers spectralis spherocylinder
  spherocylindrical spherophakia spondyloarthropathy staehli standalone stargardt stepdad stepdaughter stepmom stepson stereofly strauss stromectomy sturge subchoroidal
  subconjunctivally subfoveally subhyaloid subhyaloidal sublaminar subluxed submacular subretinally subtenon sudoku sulfamethoxazole superbill superonasal superonasally
  superotemporally supranuclear susac synechial synechialysis synechiolysis syneretic synoptophore syringoma takayasu tapetoretinal tarsectomy tarsoconjunctival tarsoplasty
  tarsorrhaphy tearfilm technicolor tecovirimat telecanthus teleophthalmology teleretinal tenectomy tenonitis tensilon terrien terson thrombectomy thygeson thyrotoxic tiktok
  titmus tolosa tomographer topcon toremifene touchscreen tourette toxo trab trabectome trachomatis translaminar transscleral transsphenoidal trantas tricare trichiatic tritan
  tritanomaly trombiculosis tropia tubulo tyndall uber ultrawidefield undercorrect undercorrected undercorrection underminused unitedhealth unitedhealthcare unoperated untaped
  upbeating uveae uveitides uveoparotid valsalva vanc vaped vapes vaping vasculitic vasculopathic vasculopathy vegf ventriculoperitoneal versa verticillata vicryl
  videokeratography vietnamese viscocanalostomy viscodilation visionworks vitelliruptive vitreal vitrector vitreo vitreofoveal vitreopapillary vivity vogt vossius waardenburg
  wagener wagner waldenstrom walgreen walgreens walmart warburg wegener wessely whipple widefield wifi wilson xanthelasma youtube zeiss zika zoledronic zonulopathy zonulysis
  zygomaticomaxillary`.trim().split(/\s+/);
export const loadWords = async () => new Set<string>([...(await import("an-array-of-english-words/index.json", { with: { type: "json" } })).default, ...TERMS, ...WORDS, ...KNOWN, ...PARTS]);

const FAMILY = /\b(?:daughter|son|wife|husband|mother|father|sister|brother|friend|partner|caregiver|named)\s+$/i;
const AGED = /^,? (?:is )?(?:an? )?\d+[ -]?(?:year|yo\b|y\/o)/, PERSON = /^(?: (?:is|was|has|had|needs|called|wants|asked)\b|, \d)/;
const PREFIX = /^(?:non|pre|post|re|un|sub|supra|peri|para|intra|extra|hyper|hypo|micro|macro|pseudo|mid|over|under|infero|supero)(?=[a-z]{5})/;
const EYES = EYE.map((x) => ({ low: x.toLowerCase(), key: sound(x) }));
/** Does it sound like an eye word or a drug (half by sound, half by letters)? "Horifery" does, 9 of 10 family names do not. */
const eyeLike = (w: string) => { const key = sound(w), drug = nearestDrug(key), near = (low: string, like: number) => (like + 1 - edits(w, low) / Math.max(w.length, low.length)) / 2 >= 0.65;
  return EYES.some((x) => near(x.low, alike(key, x.key))) || (!!drug && near(drug.name.toLowerCase(), drug.score)); };
export type Unknown = { word: string; start: number };
/** The places in `text` with a word that is in no list. */
export function unknown(text: string, list: Set<string>): Unknown[] {
  const has = (w: string) => list.has(w) || (w.endsWith("s") && list.has(w.slice(0, -1))), out: Unknown[] = [];
  for (const m of text.matchAll(/(?<![\w'’])[A-Za-z]+(?=(?:['’][a-z]*)?(?![\w'’]))/g)) {
    const word = m[0], w = word.toLowerCase(), ahead = text.slice(Math.max(0, m.index - 60), m.index);
    if (w.length < 4 || /.[A-Z]/.test(word) || has(w)) continue;
    const eye = eyeLike(w); if (!eye && has(w.replace(PREFIX, ""))) continue;   // "nonperfused", but not "subretinol"
    // a name of a person or a place: after "Dr." or "her daughter", before "says" or an age, or a capital inside a sentence or before "is", if it sounds like no eye word and no drug
    const after = text.slice(m.index + word.length);
    if (/^[A-Z]/.test(word) && (NAMED.test(ahead) || FAMILY.test(ahead) || SHE.test(after) || AGED.test(after) || (!eye && (PERSON.test(after) || !/(?:^|[.?!:\]]\s*)$/.test(ahead))))) continue;
    out.push({ word, start: m.index });
  }
  return out;
}
