// The public demo's short stand-in for backend/app/diagnosis_search.py: 70 everyday eye codes (CDC ICD-10-CM names) and a simple word match.
type Dx = { code: string; description: string; eye: string };
const LIST: Dx[] = `H25.13 Age-related nuclear cataract, bilateral
H25.11 Age-related nuclear cataract, right eye
H25.12 Age-related nuclear cataract, left eye
H25.013 Cortical age-related cataract, bilateral
H25.011 Cortical age-related cataract, right eye
H25.012 Cortical age-related cataract, left eye
H25.043 Posterior subcapsular polar age-related cataract, bilateral
H25.041 Posterior subcapsular polar age-related cataract, right eye
H25.042 Posterior subcapsular polar age-related cataract, left eye
H26.493 Other secondary cataract, bilateral
H26.491 Other secondary cataract, right eye
H26.492 Other secondary cataract, left eye
Z96.1 Presence of intraocular lens
H40.1131 Primary open-angle glaucoma, bilateral, mild stage
H40.1111 Primary open-angle glaucoma, right eye, mild stage
H40.1121 Primary open-angle glaucoma, left eye, mild stage
H40.1132 Primary open-angle glaucoma, bilateral, moderate stage
H40.1112 Primary open-angle glaucoma, right eye, moderate stage
H40.1122 Primary open-angle glaucoma, left eye, moderate stage
H40.1133 Primary open-angle glaucoma, bilateral, severe stage
H40.1113 Primary open-angle glaucoma, right eye, severe stage
H40.1123 Primary open-angle glaucoma, left eye, severe stage
H40.1130 Primary open-angle glaucoma, bilateral, stage unspecified
H40.1110 Primary open-angle glaucoma, right eye, stage unspecified
H40.1120 Primary open-angle glaucoma, left eye, stage unspecified
H40.013 Open angle with borderline findings, low risk, bilateral
H40.011 Open angle with borderline findings, low risk, right eye
H40.012 Open angle with borderline findings, low risk, left eye
H40.053 Ocular hypertension, bilateral
H40.051 Ocular hypertension, right eye
H40.052 Ocular hypertension, left eye
H35.3131 Nonexudative age-related macular degeneration, bilateral, early dry stage
H35.3111 Nonexudative age-related macular degeneration, right eye, early dry stage
H35.3121 Nonexudative age-related macular degeneration, left eye, early dry stage
H35.3132 Nonexudative age-related macular degeneration, bilateral, intermediate dry stage
H35.3112 Nonexudative age-related macular degeneration, right eye, intermediate dry stage
H35.3122 Nonexudative age-related macular degeneration, left eye, intermediate dry stage
H35.3231 Exudative age-related macular degeneration, bilateral, with active choroidal neovascularization
H35.3211 Exudative age-related macular degeneration, right eye, with active choroidal neovascularization
H35.3221 Exudative age-related macular degeneration, left eye, with active choroidal neovascularization
H35.3232 Exudative age-related macular degeneration, bilateral, with inactive choroidal neovascularization/ with involuted or regressed neovascularization
H35.3212 Exudative age-related macular degeneration, right eye, with inactive choroidal neovascularization/ with involuted or regressed neovascularization
H35.3222 Exudative age-related macular degeneration, left eye, with inactive choroidal neovascularization/ with involuted or regressed neovascularization
H35.373 Puckering of macula, bilateral
H35.371 Puckering of macula, right eye
H35.372 Puckering of macula, left eye
H43.813 Vitreous degeneration, bilateral
H43.811 Vitreous degeneration, right eye
H43.812 Vitreous degeneration, left eye
H04.123 Dry eye syndrome of bilateral lacrimal glands
H04.121 Dry eye syndrome of right lacrimal gland
H04.122 Dry eye syndrome of left lacrimal gland
E11.9 Type 2 diabetes mellitus without complications
E11.3293 Type 2 diabetes mellitus with mild nonproliferative diabetic retinopathy without macular edema, bilateral
E11.3291 Type 2 diabetes mellitus with mild nonproliferative diabetic retinopathy without macular edema, right eye
E11.3292 Type 2 diabetes mellitus with mild nonproliferative diabetic retinopathy without macular edema, left eye
E11.3393 Type 2 diabetes mellitus with moderate nonproliferative diabetic retinopathy without macular edema, bilateral
E11.3391 Type 2 diabetes mellitus with moderate nonproliferative diabetic retinopathy without macular edema, right eye
E11.3392 Type 2 diabetes mellitus with moderate nonproliferative diabetic retinopathy without macular edema, left eye
H10.13 Acute atopic conjunctivitis, bilateral
H10.11 Acute atopic conjunctivitis, right eye
H10.12 Acute atopic conjunctivitis, left eye
H52.13 Myopia, bilateral
H52.11 Myopia, right eye
H52.12 Myopia, left eye
H52.4 Presbyopia
H00.11 Chalazion right upper eyelid
H00.14 Chalazion left upper eyelid
H11.31 Conjunctival hemorrhage, right eye
H11.32 Conjunctival hemorrhage, left eye
H20.011 Primary iridocyclitis, right eye
H20.012 Primary iridocyclitis, left eye
Z01.00 Encounter for examination of eyes and vision without abnormal findings`.split("\n").map((l) => {
  const at = l.indexOf(" "), description = l.slice(at + 1);
  return { code: l.slice(0, at), description, eye: /\bbilateral\b/.test(description) ? "OU" : /\bright\b/.test(description) ? "OD" : /\bleft\b/.test(description) ? "OS" : "NA" };
});
const SAY: [RegExp, string][] = [[/\b(wet|exudative|neovascular) (amd|(age[- ]related )?macular degeneration)\b/g, "exudative macular degeneration"], [/\b(dry|nonexudative) (amd|(age[- ]related )?macular degeneration)\b/g, "nonexudative macular degeneration"],
  [/\bamd\b/g, "macular degeneration"], [/\b(poag|(primary )?open[- ]angle glaucoma)\b/g, "primary open-angle glaucoma"], [/\bpvd\b|\b(posterior )?vitreous detachment\b/g, "vitreous degeneration"], [/\b(erm|epiretinal membrane)\b/g, "puckering of macula"],
  [/\b(pco|posterior capsul\w+ opacif\w+)\b/g, "other secondary cataract"], [/\bpseudophak\w+|(after|following|status post|s\/p) cataract surgery/g, "presence of intraocular lens"], [/\bnpdr\b/g, "nonproliferative diabetic retinopathy"],
  [/\bdiabet(es|ic)\b(?! retinopathy)/g, "type 2 diabetes"], [/\bglaucoma suspect\b/g, "borderline findings"], [/\biritis|anterior uveitis\b/g, "iridocyclitis"], [/\bnuclear sclerosis\b/g, "nuclear cataract"], [/\ballergic conjunctivitis\b/g, "atopic conjunctivitis"],
  [/\bsubconjunctival\b/g, "conjunctival"], [/\bstage\b/g, " "]];
const words = (t: string) => { let s = t.toLowerCase(); for (const [re, to] of SAY) s = s.replace(re, to); return (s.match(/[a-z]{3,}/g) ?? []).map((w) => w.replace(/s$/, "")).filter((w) => !/^(right|left|both|bilateral|eye|with|without|and|the|mellitu|unspecified|age|related|stage|upper|eyelid|gland|lacrimal)$/.test(w)); };
const eyes = (t: string) => { const od = /\b(od|right|ou|both|bilateral)\b/i.test(t), os = /\b(os|left|ou|both|bilateral)\b/i.test(t); return od && os ? "OU" : od ? "OD" : os ? "OS" : null; };

function match(text: string, eye: string | null, half: boolean): Dx[] {
  const said = words(text);
  return LIST.map((d) => { const name = words(d.description), hit = said.filter((w, i) => name.some((x) => x === w || half && i === said.length - 1 && x.startsWith(w))).length; return { d, hit, score: hit - 0.15 * (name.length - hit) }; })
    .filter(({ d, hit }) => hit > 0 && (!eye || d.eye === eye || d.eye === "NA")).sort((a, b) => b.score - a.score).filter((x, _, all) => x.score >= all[0].score - 1.2).map(({ d }) => (d.code[0] === "Z" && eye && d.code !== "Z01.00" ? { ...d, eye } : d));
}
export function demoCodes(q: string, assessment: string): { codes: Dx[]; named: number } {
  const code = q.trim().toUpperCase();
  if (/^[A-Z]\d[0-9A-Z.]*$/.test(code)) { const codes = LIST.filter((d) => d.code.startsWith(code)).slice(0, 9); return { codes, named: codes.length }; }
  if (code) { const codes = match(q, eyes(q) ?? eyes(assessment), true).slice(0, 9); return { codes, named: codes.length }; }
  const first: Dx[] = [], rest: Dx[] = [];
  for (const part of assessment.split(/[.;\n]+/)) {
    const said = part.replace(/\b(no|not|without|denies|possibl[ey]|rule out|r\/o|suspected|family|mother|father)\b.*/i, ""), found = match(said, eyes(said) ?? eyes(assessment), false);
    first.push(...found.slice(0, eyes(said) || eyes(assessment) ? 1 : 3)); rest.push(...found.slice(1));
  }
  const codes = [...new Map([...first, ...rest].map((d) => [d.code, d])).values()].slice(0, 6);
  return { codes, named: Math.min(codes.length, new Set(first.map((d) => d.code)).size) };
}
const row = (code: string, description: string) => ({ code, description });
export const DEMO_SERVICES = { visit: [row("92012", "Eye exam, established patient, focused"), row("92014", "Eye exam, established patient, full"), row("99024", "Visit after surgery, no charge")],
  procedures: [row("67028", "Intravitreal injection"), row("67210", "Focal laser"), row("67228", "Panretinal laser (PRP)"), row("66821", "YAG capsulotomy")],
  tests: [row("92134", "OCT retina"), row("92133", "OCT optic nerve"), row("92250", "Fundus photography")] };
