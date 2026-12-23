// Real words, names and medical terms that are written nearly like an eye word of lib/speech/eyewords.ts: never written over ("corners", "Carney", "retinol", "attachment").
// How it was made: every word of three dictionaries (370,000: general English, medical terms, people's names) went through eyeWord(); these are the ones it would have changed.
// So after a change of its word lists or limits run e2e/speech_near.mjs again and add what it prints. Left out on purpose: words nobody dictates in an eye clinic, but which
// the speech engine writes for one ("conjunctive", "corneous", "scler").
export const NEAR = `
ambiopia glycoma ambler amblyaphia amblyope amblyopy ampler amster anisometric anisometrope anisometropic antimetropia artis assessments attachment bacula basification
blepharitic blepharitides blepharotomies camber capsella capsul capsula capsulae capsulare capsulary capsuled capsulotome capsure carnal carneae carneal carnell
carneous carnes carnets carney carneys carnies carotic carticel cataphract cataracta celation cellarette cernes cestoids chalazions chamfer champer champier
charnel charney chelation cheloidal cherney chordal choroideae churidar citreous clamber clumber coalition cogeneration colation collarets collation colloidal
comber conductivities conjunctional conjunctivae conjunctively conjunctivi conjunctivites conjunctivitides conjunctural conjuncture coreas corinna cormel
corneae cornel cornell cornels corners cornet cornets cornetts corneus corni corniel cornish cornmeal corno corns cornu cornua cornual cornus cornwall cornwell
corny corona coronas coronia correas corticale cortico cortisol corunna critical crumber culation cumber cupular curney cystid cystoids cytoid debauchment
debouchment degeneracies degeneracy degenerating degeneratio degenerations dermatopathy dermatophiliasis dermatophilosis dermatozoiasis detachments detainment
dreesen dressen driessen drisheen drucken druse ellipsin ellipsoids endothecial endothecium endothermal enterer epithalamium epitheliums epithermal excaudate
excitative expeditive exudativa exudes exuviates favel fortical foveae gamber gasification generation geratic glucohemia gonioscope gonioscopic guttat guttate
guttatim gyroidal haemorrhage haemorrhages hemangiectasia hemocoagulation horseshit horseshoed horseshoer hyphemia hypopyons inferiae inferiority inferiors
infero inferrer interior intravital iridis iritic irtish jamber karnes keratogenous kernel kernes kimber koniscope lagophthalmic latticed macaulay macauley
mackle macle maculae macule makela maquila masula mattice mccullar meibom metrectomy mikula mucification nazification nucleal nucleare nucleolar nystagmic
oculopathy ophthalmics opsonification ortis ossification oxidate oxidates oxidative pachymeter pachymeters pacificating pacification pacifications palification
panchal panification panretin pectate peripherad peripherals peripheric peripherical peripteral periptery pesterer photocoagulations photocoagulator picometre
pingueculae plerophory poepols porphyry posteriad postering posteriors postero posturer potification precipitances precipitancies precipitantness precipitants
precipitate precipitated precipitately precipitateness precipitating precipitations precipitative precipitator precipitators precipitins precipitous prerenal
pseudoexfoliative pterygia pterygial pterygii pterygiums pubocapsular pubocapsulare pugils punctata punctated punctual punctuate punctuated purification
reattachment regeneration regenerations reginal retial retinol retinula retinyl rhinopathy rites rotis scalera schemer scherrer schliere schomer schommer
schumer schwimmer sclerae sclere sclero sclerosed scleroses sclerosing sclerosus soritical specification squirmer squirmier staphylo staphyloedema staphylohemia
staphylotome staphylotomy subpapular subrational subregional subscapular superaurale superber supercar superiority superiors supero synaereses synaeresis
syndereses synderesis synereses synneurosis synocha syntereses synteresis syphiloma tachometry tachymetry telangiectasiae teratic trichiases trichiniases
trichiniasis trichinises trichinoses trichinosis trichitis trichonosis trichoses trichosis trichuriases trichuriasis trochuses uritis uveitic vassails vassals
versals vessails vessel vestals visuals vortical wessels writes zaratites zornes
`.trim().split(/\s+/);
