"use client";
// Diagnosis codes by words, the visit code, and a procedure or test the draft missed. Nothing here is ever filed without a press.
import { useEffect, useState } from "react";
import { addProcedure, sideTaken, typedCode, type Diagnosis } from "@/lib/encounter/model";
import { billingCodes, diagnosisCodes, type BillingCodes } from "@/lib/encounter/adapter";
import { icdFormatOk } from "@/lib/encounter/readiness";
import type { useEncounter } from "@/lib/encounter/useEncounter";
import { EyeB } from "./Header";

type E = ReturnType<typeof useEncounter>;

/** One box: empty it holds the best matches for today's assessment, otherwise those for what is typed (words, or the start of a code). One press takes a
 *  code, another press gives it back. The rows cannot be pressed while they are being replaced, so a press never lands on a row that just moved. */
export function DxPick({ w, id }: { w: E; id: string }) {
  const { note, editable } = w, said = note?.findings.assessment_text ?? "";
  const [q, setQ] = useState(""), [got, setGot] = useState<{ key: string; codes: Diagnosis[]; named: number } | null>(null), [failed, setFailed] = useState(false), [again, setAgain] = useState(0);
  const key = JSON.stringify([q.trim(), said.trim()]), empty = !q.trim() && !said.trim();
  useEffect(() => {
    if (empty) return;
    let live = true;
    const t = setTimeout(() => diagnosisCodes(q.trim(), said).then((r) => { if (live) { setGot({ ...r, key }); setFailed(false); } }, () => { if (live) setFailed(true); }), 200);
    return () => { live = false; clearTimeout(t); };
  }, [key, again]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!note) return null;
  const fresh = got?.key === key, own = typedCode(q), rows = empty || !got ? [] : got.codes, mine = own && fresh && !rows.some((r) => r.code === own.code) ? own : null;
  const has = (code: string) => note.billing.icd10_codes.some((c) => c.code === code);
  const press = (d: Diagnosis) => has(d.code) ? w.upd((n) => ({ ...n, billing: { ...n.billing, icd10_codes: n.billing.icd10_codes.filter((c) => c.code !== d.code) } })) : w.addDiagnosis(d);
  const row = (d: Diagnosis) => <li key={d.code}><button className="dxrow" aria-pressed={has(d.code)} disabled={!editable || !fresh} onClick={() => press(d)} data-testid="dx-offer" data-code={d.code}>
    <span className="tick" aria-hidden="true">{has(d.code) ? "✓" : "+"}</span><span className="what"><b className="code">{d.code}</b> {d.description}</span>{d.eye !== "NA" && <EyeB eye={d.eye} />}</button></li>;
  // Enter takes a code only when there is no doubt which one: the code itself was typed, or one row is left
  const sure = !fresh || !q.trim() ? null : mine ?? rows.find((r) => r.code.replace(".", "") === q.trim().toUpperCase().replace(".", "")) ?? (rows.length === 1 ? rows[0] : null);
  return (
    <div className="dxpick" data-testid="dx-pick">
      <input id={id} type="search" autoComplete="off" value={q} disabled={!editable} placeholder="Search words or a code" aria-label="Search a diagnosis in words, or a code" data-testid="dx-search"
        onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => { if (e.key !== "Enter" || e.nativeEvent.isComposing) return; e.preventDefault(); if (sure && !has(sure.code)) w.addDiagnosis(sure); }} />
      <ul className={fresh ? "" : "old"} aria-label={q.trim() ? "Codes found" : "Codes for today's assessment"} aria-busy={!fresh && !empty}>
        {mine && row(mine)}
        {rows.slice(0, got?.named).map(row)}
        {got && rows.length > got.named && <>{got.named > 0 && <li className="near muted small">Similar codes</li>}{rows.slice(got.named).map(row)}</>}
      </ul>
      {failed && !fresh && !empty ? <p className="bad small" role="alert">The code list could not be reached. <button className="link" onClick={() => { setFailed(false); setAgain(again + 1); }}>Try again</button></p>
        : <p className="muted small" role="status">{empty ? "Write the assessment, or search." : fresh && !rows.length && !mine ? (q.trim() ? (icdFormatOk(q.trim().toUpperCase()) ? <>Not in the list of eye codes. To use it anyway, type its name after it.</> : "Nothing found. Try other words.") : "No match for this assessment. Search in words.") : ""}</p>}
    </div>);
}

const SIDES: [string, string][] = [["RT", "Right eye"], ["LT", "Left eye"], ["50", "Both eyes"]];

/** The visit code as a choice, and a procedure or test the draft missed. The names are the app's own (GET /billing-codes); a changed or added code goes to billing review. */
export function useBillingCodes(on: boolean): BillingCodes | null {
  const [can, setCan] = useState<BillingCodes | null>(null);
  useEffect(() => { if (!on || can) return; let live = true; billingCodes().then((r) => { if (live) setCan(r); }, () => {}); return () => { live = false; }; }, [on, can]);
  return can;
}
export function VisitCode({ w, can }: { w: E; can: BillingCodes | null }) {
  const v = w.note!.billing.visit_code, all = can?.visit ?? [], known = all.some((c) => c.code === v.code);
  if (!w.editable || !all.length) return <><b className="code">{v.code}</b> {v.description}</>;
  return <select id="visit-code" data-testid="visit-code" aria-label="Visit code" value={v.code} onChange={(e) => { const c = all.find((x) => x.code === e.target.value); if (c) w.upd((n) => ({ ...n, billing: { ...n.billing, visit_code: { ...c, modifiers: c.code === "99024" ? [] : n.billing.visit_code.modifiers } } })); }}>
    {!known && <option value={v.code}>{v.code} · {v.description}</option>}{all.map((c) => <option key={c.code} value={c.code}>{c.code} · {c.description}</option>)}</select>;
}
export function AddService({ w, can }: { w: E; can: BillingCodes | null }) {
  const [proc, setProc] = useState<{ code: string; description: string } | null>(null);
  if (!w.editable || !can) return null;
  const b = w.note!.billing;
  const choose = (code: string) => {
    const p = can.procedures.find((c) => c.code === code), t = can.tests.find((c) => c.code === code);
    if (p) setProc(p);
    if (t) { setProc(null); w.upd((n) => ({ ...n, billing: { ...n.billing, diagnostics: [...n.billing.diagnostics, { ...t, modifiers: [] }] } })); }
  };
  return (
    <div className="rowx" data-testid="add-service">
      <select value={proc?.code ?? ""} aria-label="Add a procedure or test" data-testid="add-service-code" onChange={(e) => (e.target.value ? choose(e.target.value) : setProc(null))}>
        <option value="">Add a procedure or test</option>
        <optgroup label="Procedures done today">{can.procedures.map((c) => <option key={c.code} value={c.code}>{c.code} · {c.description}</option>)}</optgroup>
        <optgroup label="Tests done today">{can.tests.filter((c) => !b.diagnostics.some((d) => d.code === c.code)).map((c) => <option key={c.code} value={c.code}>{c.code} · {c.description}</option>)}</optgroup></select>
      {proc && <span role="group" aria-label={`${proc.description}: which eye?`} className="rowx">{SIDES.map(([m, say]) => <button key={m} disabled={sideTaken(b.procedures, proc.code, m)} data-testid={"add-service-" + m}
        onClick={() => { w.upd((n) => addProcedure(n, proc, m)); setProc(null); }}>{say}</button>)}</span>}
    </div>);
}
