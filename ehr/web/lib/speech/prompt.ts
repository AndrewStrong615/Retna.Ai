// The words the model is told to expect: eye terms, common drugs, and last (= strongest) the names on this patient's chart. It makes names likelier, it never
// writes one by itself; an echo of this list is thrown away (hear.ts). The model takes 222 tokens and drops the beginning, so the least important stands first.
import { DRUGS } from "./names.ts";
const TERMS = "Eye exam dictation. Assessment, plan. Cornea, conjunctiva, macula, drusen, uveitis, blepharitis, meibomian, synechiae, papillae, APD, SLT, YAG, PVD, AREDS, Amsler grid.";
const COMMON = ("Rhopressa, Xiidra, Restasis, Durezol, Lotemax, Tobradex, Cosopt, Combigan, Alphagan, brinzolamide, bimatoprost, travoprost, netarsudil, acetazolamide, loteprednol, "
  + "fluorometholone, moxifloxacin, ofloxacin, ketorolac, erythromycin, olopatadine, cyclopentolate, Eylea, Vabysmo, Avastin, aflibercept, faricimab, bevacizumab, prednisolone acetate, dorzolamide, brimonidine, timolol, latanoprost").split(", ");
/** Known drug names in what the chart says ("Latanoprost 0.005% ophthalmic solution" -> latanoprost). */
export const chartNames = (chart: string[]) => DRUGS.filter((d) => chart.some((c) => new RegExp(`\\b${d}\\b`, "i").test(c)));
export const wordList = (chart: string[] = []) => { const mine = chartNames(chart).slice(0, 12); return `${TERMS} ${[...COMMON.filter((c) => !mine.some((m) => m.toLowerCase() === c.toLowerCase())), ...mine].join(", ")}.`; };
