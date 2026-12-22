"use client";
// Preferred language and interpreter: the two inputs (registration, chart) and the one chip every list and visit shows.
type P = { language?: string | null; needs_interpreter?: boolean | null };
const COMMON = ["English", "Spanish", "Vietnamese", "Chinese (Mandarin)", "Chinese (Cantonese)", "Arabic", "Korean", "Tagalog", "Hindi", "Urdu", "American Sign Language"];

// ask: where someone can still ask (booking, intake, chart), a gap is named instead of left out.
export function LanguageChip({ p, ask }: { p: P; ask?: boolean }) {
  const other = p.language && !/^english$/i.test(p.language) ? p.language : "";
  const chip = (text: string, cls = "") => <span className={"chip " + cls} data-testid="language">{text}</span>;
  if (p.needs_interpreter) return chip(`Interpreter needed${other ? `: ${other}` : ", ask for which language"}`, "warn");
  if (other) return chip(`Language: ${other}, ${p.needs_interpreter == null ? "ask if an interpreter is needed" : "no interpreter needed"}`);
  if (!ask) return null;
  return p.language ? null : chip(p.needs_interpreter == null ? "Language not asked" : "No interpreter needed, language not asked");
}

export function LanguageFields({ v, set }: { v: { language: string; needs_interpreter: string }; set: (x: Partial<{ language: string; needs_interpreter: string }>) => void }) {
  return <>
    <label>Preferred language<input list="languages" maxLength={60} value={v.language} onChange={(e) => set({ language: e.target.value })} />
      <datalist id="languages">{COMMON.map((x) => <option key={x} value={x} />)}</datalist></label>
    <label>Interpreter<select value={v.needs_interpreter} onChange={(e) => set({ needs_interpreter: e.target.value })}>
      <option value="">Not asked</option><option value="true">Needed</option><option value="false">Not needed</option></select></label></>;
}
