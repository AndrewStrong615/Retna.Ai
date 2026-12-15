"use client";
// Centre column: the physician's documentation. Review decisions first (what the server flagged), then Assessment and Plan,
// then the exam OD/OS. Each entry keeps its source reachable ("Source" shows the dictated words or your edit) without a
// badge on every row. Editing never resolves a warning: the physician confirms each one, and the server re-checks at Sign.
import { useState } from "react";
import { BLOCKING, EXAM, isEmpty, itemId, KIND_WORDS, type Findings, type Item, type Note } from "@/lib/encounter/model";
import type { useEncounter } from "@/lib/encounter/useEncounter";
import { EYE } from "@/components/Shell";

type E = ReturnType<typeof useEncounter>;

function Source({ k, note, baseline, edited }: { k: string; note: Note; baseline: Findings; edited: boolean }) {
  const q = note.evidence.filter((e) => e.field === k).map((e) => e.quote).join(" | ");
  return (
    <details className="why"><summary>Source</summary>
      {edited ? <>Edited by you{!isEmpty(baseline[k]) ? <>; the draft said “{baseline[k]}”</> : "; the draft had nothing here"}.</>
        : q ? <>Dictated: “{q}”</> : !isEmpty(baseline[k]) ? <>Draft (no dictated words matched)</> : <>Not dictated.</>}
    </details>);
}

export function NoteColumn({ w }: { w: E }) {
  const { note, baseline, ack, toggle, setField, upd, editable, live, openAlerts, noAssessment, cleared } = w;
  const [all, setAll] = useState(false);
  if (!note) return null;
  const flagged = new Set(live.filter((i) => !ack.has(itemId(i))).map((i) => i.field));
  const rows = EXAM.filter(([k]) => all || note.findings[`${k}_od`] || note.findings[`${k}_os`] || flagged.has(`${k}_od`) || flagged.has(`${k}_os`));
  const edited = (k: string) => (note.findings[k] ?? null) !== (baseline[k] ?? null);
  const items: (Item & { id: string; blocking: boolean })[] = [
    ...note.review.map((i) => ({ ...i, id: itemId(i), blocking: BLOCKING.includes(i.kind) && !cleared(i) })),
    ...note.alerts.filter((a) => a.severity === "stop").map((a) => ({ kind: "alert", field: null, message: a.message, id: a.id, blocking: true }))];
  const need = items.filter((i) => i.blocking);
  const evidence = (f: string | null) => (f ? note.evidence.filter((e) => e.field === f).map((e) => e.quote).join(" | ") : "");
  const left = need.filter((i) => !ack.has(i.id)).length + (noAssessment ? 1 : 0);
  return (
    <div className="col-note" data-testid="note">
      <section className={"card " + (left ? "need" : "")} aria-labelledby="rv-h" data-testid="review">
        <div className="row between"><h2 id="rv-h">{left ? `Needs your review (${left})` : need.length ? "Review complete" : "Nothing flagged"}</h2>
          <span className="src" title="What produced this draft">{note.simulated ? "Simulated draft: keyword parser, not AI" : note.model} · draft v{note.draft_version}</span></div>
        {need.map((i) => (
          <div key={i.id} className={"rv " + (ack.has(i.id) ? "done" : "")} data-testid="review-item" data-open={!ack.has(i.id)}>
            <div><span className="kind">{KIND_WORDS[i.kind] ?? "Alert"}</span> {i.field && <span className="src">{i.field.replace(/_/g, " ")}</span>}
              <div>{i.message}</div>{evidence(i.field) && <q>Dictated: “{evidence(i.field)}”</q>}</div>
            <label className="row" style={{ color: "inherit", gap: 8, fontSize: 15 }}>
              <input type="checkbox" style={{ width: 26, minHeight: 26 }} checked={ack.has(i.id)} disabled={!editable} onChange={() => toggle(i.id)} aria-label={`Confirm: ${i.message}`} /> {ack.has(i.id) ? "Confirmed" : "Confirm"}</label>
          </div>))}
        {noAssessment && <p className="warn" style={{ margin: "6px 0 0" }} data-testid="need-assessment">An assessment is required before signing.</p>}
        {items.filter((i) => !i.blocking).map((i) => <p key={i.id} className="muted" style={{ margin: "4px 0 0" }}>{i.message}</p>)}
        {note.problems.map((p) => <p key={p} className="bad" style={{ margin: "6px 0 0" }}>Fix before signing: {p}</p>)}
      </section>

      <section className="card" aria-label="Assessment and plan">
        <div className="ap">
          {(["assessment_text", "plan_text"] as const).map((k) => (
            <div key={k}><label htmlFor={k}>{k === "assessment_text" ? "Assessment" : "Plan"}</label>
              <textarea id={k} className={edited(k) ? "edited" : ""} value={note.findings[k] ?? ""} disabled={!editable} onChange={(e) => setField(k, e.target.value)} />
              {(edited(k) || evidence(k)) && <Source k={k} note={note} baseline={baseline} edited={edited(k)} />}</div>))}
        </div>
        <div className="rowx" style={{ marginTop: 6 }}><label htmlFor="fu" style={{ margin: 0 }}>Follow-up</label>
          <input id="fu" style={{ flex: 1, minWidth: 180 }} value={note.follow_up ?? ""} placeholder="e.g. return 6 weeks" disabled={!editable} onChange={(e) => upd((n) => ({ ...n, follow_up: e.target.value || null }))} /></div>
      </section>

      <section className="card" aria-label="Examination">
        <div className="row between"><h2>Examination</h2><button className="link" onClick={() => setAll(!all)}>{all ? "Show dictated fields only" : "Show all exam fields"}</button></div>
        {rows.length === 0 && <p className="muted">No exam findings were dictated.</p>}
        <table className="exam"><thead><tr><th /><th><span className="eyeb od">OD</span> right</th><th><span className="eyeb os">OS</span> left</th></tr></thead>
          <tbody>{rows.map(([k, label, seg], n) => (
            <tr key={k}><td>{(n === 0 || rows[n - 1][2] !== seg) && <div className="src" style={{ margin: 0 }}>{seg}</div>}{label}</td>
              {["od", "os"].map((e) => { const key = `${k}_${e}`;
                return <td key={e}><input value={note.findings[key] ?? ""} placeholder="not examined" disabled={!editable} aria-label={`${label} ${e.toUpperCase()}`}
                  className={flagged.has(key) ? "hot" : edited(key) ? "edited" : ""} onChange={(ev) => setField(key, ev.target.value)} />
                  {(edited(key) || evidence(key)) && <Source k={key} note={note} baseline={baseline} edited={edited(key)} />}</td>; })}
            </tr>))}</tbody></table>
        {note.findings.eom && <p><b>Motility:</b> {note.findings.eom}</p>}
      </section>

      <details className="card extras"><summary>Orders, prescriptions and codes <span className="src">prepared from the plan; created when you sign</span></summary>
        {note.medications.map((m, i) => (
          <div key={"m" + i} className="rowx"><span className="chip">Rx</span>
            <input style={{ flex: 2, minWidth: 140 }} value={m.name} aria-label="Medication" disabled={!editable} onChange={(e) => upd((n) => ({ ...n, medications: n.medications.map((x, j) => j === i ? { ...x, name: e.target.value } : x) }))} />
            <select style={{ width: 84 }} value={m.eye} aria-label="Eye" disabled={!editable} onChange={(e) => upd((n) => ({ ...n, medications: n.medications.map((x, j) => j === i ? { ...x, eye: e.target.value } : x) }))}>{["OD", "OS", "OU", "NA"].map((x) => <option key={x}>{x}</option>)}</select>
            <input style={{ flex: 2, minWidth: 140 }} value={m.sig} aria-label="Directions" disabled={!editable} onChange={(e) => upd((n) => ({ ...n, medications: n.medications.map((x, j) => j === i ? { ...x, sig: e.target.value } : x) }))} />
            <button className="link" disabled={!editable} onClick={() => upd((n) => ({ ...n, medications: n.medications.filter((_, j) => j !== i) }))}>Remove</button></div>))}
        {note.orders.map((o, i) => <div key={"o" + i} className="rowx"><span className="chip">{o.kind}</span><span style={{ flex: 1 }}>{o.title}</span>{EYE(o.eye)}
          <button className="link" disabled={!editable} onClick={() => upd((n) => ({ ...n, orders: n.orders.filter((_, j) => j !== i) }))}>Remove</button></div>)}
        {!note.medications.length && !note.orders.length && <p className="muted">No orders or prescriptions drafted.</p>}
        <h3 style={{ marginTop: 10 }}>Codes (suggested; checked by the coding rules)</h3>
        <table><tbody>
          <tr><td><b>{note.billing.visit_code.code}</b></td><td>{note.billing.visit_code.description}</td><td>visit</td><td /></tr>
          {note.billing.procedures.map((p, i) => <tr key={"p" + i}><td><b>{p.code}</b></td><td>{p.description}</td>
            <td><select value={p.modifiers[0] ?? ""} aria-label="Laterality modifier" disabled={!editable} onChange={(e) => upd((n) => ({ ...n, billing: { ...n.billing, procedures: n.billing.procedures.map((x, j) => j === i ? { ...x, modifiers: e.target.value ? [e.target.value] : [] } : x) } }))}>
              <option value="">no modifier</option><option value="RT">-RT</option><option value="LT">-LT</option><option value="50">-50</option></select></td>
            <td><button className="link" disabled={!editable} onClick={() => upd((n) => ({ ...n, billing: { ...n.billing, procedures: n.billing.procedures.filter((_, j) => j !== i) } }))}>Remove</button></td></tr>)}
          {note.billing.diagnostics.map((d, i) => <tr key={"d" + i}><td><b>{d.code}</b></td><td>{d.description}</td><td>imaging</td>
            <td><button className="link" disabled={!editable} onClick={() => upd((n) => ({ ...n, billing: { ...n.billing, diagnostics: n.billing.diagnostics.filter((_, j) => j !== i) } }))}>Remove</button></td></tr>)}
          {note.billing.icd10_codes.map((d, i) => <tr key={"x" + i}><td><b>{d.code}</b></td><td>{d.description}</td><td>ICD-10 {d.eye}</td>
            <td><button className="link" disabled={!editable} onClick={() => upd((n) => ({ ...n, billing: { ...n.billing, icd10_codes: n.billing.icd10_codes.filter((_, j) => j !== i) } }))}>Remove</button></td></tr>)}
        </tbody></table>
        {note.billing.ncci_flags.map((x) => <p key={x} className="warn">NCCI: {x} (the claim will go to billing review)</p>)}
        <details><summary className="muted">What was sent for structuring (de-identified)</summary><pre style={{ whiteSpace: "pre-wrap" }}>{note.sent_to_llm}</pre></details>
      </details>
    </div>
  );
}
