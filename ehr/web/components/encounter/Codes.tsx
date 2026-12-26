"use client";
// Diagnosis codes by words, the visit code, and a procedure or test the draft missed. Nothing here is ever filed without a press.
import { useEffect, useRef, useState } from "react";
import { addProcedure, sideTaken, typedCode, type Diagnosis } from "@/lib/encounter/model";
import { billingCodes, diagnosisCodes, type BillingCodes } from "@/lib/encounter/adapter";
import { icdFormatOk } from "@/lib/encounter/readiness";
import { noRepeat } from "@/lib/keys";
import type { useEncounter } from "@/lib/encounter/useEncounter";
import { EyeB } from "./Header";

type E = ReturnType<typeof useEncounter>;

/** One box: empty it holds the best matches for today's assessment, otherwise those for what is typed (words, or the start of a code). One press takes a
 *  code, another press gives it back. The rows cannot be pressed while they are being replaced, so a press never lands on a row that just moved. */
export function DxPick({ w, id }: { w: E; id: string }) {
  const { note, editable } = w, said = note?.findings.assessment_text ?? "";
  const [q, setQ] = useState(""), [got, setGot] = useState<{ key: string; codes: Diagnosis[]; named: number; on_list?: string[] } | null>(null), [failed, setFailed] = useState(false), [again, setAgain] = useState(0), [all, setAll] = useState("");
  const problems: Diagnosis[] = (w.enc?.context?.problems ?? []).filter((p: any) => p.code && icdFormatOk(p.code)).slice(0, 60).map((p: any) => ({ code: p.code, description: p.description ?? "", eye: p.eye ?? "NA" }));
  const key = JSON.stringify([q.trim(), said.trim(), problems.map((p) => p.code)]), empty = !q.trim() && !said.trim();
  useEffect(() => {
    if (empty) return;
    let live = true;
    const t = setTimeout(() => diagnosisCodes(q.trim(), said, problems).then((r) => { if (live) { setGot({ ...r, key }); setFailed(false); } }, () => { if (live) setFailed(true); }), 200);
    return () => { live = false; clearTimeout(t); };
  }, [key, again]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!note) return null;
  const fresh = got?.key === key, own = typedCode(q), rows = empty || !got ? [] : got.codes;
  // a code the list does not have, typed with its name: offered when the list has nothing for it, or cannot be reached
  const mine = own && (fresh ? !rows.some((r) => r.code.startsWith(own.code)) : failed) ? own : null;
  // the code with the same eye: "Z96.1 left eye" is not ticked while the note holds it for the right eye, and a press then changes the eye.
  // A code that names no eye is the one the note holds, whichever eye stands there: Enter must not take that eye away.
  const has = (d: Diagnosis) => note.billing.icd10_codes.some((c) => c.code === d.code && (d.eye === "NA" || c.eye === d.eye));
  const press = (d: Diagnosis) => { const on = has(d); w.upd((n) => { const rest = n.billing.icd10_codes.filter((c) => c.code !== d.code); return { ...n, billing: { ...n.billing, icd10_codes: on ? rest : rest.length < n.billing.icd10_codes.length ? n.billing.icd10_codes.map((c) => c.code === d.code ? d : c) : [...rest, d] } }; }); };
  // the second half of a double click is no press of its own
  const row = (d: Diagnosis) => <li key={d.code}><button className="dxrow" aria-pressed={has(d)} disabled={!editable || !fresh && d !== mine} onKeyDown={noRepeat} onClick={(e) => { if (e.detail < 2) press(d); }} data-testid="dx-offer" data-code={d.code}>
    <span className="tick" aria-hidden="true">{has(d) ? "✓" : "+"}</span><span className="what"><b className="code">{d.code}</b> {d.description}{got?.on_list?.includes(d.code) && <span className="muted small"> · on the problem list</span>}</span>{d.eye !== "NA" && <EyeB eye={d.eye} />}</button></li>;
  // Enter takes a code only when there is no doubt which one: a code of the list was typed, or one row is left. Typed faster than the list answers, it waits for it.
  const exact = !fresh || !q.trim() ? undefined : rows.find((r) => r.code.replace(".", "") === q.trim().toUpperCase().replace(".", "")), sure = exact ?? (fresh && q.trim() && rows.length === 1 && !mine ? rows[0] : null);
  const enter = useRef(""), box = useRef<HTMLDivElement>(null);
  useEffect(() => { if (fresh && enter.current === key && exact && !has(exact)) press(exact); if (fresh) enter.current = ""; }, [fresh, key]);   // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="dxpick" data-testid="dx-pick" ref={box}>
      <input id={id} type="search" autoComplete="off" value={q} disabled={!editable} placeholder="Search words or a code" aria-label="Search a diagnosis in words, or a code" data-testid="dx-search"
        onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => { if (e.key !== "Enter" || e.nativeEvent.isComposing) return; e.preventDefault(); if (e.repeat) return; if (!fresh) enter.current = key; else if (sure && !has(sure)) press(sure); }} />
      <ul className={fresh || mine ? "" : "old"} aria-label={q.trim() ? "Codes found" : "Codes for today's assessment"} aria-busy={!fresh && !empty}>
        {mine && row(mine)}
        {rows.slice(0, got?.named).map(row)}
        {got && rows.length > got.named && <>{/* what the assessment names comes first; the others are a press away, or found by typing */}
          {got.named > 0 && !q.trim() && all !== said ? <li className="near"><button className="link" aria-expanded={false} onClick={() => { const next = rows[got.named].code; setAll(said); requestAnimationFrame(() => box.current?.querySelector<HTMLElement>(`[data-code="${next}"]`)?.focus()); }} data-testid="dx-more">{rows.length - got.named} more codes</button></li> : rows.slice(got.named).map(row)}</>}
      </ul>
      {failed && !fresh && !empty ? <p className="bad small" role="alert">The code list could not be reached.{!mine && " A code typed with its name can still be used."} <button className="link" onClick={() => { setFailed(false); setAgain(again + 1); }}>Try again</button></p>
        : <p className="muted small" role="status">{empty ? "Write the assessment, or search." : fresh && !rows.length && !mine ? (q.trim() ? (icdFormatOk(q.trim().toUpperCase()) ? <>Not in the list of eye codes. To use it anyway, type its name after it.</> : "Nothing found. Try other words.") : "No match for this assessment. Search in words.") : ""}</p>}
    </div>);
}

const SIDES: [string, string][] = [["RT", "Right eye"], ["LT", "Left eye"], ["50", "Both eyes"]];

/** The visit code as a choice, and a procedure or test the draft missed. The names are the app's own (GET /billing-codes); a changed or added code goes to billing review. */
export function useBillingCodes(on: boolean): { can: BillingCodes | null; retry: (() => void) | null } {
  const [can, setCan] = useState<BillingCodes | null>(null), [failed, setFailed] = useState(false);
  useEffect(() => { if (!on || can || failed) return; let live = true; billingCodes().then((r) => { if (live) setCan(r); }, () => { if (live) setFailed(true); }); return () => { live = false; }; }, [on, can, failed]);
  return { can, retry: failed ? () => setFailed(false) : null };
}
export function VisitCode({ w, can }: { w: E; can: BillingCodes | null }) {
  const v = w.note!.billing.visit_code, all = can?.visit ?? [], known = all.some((c) => c.code === v.code);
  if (!w.editable || !all.length) return <><b className="code">{v.code}</b> {v.description}</>;
  return <select id="visit-code" data-testid="visit-code" aria-label="Visit code" value={v.code} onChange={(e) => { const c = all.find((x) => x.code === e.target.value); if (c) w.upd((n) => ({ ...n, billing: { ...n.billing, visit_code: { ...c, modifiers: c.code === "99024" ? [] : n.billing.visit_code.code === "99024" ? w.baseBilling?.visit_code.modifiers ?? [] : n.billing.visit_code.modifiers } } })); }}>
    {!known && <option value={v.code}>{v.code} · {v.description}</option>}{all.map((c) => <option key={c.code} value={c.code}>{c.code} · {c.description}</option>)}</select>;
}
/** Choosing only chooses: the arrow keys walk through a list too. The button behind it adds. */
export function AddService({ w, can, retry }: { w: E; can: BillingCodes | null; retry: (() => void) | null }) {
  const [proc, setProc] = useState<{ code: string; description: string } | null>(null), list = useRef<HTMLSelectElement>(null);
  if (w.editable && retry) return <p className="bad small" role="alert">The visit codes and procedures could not be loaded. <button className="link" onClick={retry}>Try again</button></p>;
  if (!w.editable || !can) return null;
  const b = w.note!.billing;
  const test = can.tests.some((t) => t.code === proc?.code), did = () => { setProc(null); list.current?.focus(); };
  return (
    <div className="rowx" data-testid="add-service">
      <select ref={list} value={proc?.code ?? ""} aria-label="Add a procedure or test" data-testid="add-service-code" onChange={(e) => setProc([...can.procedures, ...can.tests].find((c) => c.code === e.target.value) ?? null)}>
        <option value="">Add a procedure or test</option>
        <optgroup label="Procedures done today">{can.procedures.map((c) => <option key={c.code} value={c.code}>{c.code} · {c.description}</option>)}</optgroup>
        <optgroup label="Tests done today">{can.tests.filter((c) => !b.diagnostics.some((d) => d.code === c.code)).map((c) => <option key={c.code} value={c.code}>{c.code} · {c.description}</option>)}</optgroup></select>
      {proc && test && <button data-testid="add-service-test" onClick={() => { w.upd((n) => n.billing.diagnostics.some((d) => d.code === proc.code) ? n : { ...n, billing: { ...n.billing, diagnostics: [...n.billing.diagnostics, { ...proc, modifiers: [] }] } }); did(); }}>Add</button>}
      {proc && !test && <span role="group" aria-label={`${proc.description}: which eye?`} className="rowx">{SIDES.map(([m, say]) => <button key={m} disabled={sideTaken(b.procedures, proc.code, m)} data-testid={"add-service-" + m}
        onClick={() => { w.upd((n) => addProcedure(n, proc, m)); did(); }}>{say}</button>)}</span>}
    </div>);
}
