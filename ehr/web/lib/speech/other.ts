// Real names that are not misheard ones: medicines outside names.ts, substances of allergies, tear brands. lib/speech/names.ts leaves them alone, never writes a
// drug from the chart over something that sounds like one of them, and offers them when one was misheard. A name missing here may be asked about for nothing.
export const OTHER = `
Latisse Zerviate Lastacaft Bepreve Alrex Inveltys Eysuvis Verkazia Betimol Betoptic Omidria Upneeq Vuity Iyuzeh Omlonti Natacyn Zirgan Viroptic Ciloxan
Zymaxid Zymar Quixin Iquix Tobrex Blephamide Flarex Vexol Nevanac Xdemvy lotilaner Tepezza Oxervate Visudyne Macugen Durysta iDose Dextenza Dexycu Xipere
Retisert Ahzantive Enzeevu Opuviz Yesafili Vevye Iopidine Betagan Ocupress Metipranolol Propine Systane Refresh TheraTears Soothe Genteal Retaine Optase
Alaway Patanol Pazeo Elestat Optivar Alomide Alocril Emadine Crolom Acuvail Xibrom Bromday Ocufen Voltaren Omnipred Econopred cromolyn epinastine
alcaftadine bepotastine nedocromil emedastine cetirizine levocabastine rimexolone sulfacetamide polymyxin neomycin gramicidin chloramphenicol povidone
verteporfin fluorescein proparacaine tetracaine lidocaine unoprostone latanoprostene echothiophate carbachol epinephrine dipivefrin flurbiprofen
famciclovir teprotumumab cenegermin tocilizumab mycophenolate azathioprine omidenepag aceclidine oxymetazoline metformin lisinopril amlodipine atorvastatin
simvastatin rosuvastatin pravastatin lovastatin losartan valsartan irbesartan olmesartan telmisartan candesartan metoprolol atenolol carvedilol propranolol
nadolol bisoprolol labetalol nebivolol hydrochlorothiazide chlorthalidone furosemide torsemide spironolactone clonidine hydralazine diltiazem verapamil
nifedipine digoxin amiodarone warfarin apixaban rivaroxaban dabigatran clopidogrel ticagrelor prasugrel Eliquis Xarelto Pradaxa Plavix Brilinta Coumadin
Jantoven Effient Lipitor Crestor Zocor Diovan Cozaar Benicar Micardis Avapro Norvasc Lasix Bumex Toprol Coreg Bystolic glipizide glimepiride glyburide
pioglitazone Actos sitagliptin Januvia Jardiance Farxiga Invokana Ozempic Trulicity Victoza Mounjaro Wegovy Rybelsus Lantus Humalog Novolog Levemir Toujeo
Tresiba insulin levothyroxine Synthroid methimazole omeprazole pantoprazole esomeprazole lansoprazole Nexium Prilosec Protonix famotidine Pepcid Zantac
sertraline fluoxetine citalopram escitalopram paroxetine venlafaxine duloxetine bupropion trazodone mirtazapine Zoloft Prozac Celexa Lexapro Paxil Effexor
Cymbalta Wellbutrin Remeron alprazolam lorazepam clonazepam diazepam Xanax Ativan Klonopin Valium zolpidem Ambien Lunesta quetiapine olanzapine risperidone
aripiprazole Seroquel Zyprexa Abilify lithium lamotrigine topiramate Topamax gabapentin pregabalin Lyrica Neurontin levetiracetam Keppra carbamazepine
Tegretol phenytoin Dilantin valproate Depakote donepezil Aricept memantine Namenda Sinemet carbidopa ropinirole pramipexole Mirapex oxycodone hydrocodone
tramadol codeine morphine Percocet Vicodin ibuprofen naproxen meloxicam celecoxib Celebrex Mobic Aleve Advil Motrin Tylenol acetaminophen aspirin
loratadine fexofenadine Claritin Zyrtec Allegra Benadryl diphenhydramine montelukast Singulair Flonase fluticasone albuterol Ventolin Advair Symbicort
Spiriva tiotropium finasteride dutasteride Proscar Avodart alfuzosin Uroxatral Rapaflo silodosin terazosin doxazosin prazosin Cardura oxybutynin
tolterodine Detrol Vesicare Myrbetriq sildenafil tadalafil Viagra Cialis penicillin Augmentin Keflex cefuroxime cefdinir ceftriaxone clindamycin
metronidazole Flagyl Bactrim sulfa trimethoprim nitrofurantoin Macrobid Cipro Levaquin Zithromax minocycline tetracycline fluconazole Diflucan terbinafine
Lamisil oseltamivir Tamiflu allopurinol colchicine Colcrys Uloric alendronate Fosamax Prolia Boniva Actonel calcium iron zinc biotin melatonin tamoxifen
anastrozole letrozole Arimidex Femara estradiol Premarin progesterone testosterone leflunomide Arava sulfasalazine etanercept Enbrel infliximab Remicade
rituximab Xeljanz Rinvoq Stelara Cosentyx Dupixent Otezla Zofran ondansetron tizanidine cyclobenzaprine Flexeril baclofen sumatriptan Imitrex vigabatrin
ethambutol isotretinoin Accutane potassium Entresto Repatha ezetimibe Zetia niacin fenofibrate latex iodine shellfish adhesive tape betamethasone
clobetasol hydrocortisone fludrocortisone budesonide methylprednisolone ampicillin valganciclovir norfloxacin bupivacaine levocetirizine certolizumab
golimumab secukinumab cyclophosphamide tacrolimus sirolimus ketoconazole itraconazole amphotericin clotrimazole indomethacin semaglutide clarithromycin
cefazolin ceftazidime pegaptanib indocyanine trypan perfluoropropane cysteamine tetrahydrozoline naphazoline brimochol lumify azasite moxeza fml bromsite
encelto tretinoin isoniazid rifampin thioridazine canakinumab mometasone azelaic tirzepatide liraglutide dulaglutide empagliflozin dapagliflozin
canagliflozin linagliptin saxagliptin repaglinide acarbose ramipril enalapril benazepril quinapril fosinopril captopril perindopril sacubitril ranolazine
isosorbide nitroglycerin digitoxin sotalol flecainide propafenone dofetilide edoxaban enoxaparin Lovenox heparin pitavastatin evolocumab alirocumab
Praluent gemfibrozil icosapent Vascepa bumetanide triamterene indapamide metolazone amiloride eplerenone minoxidil guanfacine methyldopa liothyronine
propylthiouracil hydroxyzine meclizine dicyclomine loperamide senna docusate lactulose sucralfate mesalamine buspirone lurasidone Latuda ziprasidone
clozapine haloperidol amitriptyline nortriptyline doxepin imipramine desvenlafaxine Pristiq vilazodone methylphenidate Adderall Concerta Vyvanse
atomoxetine modafinil suvorexant eszopiclone temazepam methocarbamol carisoprodol oxcarbazepine lacosamide zonisamide primidone rizatriptan erenumab
Aimovig Botox buprenorphine naloxone methadone fentanyl hydromorphone etodolac nabumetone piroxicam probenecid febuxostat risedronate ibandronate
raloxifene denosumab teriparatide exemestane abiraterone bicalutamide leuprolide capecitabine docetaxel paclitaxel cisplatin carboplatin imatinib
erdafitinib pembrolizumab Keytruda nivolumab trastuzumab ocrelizumab Ocrevus natalizumab Tysabri fingolimod Gilenya teriflunomide interferon glatiramer
Copaxone satralizumab inebilizumab eculizumab efgartigimod pyridostigmine Mestinon upadacitinib tofacitinib abatacept Orencia ustekinumab dupilumab
omalizumab Xolair Cimzia Simponi apremilast hydroxyurea chlorambucil voclosporin belimumab dicloxacillin cefepime cefixime cefpodoxime meropenem ertapenem
linezolid daptomycin pyrazinamide delafloxacin Avelox sulfadiazine pyrimethamine ivermectin albendazole nystatin posaconazole caspofungin micafungin
Valtrex Zovirax foscarnet remdesivir Paxlovid Biktarvy Truvada Descovy lamivudine abacavir tenofovir entecavir umeclidinium Trelegy Breo Anoro salmeterol
formoterol levalbuterol ipratropium Atrovent theophylline roflumilast benzonatate guaifenesin Mucinex pseudoephedrine Sudafed desloratadine Xyzal Nasonex
Nasacort solifenacin mirabegron trospium fesoterodine vardenafil Levitra medroxyprogesterone norethindrone levonorgestrel Mirena clomiphene Medrol
cortisone vitamin turmeric magnesium folate cyanocobalamin lutein zeaxanthin omega thiamine peanut penicillins sulfonamides sulfites thimerosal
benzalkonium betadine chlorhexidine nickel bee eggs egg milk soy pollen contrast gadolinium mitomycin fluorouracil ropivacaine propofol midazolam ketamine
acetylcholine Miochol Miostat Healon Viscoat Provisc PreserVision Ocuvite Icaps Visine Ivizia Biotrue Oasis Rohto Naphcon Opcon Similasan Tryptyr
acoltremon Maxidex Cyclogyl Mydriacyl Isopto Tetravisc Akten Alcaine Photrexa riboflavin Lacrisert Avenova Cliradex Ocusoft phentolamine Ryzumvi Qlosi
Optimmune Vevizye Elios Restoril Azulfidine Tobi
Tribenzor Exforge Zestril Prinivil Altace Accupril Vasotec Lotensin Lotrel Tenormin Lopressor Inderal Corgard Catapres Cardizem Calan Procardia Plendil
Zebeta Hytrin Minipress Aldactone Dyazide Maxzide Microzide Zaroxolyn Demadex Glucophage Glucotrol Amaryl Micronase Prandin Starlix Byetta Bydureon
Tradjenta Onglyza Nesina Janumet Xigduo Synjardy Glyxambi Tricor Lopid Mevacor Pravachol Livalo Zypitamag Vytorin Tegison Deltasone Orapred Rayos Decadron
Celestone Aristocort Entocort Rheumatrex Trexall Otrexup Imuran CellCept Myfortic Neoral Sandimmune Gengraf Prograf Rapamune Cytoxan Leukeran Aralen Lariam
Malarone Coartem Buspar Desyrel Tofranil Elavil Pamelor Sinequan Anafranil Halcion Sonata Rozerem Belsomra Lomotil Imodium Reglan Compazine Phenergan
Antivert Bentyl Levsin Cogentin Artane Eldepryl Exelon Razadyne Kytril Marinol Naprosyn Relafen Feldene Lodine Daypro Indocin Arthrotec Zipsor Pennsaid
Flector Lidoderm Nolvadex Evista Casodex Lupron Zoladex Zytiga Xtandi Gleevec Tarceva Tagrisso Ibrance Verzenio Kisqali Lynparza Revlimid Velcade Imbruvica
Mekinist Tafinlar Opdivo Yervoy Herceptin Perjeta Kadcyla Rituxan Zyflo Accolate Elixophyllin Enablex Sanctura Toviaz Urecholine Jalyn Megace Provera
Vantin Duricef Velosef Pyridium Hiprex Vermox Stromectol Lamprene Trecator Myambutol Priftin Nydrazid Mycobutin Halotestin Androgel Testim Cytotec Carafate
Tagamet Zelnorm Colace Senokot Citracal Oscal Niaspan Lovaza Coenzyme Ocudox Viteyes MacuHealth bilastine tafamidis sulindac oxaprozin ketoprofen
flucytosine pentamidine tolnaftate naltrexone acamprosate disulfiram lofexidine tolvaptan conivaptan desmopressin vasopressin oxytocin carbimazole
cabergoline bromocriptine octreotide lanreotide pegvisomant mifepristone misoprostol dinoprostone carboprost alprostadil iloprost treprostinil selexipag
epoprostenol bosentan ambrisentan macitentan riociguat vericiguat ivabradine levosimendan milrinone dobutamine dopamine norepinephrine vasostrictin
pimecrolimus crisaborole tapinarof ruxolitinib baricitinib deucravacitinib rilonacept anakinra sarilumab ixekizumab brodalumab bimekizumab guselkumab
risankizumab tildrakizumab mirikizumab vedolizumab ofatumumab ublituximab alemtuzumab mepolizumab benralizumab reslizumab tezepelumab romosozumab burosumab
emicizumab cetuximab panitumumab ramucirumab atezolizumab durvalumab avelumab ipilimumab cemiplimab dostarlimab bamlanivimab casirivimab osimertinib
erlotinib gefitinib afatinib lapatinib neratinib tucatinib sorafenib sunitinib pazopanib axitinib cabozantinib lenvatinib regorafenib vandetanib dasatinib
nilotinib bosutinib ponatinib ibrutinib acalabrutinib zanubrutinib venetoclax idelalisib palbociclib ribociclib abemaciclib olaparib niraparib rucaparib
talazoparib everolimus temsirolimus vemurafenib dabrafenib encorafenib trametinib cobimetinib binimetinib selumetinib goserelin triptorelin degarelix
enzalutamide apalutamide darolutamide flutamide nilutamide fulvestrant megestrol azacitidine decitabine gemcitabine cytarabine fludarabine cladribine
mercaptopurine thioguanine vincristine vinblastine vinorelbine etoposide irinotecan topotecan doxorubicin epirubicin daunorubicin bleomycin dactinomycin
busulfan melphalan bendamustine ifosfamide temozolomide dacarbazine lomustine carmustine thalidomide lenalidomide pomalidomide bortezomib carfilzomib
ixazomib daratumumab zanamivir peramivir baloxavir raltegravir dolutegravir bictegravir cabotegravir rilpivirine efavirenz nevirapine etravirine doravirine
atazanavir darunavir lopinavir ritonavir sofosbuvir ledipasvir velpatasvir glecaprevir ribavirin adefovir cidofovir letermovir maribavir penciclovir
docosanol brivudine idoxuridine vidarabine cefadroxil cefaclor cefprozil cefoxitin cefotetan cefotaxime ceftaroline cefiderocol aztreonam imipenem
doripenem piperacillin tazobactam nafcillin oxacillin amikacin streptomycin plazomicin tigecycline eravacycline omadacycline sarecycline telavancin
dalbavancin oritavancin tedizolid quinupristin fosfomycin methenamine rifaximin rifabutin rifapentine bedaquiline clofazimine dapsone secnidazole
tinidazole nitazoxanide fidaxomicin gemifloxacin lomefloxacin nalidixic enrofloxacin nadifloxacin quinine chloroquine primaquine mefloquine atovaquone
proguanil artemether tafenoquine praziquantel mebendazole pyrantel chlorpheniramine brompheniramine triprolidine cyproheptadine promethazine
prochlorperazine metoclopramide trimethobenzamide scopolamine glycopyrrolate hyoscyamine benztropine trihexyphenidyl rasagiline selegiline safinamide
entacapone tolcapone opicapone amantadine rotigotine apomorphine istradefylline tetrabenazine valbenazine deutetrabenazine riluzole edaravone dalfampridine
siponimod ozanimod ponesimod dimethylfumarate brivaracetam perampanel cenobamate felbamate rufinamide tiagabine ethosuximide clobazam phenobarbital
eslicarbazepine cannabidiol zolmitriptan eletriptan naratriptan frovatriptan almotriptan ubrogepant rimegepant atogepant lasmiditan fremanezumab
galcanezumab eptinezumab Ajovy Emgality Vyepti Nurtec Ubrelvy lumateperone brexpiprazole cariprazine paliperidone iloperidone asenapine pimavanserin
perphenazine fluphenazine trifluoperazine chlorpromazine loxapine molindone thiothixene Vraylar Rexulti Invega Risperdal Geodon Haldol fluvoxamine Luvox
trimipramine desipramine protriptyline clomipramine phenelzine tranylcypromine isocarboxazid nefazodone vortioxetine Trintellix levomilnacipran esketamine
triazolam estazolam oxazepam chlordiazepoxide flurazepam ramelteon doxylamine tasimelteon lemborexant daridorexant zaleplon dexmethylphenidate
lisdexamfetamine dextroamphetamine viloxazine Strattera Ritalin Focalin Intuniv Provigil armodafinil moexipril trandolapril azilsartan eprosartan Edarbi
aliskiren Tekturna nicardipine isradipine felodipine nisoldipine clevidipine pindolol acebutolol timolide penbutolol esmolol reserpine torasemide
ethacrynic methyclothiazide bendroflumethiazide finerenone Kerendia bempedoic Nexletol inclisiran Leqvio colestipol colesevelam cholestyramine Welchol
glucagon exenatide lixisenatide pramlintide nateglinide miglitol tolbutamide chlorpropamide alogliptin ertugliflozin bexagliflozin sotagliflozin
rosiglitazone Avandia Basaglar Semglee Lyumjev Fiasp Admelog Apidra Humulin Novolin Zepbound Armour Cytomel Levoxyl Unithroid Euthyrox Tapazole cimetidine
nizatidine rabeprazole dexlansoprazole Dexilant Aciphex Prevacid vonoprazan bismuth simethicone Gaviscon linaclotide lubiprostone Linzess Amitiza
prucalopride bisacodyl polyethylene Miralax psyllium Metamucil Dulcolax balsalazide olsalazine Lialda Asacol Pentasa ursodiol obeticholic zafirlukast
zileuton ciclesonide flunisolide beclomethasone Pulmicort Dulera aclidinium glycopyrronium revefenacin indacaterol olodaterol vilanterol arformoterol
terbutaline ProAir Proventil Incruse Stiolto darifenacin flavoxate bethanechol vibegron Gemtesa phenazopyridine avanafil Stendra alcometasone fluocinonide
fluocinolone halobetasol halcinonide desonide desoximetasone triamcinonide clocortolone prednicarbate diflorasone adapalene Differin tazarotene trifarotene
acitretin benzoyl salicylic Soolantra brimonide Rhofade Mirvaso permethrin spinosad malathion diflunisal salsalate tolmetin mefenamic meclofenamate
fenoprofen rofecoxib Toradol Cataflam tapentadol oxymorphone levorphanol pentazocine butorphanol nalbuphine meperidine Demerol OxyContin Dilaudid Norco
Lortab Ultram Suboxone metaxalone Skelaxin chlorzoxazone orphenadrine dantrolene Robaxin Zanaflex Lioresal abaloparatide calcitonin calcitriol
ergocalciferol cholecalciferol paricalcitol cinacalcet sevelamer Renvela lanthanum ferrous sulfate epoetin darbepoetin filgrastim Aranesp Procrit Neulasta
eltrombopag romiplostim Nplate Promacta tranexamic aminocaproic dalteparin fondaparinux argatroban bivalirudin cilostazol pentoxifylline dipyridamole
Aggrenox Savaysa vorapaxar anagrelide quinidine procainamide disopyramide mexiletine dronedarone Multaq Tikosyn Betapace Rythmol Pacerone Cordarone Lanoxin
Corlanor tirofiban eptifibatide abciximab alteplase tenecteplase hydroxyprogesterone drospirenone desogestrel norgestimate etonogestrel Nexplanon NuvaRing
ulipristal Yasmin Sprintec Prempro Estrace Vivelle conjugated ospemifene bazedoxifene elagolix relugolix Orilissa fezolinetant azficel glutathione
resveratrol bilberry ginkgo ginseng echinacea ashwagandha berberine quercetin curcumin glucosamine chondroitin collagen creatine probiotic saffron
astaxanthin elderberry valerian Pfizerpen Bicillin Amoxil Zosyn Unasyn Rocephin Omnicef Ancef Ceftin Suprax Cleocin Biaxin Doryx Vibramycin Minocin Solodyn
Factive Noroxin Floxin Septra Cubicin Zyvox Vancocin Invanz Merrem Azactam Garamycin Nebcin Neosporin Polysporin Bacitraycin Mycostatin Nizoral Sporanox
Vfend Noxafil Cresemba isavuconazole Eraxis Cancidas efinaconazole Jublia luliconazole miconazole Monistat econazole butoconazole tioconazole naftifine
Lotrimin Tecfidera Vumerity Aubagio Mavenclad Zeposia Mayzent Kesimpta Briumvi Lemtrada Uplizna Enspryng Soliris Ultomiris Vyvgart Rystiggo Ilaris Kineret
Actemra Kevzara Olumiant Taltz Siliq Skyrizi Tremfya Ilumya Entyvio Sotyktu Benlysta Lupkynis Saphnelo Krystexxa Zyloprim Mitigare Nucala Fasenra Tezspire
Cinqair Adbry tralokinumab Lucemyra Vivitrol Antabuse Chantix Narcan Zubsolv Oculus Thealoz Artelac Relieva Clinitas Hyabak Celluvisc Optive Hypotears
Murine Tearisma FreshKote Lubricin Nanotears Hydrasense Vismed Cationorm Liposic Viscotears GelTears Lacrilube Xailin Hycosan Evolve Betaxon Xelpros Tapcom
Taptiqom Duotrav Ganfort Azarga Xalacom Akarpine Pilopine Ocusert Phospholine Humorsol Neptazane Daranide Glauctabs glycerin mannitol Inflamase Forte
Eflone Neodecadron Poly-Pred Pred-G Cortisporin Ak-Trol Dexasol Trivaris Lotepred Optiquin Ocusol Chibroxin Gentak Genoptic Ilotycin Romycin Bleph Sulamyd
Terramycin oxytetracycline fusidic Fucithalmic Tobrasol Aktob propamidine Brolene polyhexamethylene hexamidine Profenal suprofen reproxalap tanfanercept
Meibo NovaTears EvoTears Bepadin Livostin Alamast pemirolast lodoxamide Rhinocort Astelin Astepro Patanase Dymista Jetrea ocriplasmin Luxturna voretigene
Lytenava Mvasi Zirabev Alymsys Vegzelma Abevmy Ranivisio Ximluci Tetcaine Ophthaine benoxinate oxybuprocaine Fluress Altafluor mepivacaine Carbocaine
procaine Novocain chloroprocaine articaine Marcaine Sensorcaine Xylocaine hyaluronidase Vitrase Hylenex Amphadase Amvisc Ocucoat Duovisc hypromellose
carmellose carbomer hyaluronate formaldehyde lanolin ragweed tartrazine carmine gelatin Alphanate protamine selenium manganese copper sodium Adcirca
Revatio Opsumit Tracleer Letairis Adempas Uptravi Contrave Qsymia phentermine Adipex orlistat Xenical Saxenda Belviq Plenity Austedo Ingrezza Nuplazid
Rytary Azilect Xadago Comtan Stalevo Nourianz Gocovri Neupro Requip Radicava Rilutek Xenazine Briviact Fycompa Xcopri Vimpat Banzel Sabril Lamictal
Trileptal Zonegran Aptiom Gabitril Zarontin Mysoline cycloserine
Panadol Visken Omnipen Cortaid Vistide Naftin Seconal Moban Vastarel Forteo Platinol prilocaine Polocaine Coban Clomid Cefzil Ansaid Timentin lincomycin Lincocin
`.trim().split(/\s+/);
