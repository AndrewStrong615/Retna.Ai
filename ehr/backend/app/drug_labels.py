"""The drugs an eye clinic uses, and what their labels say about allergies and diseases. Data only: cds.py reads it.

Written on 2026-12-23 from drug labels (US prescribing information; another country's label only where the US one says nothing). NOT a
licensed drug database: a clinic that goes live must replace it with one. It holds a handful of drug pairs and one age (PAIRS, TWICE, AGES at the
end), and no doses or breast feeding.

DRUGS, one line per ingredient:  names | brands | allergy family | risk classes | in the bottle | label it was taken from
  names          the generic name first, then other spellings
  risk classes   what RISKS below refers to
  in the bottle  bak = benzalkonium chloride, thimerosal, sulfite (the usual product; NO_BAK holds the brands without it)
COMBINED: a brand with several ingredients. OTHER: lines of a plan with nothing to check (tears, vitamins, compresses).
"""

DRUGS = """
timolol, timolol maleate | timoptic, betimol, istalol, blocadren | beta blocker | beta blocker, lung | bak | Timoptic
levobunolol | betagan, akbeta | beta blocker | beta blocker, lung | bak, sulfite | Betagan
carteolol | ocupress | beta blocker | beta blocker, lung | bak | Ocupress
metipranolol | optipranolol | beta blocker | beta blocker, lung | bak | OptiPranolol
betaxolol | betoptic | beta blocker | beta blocker, betaxolol | bak | Betoptic S
metoprolol | lopressor, toprol | beta blocker | | | metoprolol
atenolol | tenormin | beta blocker | | | atenolol
propranolol | inderal | beta blocker | | | propranolol
carvedilol | coreg | beta blocker | | | carvedilol
bisoprolol | zebeta | beta blocker | | | bisoprolol
nadolol | corgard | beta blocker | | | nadolol
latanoprost | xalatan, xelpros, iyuzeh | latanoprost | prostaglandin, latanoprost | bak | Xalatan
latanoprostene, latanoprostene bunod | vyzulta | latanoprost | prostaglandin | bak | Vyzulta
bimatoprost | lumigan, latisse, durysta | | prostaglandin | bak | Lumigan
travoprost | travatan, idose | | prostaglandin | bak | Travatan Z
tafluprost | zioptan | | prostaglandin | | Zioptan
omidenepag | omlonti | | | bak | Omlonti
brimonidine | alphagan, lumify | | | bak | Alphagan P
apraclonidine | iopidine | clonidine | | bak | Iopidine
clonidine | catapres | clonidine | | | Iopidine
dorzolamide | trusopt | sulfa | carbonic drops | bak | Trusopt
brinzolamide | azopt | sulfa | carbonic drops | bak | Azopt
acetazolamide | diamox | sulfa | carbonic tablets | | acetazolamide tablets
methazolamide | neptazane | sulfa | carbonic tablets | | methazolamide tablets
netarsudil | rhopressa | | | bak | Rhopressa
pilocarpine | isopto carpine, pilopine, vuity, qlosi | | miotic | bak | Isopto Carpine
echothiophate | phospholine | | miotic, phospholine | | Phospholine Iodide
aceclidine | vizz | | miotic | | Vizz
prednisolone, pred, prednisolone acetate, prednisolone phosphate | pred forte, predforte, pred mild, omnipred, econopred, inflamase | corticosteroid | steroid drops | bak, sulfite | Pred Forte
dexamethasone, dexameth, dex | maxidex, decadron, dextenza, dexycu | corticosteroid | steroid drops | bak | Maxidex
dexamethasone implant, dexamethasone intravitreal implant, dexamethasone 0 7 mg implant, dexamethasone 0 7 mg intravitreal implant, dexamethasone intravitreal, intravitreal dexamethasone, dex implant | ozurdex | corticosteroid | into the eye, implant, ozurdex | | Ozurdex
difluprednate | durezol | corticosteroid | steroid drops | | Durezol
loteprednol | lotemax, alrex, inveltys, eysuvis | corticosteroid | steroid drops | bak | Lotemax
fluorometholone | fml, flarex | corticosteroid | steroid drops | bak | FML
rimexolone | vexol | corticosteroid | steroid drops | bak | Vexol
clobetasol | | corticosteroid | steroid drops | | clobetasol ophthalmic
prednisone | deltasone, rayos | corticosteroid | | | prednisone tablets
methylprednisolone | medrol, solu medrol, depo medrol | corticosteroid | | | Medrol
triamcinolone | kenalog, triesence, xipere, triamcinolone acetonide | corticosteroid | injected steroid | | Triesence
hydrocortisone, cortisone | cortef | corticosteroid | | | Cortef
budesonide | pulmicort, rhinocort | corticosteroid | | | budesonide
fluticasone | flonase, flovent | corticosteroid | | | fluticasone
mometasone | nasonex | corticosteroid | | | mometasone
fluocinolone, fluocinolone implant | iluvien, yutiq, retisert | corticosteroid | into the eye, implant | | Iluvien
moxifloxacin, moxi | vigamox, moxeza, avelox | fluoroquinolone | fluoroquinolone | | Vigamox
ofloxacin, oflox | ocuflox, floxin | fluoroquinolone | fluoroquinolone | bak | Ocuflox
ciprofloxacin, cipro | ciloxan | fluoroquinolone | fluoroquinolone | bak | Ciloxan
gatifloxacin | zymar, zymaxid | fluoroquinolone | fluoroquinolone | bak | Zymaxid
besifloxacin | besivance | fluoroquinolone | fluoroquinolone | bak | Besivance
levofloxacin | levaquin, quixin, iquix | fluoroquinolone | fluoroquinolone | bak | Quixin
tobramycin, tobra | tobrex | aminoglycoside | | bak | Tobrex
gentamicin, gentamycin, gent | garamycin, gentak, genoptic | aminoglycoside | | bak | gentamicin ophthalmic
neomycin | | aminoglycoside | | | Maxitrol
amikacin | | aminoglycoside | | | amikacin
streptomycin | | aminoglycoside | | | streptomycin
erythromycin, erythro | ilotycin, romycin | macrolide | | | erythromycin ophthalmic
azithromycin, azithro | azasite, zithromax, z pak, zpak, z pack | macrolide | | bak | AzaSite
clarithromycin | biaxin | macrolide | | | Biaxin
doxycycline, doxy | vibramycin, periostat, oracea, doryx, lymepak, vibra tabs | tetracycline | tetracycline | | doxycycline
minocycline, mino | minocin, solodyn | tetracycline | tetracycline | | minocycline
tetracycline, tcn | achromycin | tetracycline | tetracycline | | tetracycline
sulfacetamide, sulfacetamide sodium | bleph 10, bleph, sulamyd | sulfa | | bak | Bleph-10
sulfamethoxazole, smx, smz | | sulfa | sulfa tablets | | Bactrim
sulfadiazine | silvadene | sulfa | | | sulfadiazine
sulfasalazine | azulfidine | sulfa | | | Azulfidine
trimethoprim, tmp | | | | bak | Polytrim
polymyxin, polymyxin b | | | | | Polytrim
bacitracin | ak tracin | | | | bacitracin ophthalmic
gramicidin | | | | | Neosporin
chloramphenicol | chloroptic | | | | chloramphenicol
clindamycin | cleocin | | | | Cleocin
vancomycin, vanco | vancocin, vanc | | | | vancomycin
rifampin | rifadin | | | | rifampin
metronidazole | flagyl | | | | Flagyl
linezolid | zyvox | | | | Zyvox
lotilaner | xdemvy | | | | Xdemvy
ivermectin | stromectol | | | | Stromectol
penicillin, penicillin v, penicillin g, pen vk, pen v, pencilin, penicilin, pencillin | veetids, bicillin | penicillin | | | penicillin V
amoxicillin, amox | amoxil | penicillin | | | Amoxil
clavulanate, clavulanic acid | | | | | Augmentin
ampicillin | | penicillin | | | ampicillin
dicloxacillin | | penicillin | | | dicloxacillin
piperacillin | zosyn | penicillin | | | Zosyn
cephalexin, cefalexin | keflex | cephalosporin | | | Keflex
cefazolin | ancef, kefzol | cephalosporin | | | cefazolin
cefuroxime | ceftin, zinacef | cephalosporin | | | Ceftin
ceftriaxone | rocephin | cephalosporin | | | Rocephin
ceftazidime | fortaz, tazicef | cephalosporin | | | Fortaz
cefdinir | omnicef | cephalosporin | | | cefdinir
cefadroxil | duricef | cephalosporin | | | cefadroxil
cefpodoxime | vantin | cephalosporin | | | cefpodoxime
cefixime | suprax | cephalosporin | | | Suprax
acyclovir, aciclovir | zovirax, avaclyr, sitavig | acyclovir | antiviral tablets | | Zovirax
valacyclovir, valaciclovir | valtrex | acyclovir | antiviral tablets | | Valtrex
famciclovir | famvir | penciclovir | antiviral tablets | | Famvir
penciclovir | denavir | penciclovir | | | Denavir
ganciclovir | zirgan, cytovene | ganciclovir | | bak | Zirgan
foscarnet | foscavir | | | | Foscavir
valganciclovir | valcyte | ganciclovir | antiviral tablets, fetal harm | | Valcyte
trifluridine | viroptic | | | thimerosal | Viroptic
natamycin | natacyn | | | bak | Natacyn
voriconazole | vfend | | | | Vfend
fluconazole | diflucan | | | | Diflucan
amphotericin, amphotericin b | fungizone | | | | amphotericin B
ketorolac | acular, acuvail, toradol, sprix | nsaid | ketorolac tablets | bak | Acular
bromfenac | prolensa, bromsite, bromday, xibrom | nsaid | | bak, sulfite | Prolensa
nepafenac | nevanac, ilevro | nsaid | | bak | Ilevro
diclofenac | voltaren, cataflam | nsaid | | | Voltaren Ophthalmic
flurbiprofen | ocufen, ansaid | nsaid | | thimerosal | Ocufen
ibuprofen, ibuprophen | advil, motrin | nsaid | | | ibuprofen
naproxen | aleve, naprosyn, anaprox | nsaid | | | naproxen
indomethacin | indocin | nsaid | | | indomethacin
meloxicam | mobic | nsaid | | | meloxicam
celecoxib | celebrex | nsaid, sulfa | | | Celebrex
aspirin, acetylsalicylic acid, asa | ecotrin, bufferin, excedrin | nsaid | | | aspirin
acetaminophen, paracetamol | tylenol | | | | Tylenol
olopatadine | pataday, patanol, pazeo | | | bak | Pataday
ketotifen | zaditor, alaway | | | bak | Zaditor
azelastine | optivar | | | bak | Optivar
epinastine | elestat | | | bak | Elestat
bepotastine | bepreve | | | bak | Bepreve
alcaftadine | lastacaft | | | bak | Lastacaft
emedastine | emadine | | | bak | Emadine
cetirizine | zerviate, zyrtec | | | bak | Zerviate
cromolyn | crolom, opticrom | | | bak | cromolyn ophthalmic
nedocromil | alocril | | | bak | Alocril
lodoxamide | alomide | | | bak | Alomide
naphazoline | naphcon, clear eyes, opcon | | decongestant | bak | Naphcon-A
pheniramine | | | | | Naphcon-A
tetrahydrozoline | visine | | decongestant | bak | Visine
cyclosporine, ciclosporin, cyclosporin | restasis, cequa, verkazia, vevye, klarity c | | | | Restasis
lifitegrast | xiidra | | | | Xiidra
perfluorohexyloctane | miebo | | | | Miebo
varenicline | tyrvaya | | | | Tyrvaya
acoltremon | tryptyr | | | | Tryptyr
cenegermin | oxervate | | | | Oxervate
cysteamine | cystaran, cystadrops | | | bak | Cystaran
cyclopentolate | cyclogyl, akpentolate | | dilating | bak | Cyclogyl
atropine | isopto atropine | | dilating | bak | atropine ophthalmic
homatropine | isopto homatropine | | dilating | bak | homatropine ophthalmic
tropicamide | mydriacyl | | dilating | bak | Mydriacyl
scopolamine, hyoscine | isopto hyoscine | | dilating | bak | scopolamine ophthalmic
phenylephrine | mydfrin, neo synephrine, altafrin | | dilating | bak | phenylephrine ophthalmic
oxymetazoline | upneeq | | decongestant | | Upneeq
benoxinate | | ester anesthetic | | | Fluress
chloroprocaine | iheezo, clorotekal | ester anesthetic | | | Iheezo
proparacaine | alcaine, ophthetic | ester anesthetic | | bak | Alcaine
tetracaine | altacaine, tetravisc | ester anesthetic | | | tetracaine ophthalmic
benzocaine | | ester anesthetic | | | benzocaine
procaine | novocain, novocaine | ester anesthetic | | | Novocain
lidocaine | xylocaine, akten | amide anesthetic | | | Akten
bupivacaine | marcaine | amide anesthetic | | | Marcaine
mepivacaine | carbocaine | amide anesthetic | | | Carbocaine
fluorescein | ak fluor, fluorescite | | | | AK-Fluor
indocyanine, indocyanine green, icg | | iodide dye | | | indocyanine green
povidone iodine, povidone, iodine, iodides, pvp i, pvp iodine, pvi | betadine, beta dine, betadyne, betadene, iodone, ioban | iodine | | | Betadine Ophthalmic
aflibercept | eylea, eydenzelt, eyelea, elyea, eyela, eylia, eylya, eilea, pavblu, yesafili, opuviz, ahzantive, enzeevu | | into the eye, anti-vegf, not inflamed | | Eylea
ranibizumab | lucentis, byooviz, cimerli, susvimo | | into the eye, anti-vegf, inflamed with care | | Lucentis
bevacizumab | avastin, avistan, avastan, avasten, avastine, mvasi, zirabev, lytenava, bevacizumab vikg | | into the eye, anti-vegf, inflamed with care | | Avastin
faricimab | vabysmo, vabismo, vabysimo | | into the eye, anti-vegf, not inflamed | | Vabysmo
brolucizumab | beovu, beovue, beouvu | | into the eye, anti-vegf, not inflamed | | Beovu
pegcetacoplan | syfovre | | into the eye, not inflamed | | Syfovre
avacincaptad | izervay | | into the eye, not inflamed | | Izervay
verteporfin | visudyne | | | | Visudyne
teprotumumab | tepezza | | fetal harm | | Tepezza
methotrexate, mtx | trexall, rheumatrex, otrexup | | fetal harm, methotrexate | | methotrexate
mycophenolate, mycophenolic acid | cellcept, myfortic | | fetal harm | | CellCept
azathioprine | imuran | | fetal harm | | Imuran
adalimumab | humira | | | | Humira
infliximab | remicade | | | | Remicade
chloroquine | aralen | aminoquinoline | | | Aralen
hydroxychloroquine, hcq | plaquenil | aminoquinoline | | | Plaquenil
tacrolimus | protopic | | | | tacrolimus
chlorhexidine | | | | | chlorhexidine
polyhexamethylene, phmb | | | | | PHMB
propamidine | brolene | | | | Brolene
hydroxyamphetamine | | | | | Paremyd
phentolamine | ryzumvi | | | | Ryzumvi
diphenhydramine | benadryl | | | | Benadryl
loratadine | claritin | | | | Claritin
fexofenadine | allegra | | | | Allegra
hydroxyzine | atarax, vistaril | | | | hydroxyzine
diazepam | valium | | | | Valium
lorazepam | ativan | | | | Ativan
tramadol | ultram | | | | tramadol
oxycodone | percocet, roxicodone | | | | oxycodone
hydrocodone | vicodin, norco, lortab | | | | hydrocodone
codeine | | | | | codeine
mannitol | osmitrol | | | | Osmitrol
glycerin | | | | | glycerin
mitomycin | mitosol | | | | Mitosol
gabapentin | neurontin | | | | gabapentin
amitriptyline | elavil | | | | amitriptyline
phenelzine | nardil | | | | Nardil
moclobemide | manerix, aurorix | | | | Manerix
tranylcypromine | parnate | | | | Parnate
isocarboxazid | marplan | | | | Marplan
selegiline | eldepryl, zelapar, emsam | | | | selegiline
rasagiline | azilect | | | | Azilect
safinamide | xadago | | | | Xadago
"""

COMBINED = """
cosopt = dorzolamide + timolol
dorz tim = dorzolamide + timolol
combigan = brimonidine + timolol
simbrinza = brinzolamide + brimonidine
rocklatan = netarsudil + latanoprost
xalacom = latanoprost + timolol
tobradex = tobramycin + dexamethasone
maxitrol = neomycin + polymyxin + dexamethasone
neo poly dex = neomycin + polymyxin + dexamethasone
zylet = loteprednol + tobramycin
blephamide = sulfacetamide + prednisolone
pred g = gentamicin + prednisolone
cortisporin = neomycin + polymyxin + hydrocortisone
neosporin = neomycin + polymyxin + bacitracin + gramicidin
triple antibiotic = neomycin + polymyxin + bacitracin
polysporin = polymyxin + bacitracin
polytrim = polymyxin + trimethoprim
bactrim = sulfamethoxazole + trimethoprim
septra = sulfamethoxazole + trimethoprim
co trimoxazole = sulfamethoxazole + trimethoprim
smx tmp = sulfamethoxazole + trimethoprim
cotrimoxazole = sulfamethoxazole + trimethoprim
augmentin = amoxicillin + clavulanate
fluress = fluorescein + benoxinate
paremyd = tropicamide + hydroxyamphetamine
mydcombi = tropicamide + phenylephrine
neo poly = neomycin + polymyxin
pred moxi = prednisolone + moxifloxacin
carbonic anhydrase inhibitors = acetazolamide + methazolamide + dorzolamide + brinzolamide
carbonic anhydrase inhibitor = acetazolamide + methazolamide + dorzolamide + brinzolamide
dilating drops = tropicamide + phenylephrine + cyclopentolate
dilation drops = tropicamide + phenylephrine + cyclopentolate
dilating eye drops = tropicamide + phenylephrine + cyclopentolate
mydriatics = tropicamide + phenylephrine + cyclopentolate
cais = acetazolamide + methazolamide + dorzolamide + brinzolamide
cyclomydril = cyclopentolate + phenylephrine
omidria = phenylephrine + ketorolac
visine a = naphazoline + pheniramine
tri moxi = triamcinolone + moxifloxacin
dex moxi = dexamethasone + moxifloxacin
anti vegf = aflibercept + ranibizumab + bevacizumab + faricimab + brolucizumab
anti vegf injection = aflibercept + ranibizumab + bevacizumab + faricimab + brolucizumab
anti vegf injections = aflibercept + ranibizumab + bevacizumab + faricimab + brolucizumab
mao inhibitor = phenelzine + tranylcypromine
mao inhibitors = phenelzine + tranylcypromine
maoi = phenelzine + tranylcypromine
maois = phenelzine + tranylcypromine
"""

# Nothing to check: the label has no contraindication but the product itself.
OTHER = """artificial tear, artificial tears, tears, lubricant, lubricating, lubricants, refresh, systane, soothe, theratears, genteal, blink, optive, retaine, ivizia, hylo, lacri lube, puralube,
hypotears, tears naturale, celluvisc, carboxymethylcellulose, hyaluronate, hyaluronic, polyethylene glycol, propylene glycol, mineral oil, petrolatum, white petrolatum, saline, muro, muro 128, sodium chloride,
hypertonic saline, balanced salt, areds, preservision, ocuvite, icaps, vitamin, vitamins, multivitamin, lutein, zeaxanthin, omega 3, omega, fish oil, flaxseed, hypochlorous, avenova, ocusoft, cliradex, tea tree,
lid scrub, lid scrubs, lid wipes, baby shampoo, warm compress, warm compresses, cold compress, cold compresses, cool compress, cool compresses, lid hygiene, bandage contact lens, contact lens, contact lenses, eye shield, shield, patch,
punctal plug, punctal plugs, serum tears, autologous serum, lacrisert, eye wash, eyewash, bruder mask, eye mask, heat mask, nutratear, optase, amsler grid"""

# Medicines for the rest of the body whose disease warnings were not read: the screen says that only the allergies were checked.
NOT_COMPARED = """metoprolol, atenolol, propranolol, carvedilol, bisoprolol, nadolol, clonidine, prednisone, methylprednisolone, hydrocortisone, clarithromycin, sulfadiazine, sulfasalazine, rifampin,
metronidazole, linezolid, ivermectin, voriconazole, fluconazole, amphotericin, ibuprofen, naproxen, indomethacin, meloxicam, celecoxib, aspirin, acetaminophen, adalimumab, infliximab, chloroquine,
hydroxychloroquine, diphenhydramine, hydroxyzine, diazepam, lorazepam, tramadol, oxycodone, hydrocodone, codeine, mannitol, glycerin, gabapentin, amitriptyline,
phenelzine, tranylcypromine, isocarboxazid, moclobemide, selegiline, rasagiline, safinamide"""

# Words that say this bottle holds no benzalkonium, whatever the usual product does.
NO_BAK = r"\b(?:pf|preservative free|preservativefree|nonpreserved|non preserved|unpreserved|without preservatives?|ocudose|alphagan|xelpros|iyuzeh|acuvail|omidria|ointment|oint|ung|tablets?|tabs?|capsules?|caps?|pills?|oral|mg(?! ml)|z pac?k|zithromax|levaquin|avelox|toradol|sprix|zyrtec|dextenza|dexycu|ozurdex|durysta|decadron|catapres|qlosi|travatan|idose|bactrim|septra|injection)\b"

# Another member of the family is as good as the drug itself ("stop": the labels rule it out or warn of the same reaction) or worth a line ("info").
#   family: (level, words that mean the whole family)
# real medicines of a family that the table above does not hold: compared as "another one of the family", never one by one
RELATED = {f: names.split() for f, names in {
    "penicillin": "omnipen principen nafcil pipracil timentin",
    "cephalosporin": "claforan mefoxin maxipime teflaro cedax velosef",
    "fluoroquinolone": "noroxin maxaquin zagam trovan",
    "tetracycline": "oxytetracycline terramycin demeclocycline",
    "nsaid": "etodolac lodine ketoprofen orudis oruvail nabumetone relafen oxaprozin daypro piroxicam feldene sulindac clinoril tolmetin tolectin diflunisal ponstel ponstan meclofenamate aceclofenac nimesulide brufen nurofen etoricoxib arcoxia tenoxicam lornoxicam dexketoprofen",
    "corticosteroid": "betamethasone celestone cortaid diprolene",
    "beta blocker": "pindolol visken nebivolol bystolic labetalol trandate acebutolol sectral sotalol betapace esmolol penbutolol levatol"}.items()}
GENERIC = dict(x.split("=") for x in "visken=pindolol bystolic=nebivolol trandate=labetalol sectral=acebutolol betapace=sotalol levatol=penbutolol".split())      # two names of one of them
FAMILIES = {
    "sulfa": ("stop", r"sulfa(?!te\b|tes\b)[a-z]*|sulfonamides?|sulf[ue]r|sulfas"),                         # labels of the carbonic anhydrase inhibitors and of Bleph-10
    "penicillin": ("stop", r"beta ?lactams?|penicillins?|pcns?|pnc|cillins?|unasyn|zosyn|[a-z]+cillins?"),
    "cephalosporin": ("stop", r"beta ?lactams?|cephalosporins?|cef[a-z]{3,}|ceph[a-z]{3,}|ceclor|omnicef|ceftin|rocephin"),
    "fluoroquinolone": ("stop", r"(?:fluoro|flouro)?quinolones?|[a-z]+floxacins?|ciprofloxin|factive"),                                # "to other quinolones" (Vigamox)
    "macrolide": ("stop", r"macrolides?|mycins?|[a-z]+thromycins?"),                                              # "any macrolide or ketolide" (azithromycin)
    "aminoglycoside": ("stop", r"aminoglycosides?|mycins"),                                                     # cross-sensitivity (Tobrex); ruled out for the injections
    "tetracycline": ("stop", r"tetracyclines?|[a-z]+cyclines"),                                           # "any of the tetracyclines" (doxycycline)
    "nsaid": ("stop", r"nsaids?|anti ?inflammator(?:y|ies)"),                                              # aspirin and other NSAIDs (Acular)
    "corticosteroid": ("stop", r"(?:cortico)?ster(?:oi|io)ds?|cortisones?"),                                      # "to other corticosteroids" (Pred Forte)
    "beta blocker": ("info", r"beta ?(?:adrenergic )?blockers?|bbs?"),
    "acyclovir": ("stop", r"(?!x)x"),                                                                      # "valacyclovir or acyclovir" (Valtrex)
    "penciclovir": ("stop", r"(?!x)x"),                                                                    # "famciclovir or penciclovir" (Famvir)
    "ganciclovir": ("stop", r"(?!x)x"),                                                                    # "ganciclovir or valganciclovir" (Valcyte)
    "latanoprost": ("stop", r"prostaglandins?(?: analogs?)?"),                                                                    # Vyzulta turns into latanoprost
    "clonidine": ("stop", r"(?!x)x"),                                                                      # "or to clonidine" (Iopidine)
    "aminoquinoline": ("stop", r"aminoquinolines?"),                                                       # Plaquenil: known allergy to 4-aminoquinolines
    "iodine": ("info", r"(?!x)x"), "iodide dye": ("info", r"(?!x)x"),
    "ester anesthetic": ("info", r"[a-z]*caines|caine|local an[a]?esthetics?|numbing (?:drops?|medicines?)"),
    "amide anesthetic": ("info", r"[a-z]*caines|caine|local an[a]?esthetics?|numbing (?:drops?|medicines?)"),
}
# Two families whose labels only say "with caution": one quiet line.
CAUTION = [({"iodine", "iodide dye"}, "the label asks for caution with an iodide allergy: the dye contains sodium iodide"),
           ({"penicillin", "cephalosporin"}, "the labels ask for caution: some people react to both"),
           ({"acyclovir", "penciclovir"}, "a related antiviral; people have reacted to both"),
           ({"acyclovir", "ganciclovir"}, "a related antiviral; people have reacted to both")]
IN_THE_BOTTLE = {"bak": ("benzalkonium chloride", r"benzalkonium|bak|bac|preservatives?|preserved"), "thimerosal": ("thimerosal", r"thimerosal|thiomersal|preservatives?|preserved"),
                 "sulfite": ("a sulfite", r"(?:meta)?(?:bi)?sulfites?")}

# risk class ("oral ..." = only as a tablet) | disease (diseases.DISEASES) | stop = the label rules it out, info = one quiet line | what the label says | label
_L = "https://www.drugs.com/pro/"
_IN = "the label rules it out with an infection in or around the eye"
RISKS = [
    ("lung", "lung", "stop", "non-selective beta blocker drops can cause bronchospasm in asthma/COPD", _L + "timolol-ophthalmic.html"),
    ("betaxolol", "lung", "info", "less risky for the lungs than timolol, but the label asks for caution", _L + "betoptic-s.html"),
    ("beta blocker", "heart", "stop", "the label rules out beta blocker drops in slow heartbeat, second or third degree heart block and heart failure", _L + "timolol-ophthalmic.html"),
    ("beta blocker", "myasthenia", "info", "beta blocker drops can add to the muscle weakness", _L + "timolol-ophthalmic.html"),
    ("carbonic tablets", "kidney", "stop", "the label rules it out in marked kidney disease", _L + "acetazolamide-tablets.html"),
    ("carbonic tablets", "kidney, unstaged", "stop", "the label rules it out in marked kidney disease, and the stage is not stated", _L + "acetazolamide-tablets.html"),
    ("carbonic tablets", "kidney, moderate", "info", "the label rules it out once kidney disease is marked: check the kidney function", _L + "acetazolamide-tablets.html"),
    ("carbonic tablets", "liver", "stop", "the label rules it out in marked liver disease or cirrhosis (risk of hepatic encephalopathy)", _L + "acetazolamide-tablets.html"),
    ("carbonic tablets", "adrenal", "stop", "the label rules it out in adrenal gland failure", _L + "acetazolamide-tablets.html"),
    ("carbonic tablets", "salts", "stop", "the label rules it out with low sodium, low potassium or hyperchloremic acidosis", _L + "acetazolamide-tablets.html"),
    ("carbonic tablets", "pregnancy", "info", "only if the benefit justifies the risk to the baby", _L + "acetazolamide-tablets.html"),
    ("carbonic drops", "kidney", "info", "the label does not recommend it in severe kidney disease", _L + "cosopt.html"),
    ("oral fluoroquinolone", "myasthenia", "stop", "boxed warning: tablets of this family can make the muscle weakness much worse", _L + "levofloxacin.html"),
    ("oral ketorolac tablets", "kidney", "stop", "the label rules the tablets out in marked kidney disease", _L + "toradol.html"),
    ("sulfa tablets", "kidney", "stop", "the label asks for a lower dose or none in severe kidney disease", _L + "bactrim.html"),
    ("sulfa tablets", "liver", "stop", "the label rules it out in marked liver damage", _L + "bactrim.html"),
    ("sulfa tablets", "pregnancy", "info", "the label asks for caution: it can affect the baby", _L + "bactrim.html"),
    ("methotrexate", "liver", "stop", "it can damage the liver further; labels rule it out in chronic liver disease", _L + "methotrexate.html"),
    ("methotrexate", "kidney", "info", "the kidneys clear it: the label asks for a lower dose or another drug", _L + "methotrexate.html"),
    ("tetracycline", "brain pressure", "info", "the label warns of raised pressure in the head", _L + "doxycycline.html"),
    ("decongestant", "narrow angle", "info", "the label asks for caution: it can close a narrow angle", _L + "upneeq.html"),
    ("antiviral tablets", "kidney", "info", "the label asks for a lower dose in kidney disease", _L + "valacyclovir.html"),
    ("antiviral tablets", "kidney, moderate", "info", "the label asks for a lower dose in kidney disease", _L + "valacyclovir.html"),
    ("steroid drops", "infected cornea", "stop", "steroid drops can make it much worse: the label rules them out in herpes simplex (dendritic), fungal and mycobacterial infection of the cornea", _L + "pred-forte.html"),
    ("steroid drops", "infected cornea, eased", "info", "steroid drops can bring a herpes infection of the cornea back", _L + "pred-forte.html"),
    ("steroid drops", "corneal ulcer", "info", "the label rules out steroid drops while a purulent infection is not treated yet", _L + "pred-forte.html"),
    # US label of cyclopentolate; for atropine, tropicamide and phenylephrine the labels of the UK, Canada or New Zealand
    ("dilating", "narrow angle", "stop", "it can close a narrow angle that has not been treated; labels rule it out", _L + "cyclopentolate.html"),
    ("dilating", "narrow angle, eased", "info", "it can close a narrow angle; this one is noted as treated", _L + "cyclopentolate.html"),
    ("latanoprost", "infected cornea", "info", "the label says to avoid it while a herpes infection of the cornea is active", _L + "latanoprost.html"),
    ("phospholine", "narrow angle", "stop", "the label rules it out in most kinds of angle closure: it can close the angle further", _L + "phospholine-iodide.html"),
    ("prostaglandin", "iritis", "info", "the label asks for caution in uveitis or iritis: it can add to the inflammation", "https://pdf.hres.ca/dpd_pm/00036953.PDF"),
    ("miotic", "iritis", "info", "not recommended while the iris is inflamed", _L + "vuity.html"),
    # drugs put into the eye. "injected ..." = only when it is given at the visit (the same drug is also a cream or a shot in the arm)
    ("into the eye", "infected eye", "stop", _IN, _L + "eylea.html"),
    ("into the eye", "infected cornea", "stop", _IN, _L + "eylea.html"),
    ("into the eye", "corneal ulcer", "stop", _IN, _L + "eylea.html"),
    ("into the eye", "infected eye, eased", "info", "the label rules it out if that infection is active now", _L + "eylea.html"),
    ("into the eye", "corneal ulcer, eased", "info", "the label rules it out if that infection is active now", _L + "eylea.html"),
    ("steroid drops", "corneal ulcer, eased", "info", "the label rules out steroid drops while a purulent infection is not treated yet", _L + "pred-forte.html"),
    ("not inflamed", "inflamed eye", "stop", "the label rules it out while the inside of the eye is inflamed", _L + "eylea.html"),
    ("not inflamed", "inflamed eye, eased", "info", "the label rules it out if that inflammation is active now", _L + "eylea.html"),
    ("inflamed with care", "inflamed eye", "info", "labels of the newer drugs of this kind rule it out while the inside of the eye is inflamed", _L + "vabysmo.html"),
    ("anti-vegf", "pregnancy", "info", "only if the benefit justifies the risk to the baby", _L + "eylea.html"),
    ("injected steroid", "infected eye", "stop", _IN, _L + "xipere.html"),
    ("injected steroid", "infected cornea", "stop", _IN, _L + "xipere.html"),
    ("injected steroid", "corneal ulcer", "stop", _IN, _L + "xipere.html"),
    ("implant", "glaucoma", "info", "the label rules it out once the cup-to-disc ratio is over 0.8", _L + "iluvien.html"),
    ("ozurdex", "torn capsule, eased", "info", "the label rules it out if the posterior lens capsule is torn or missing: the implant can move to the front of the eye", _L + "ozurdex.html"),
    ("ozurdex", "torn capsule", "stop", "the label rules it out with a torn or missing posterior lens capsule: the implant can move to the front of the eye", _L + "ozurdex.html"),
    ("tetracycline", "pregnancy", "stop", "it can harm the baby's teeth and bones", _L + "doxycycline.html"),
    ("fetal harm", "pregnancy", "stop", "the label warns of severe harm to the unborn baby", _L + "methotrexate.html"),
]

# ---------- two drugs together, and age: a short list, not an interaction database ----------
# Everything that is not here is not compared, and nothing on the screen says it was.
KINDS = {
    "MAO inhibitor": "phenelzine, tranylcypromine, isocarboxazid, moclobemide, selegiline, rasagiline, safinamide, linezolid",
    "brimonidine": "brimonidine", "apraclonidine": "apraclonidine",
    "beta blocker drop": "timolol, levobunolol, carteolol, metipranolol, betaxolol",
    "prostaglandin drop": "latanoprost, latanoprostene, bimatoprost, travoprost, tafluprost",
    "brimonidine-type drop": "brimonidine, apraclonidine",
    "carbonic anhydrase inhibitor drop": "dorzolamide, brinzolamide",
    "carbonic anhydrase inhibitor tablet": "acetazolamide, methazolamide",
    "netarsudil drop": "netarsudil",
}
# kind | kind | stop or info | what the labels say | label
PAIRS = [
    ("brimonidine", "MAO inhibitor", "stop", "the Canadian and UK labels rule them out together; the US label warns of low blood pressure", "https://pdf.hres.ca/dpd_pm/00067451.PDF"),
    ("apraclonidine", "MAO inhibitor", "stop", "the label rules them out together", _L + "iopidine.html"),
]
# Two of one kind in one eye (tablets: in one person). One quiet line: the labels do not recommend it, they do not rule it out.
TWICE = [
    ("beta blocker drop", "the label does not recommend two beta blocker drops", _L + "timolol-ophthalmic.html"),
    ("prostaglandin drop", "the label does not recommend two of these: the pressure can go up", _L + "latanoprost.html"),
    ("brimonidine-type drop", "the same kind of drug twice", _L + "alphagan-p.html"),
    ("carbonic anhydrase inhibitor drop", "the same kind of drug twice", _L + "cosopt.html"),
    ("carbonic anhydrase inhibitor tablet", "the same kind of drug twice: the side effects add up", _L + "methazolamide.html"),
    ("netarsudil drop", "the same drug twice", _L + "rocklatan.html"),
]
# kind | under this age in years | stop or info | what the label says | label
AGES = [("brimonidine", 2, "stop", "the label rules it out under 2 years of age: it can slow or stop a baby's breathing", _L + "alphagan-p.html")]
# Said once when cataract surgery is planned (drug_check._floppy_iris): the medicines, what every one of their labels warns of, one label
FLOPPY_IRIS = (("tamsulosin", "alfuzosin", "silodosin", "doxazosin", "terazosin", "prazosin", "alpha blocker"),
               "the label warns of a floppy iris during cataract surgery, tell the surgeon", _L + "flomax.html")
