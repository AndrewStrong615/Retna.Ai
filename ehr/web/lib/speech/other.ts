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
`.trim().split(/\s+/);
