// The words the model is told to expect: eye terms, common drugs, and last (= strongest) the names on this patient's chart. It makes names likelier, it never
// writes one by itself; an echo of this list is thrown away (hear.ts). The model takes 222 tokens and drops the beginning, so the least important stands first.
import { chartNames, sound } from "./names.ts";
const TERMS = "Eye exam dictation. Assessment, plan. Cornea, conjunctiva, macula, drusen, uveitis, blepharitis, meibomian, synechiae, papillae, APD, SLT, YAG, PVD, AREDS, Amsler grid.";
const COMMON = ("Rhopressa, Restasis, Durezol, Lotemax, Tobradex, Cosopt, Combigan, Alphagan, brinzolamide, bimatoprost, travoprost, netarsudil, acetazolamide, loteprednol, "
  + "fluorometholone, moxifloxacin, ofloxacin, ketorolac, erythromycin, olopatadine, cyclopentolate, Eylea, Vabysmo, Avastin, aflibercept, faricimab, bevacizumab, prednisolone acetate, dorzolamide, brimonidine, timolol, latanoprost").split(", ");
// Short names are left out, also those on the chart: told to expect them, the model writes "Xiidra is a diabetic" for "She is a diabetic".
// Unprompted it writes something odd instead, and names.ts asks about that. Eylea stays: injected every day, and nobody says "I lay a lens".
export const wordList = (chart: string[] = []) => {
  const mine = chartNames(chart).filter((m) => sound(m).length > 5 || m === "Eylea").slice(0, 12);
  return `${TERMS} ${[...COMMON.filter((c) => !mine.some((m) => m.toLowerCase() === c.toLowerCase())), ...mine].join(", ")}.`;
};
