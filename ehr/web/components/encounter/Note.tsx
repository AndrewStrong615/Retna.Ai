"use client";
// Centre column: the physician's documentation. Review decisions first (what the server flagged), then Assessment and Plan,
// then the exam OD/OS. Each entry keeps its source reachable ("Source" shows the dictated words or your edit) without a
// badge on every row. Editing never resolves a warning: the physician confirms each one, and the server re-checks at Sign.
import { useState } from "react";
import { BLOCKING, EXAM, isEmpty, KIND_WORDS, type Findings, type Note } from "@/lib/encounter/model";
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

const FIELD_RX = /^[a-z_]+_(od|os)$|^(eom|assessment_text|plan_text)$/;
const STATE_WORDS: Record<string, string> = { confirmed: "Confirmed", reopened: "Changed since you confirmed: confirm again", checking: "Checking your latest edit…" };

export function NoteColumn({ w }: { w: E }) {
  const { note, baseline, setField, upd, editable, rows, noAssessment, openCount, decide, undecide, restore, checking, mode, review } = w;
  const [all, setAll] = useState(false);
  if (!note) return null;
  const flagged = new Set(rows.filter((r) => r.state !== "confirmed" && r.field).map((r) => r.field!));
  const exam = EXAM.filter(([k]) => all || note.findings[`${k}_od`] || note.findings[`${k}_os`] || flagged.has(`${k}_od`) || flagged.has(`${k}_os`));
  const edited = (k: string) => (note.findings[k] ?? null) !== (baseline[k] ?? null);
  const evidence = (f: string | null) => (f ? note.evidence.filter((e) => e.field === f).map((e) => e.quote).join(" | ") : "");
  const soft = w.softItems;
  const focus = (f: string | null, cat?: string) => { if (cat && cat !== "finding" && cat !== "alert") { const d = document.getElementById("extras") as HTMLDetailsElement | null; if (d) { d.open = true; d.scrollIntoView({ block: "center" }); } return; } const el = f ? document.getElementById("f-" + f) : null; if (el) (el as HTMLElement).focus(); };
  const total = rows.length;
  const left = openCount;
  const complete = !checking && left === 0 && mode !== "unknown";
  return (
    <div className="col-note" data-testid="note">
      <section className={"card " + (left ? "need" : "")} aria-labelledby="rv-h" data-testid="review">
        <div className="row between"><h2 id="rv-h" data-testid="review-title">{checking ? `Review (checking your latest edit…)` : left ? `Needs your review (${left})` : total ? "Review complete" : "Nothing flagged"}</h2>
          <span className="src" title="What produced this draft">{note.simulated ? "Simulated draft: keyword parser, not AI" : note.model} · draft v{note.draft_version}</span></div>
        {rows.map((r) => {
          const isF = !!r.field && FIELD_RX.test(r.field) && r.category === "finding", cur = r.field ? note.findings[r.field] : undefined, was = r.field ? baseline[r.field] : undefined;
          const changed = isF && r.field ? edited(r.field) : false;
          const done = r.state === "confirmed";
          const canAct = editable && !(mode === "on" && !(w.inSync && r.fingerprint));
          return (
          <div key={r.id} className={"rv " + (done ? "done" : "")} data-testid="review-item" data-open={!done} data-state={r.state} data-item={r.id}>
            <div><span className="kind">{KIND_WORDS[r.kind] ?? "Review"}</span> {r.field && <span className="src">{r.field.replace(/_/g, " ")}</span>}
              <div>{r.message}</div>
              {isF && <div className="muted">{changed ? <>Your entry: <b>{isEmpty(cur) ? "(empty)" : String(cur)}</b> · draft said: {isEmpty(was) ? "(nothing)" : String(was)}</> : <>Current: <b>{isEmpty(cur) ? "(empty)" : String(cur)}</b></>}</div>}
              {STATE_WORDS[r.state] && <div className={r.state === "reopened" ? "warn" : "muted"} data-testid="item-state">{STATE_WORDS[r.state]}{done && r.decision ? ` (${r.decision === "remove" ? "removed" : r.decision === "correct" ? "your correction" : "as dictated"})` : ""}</div>}
              {evidence(r.field) && <details className="why"><summary>Inspect evidence</summary>Dictated: “{evidence(r.field)}”</details>}</div>
            <div className="acts">
              {done ? <button onClick={() => undecide(r)} disabled={!editable} data-testid="undo-confirm">Undo</button> : <>
                {r.actions.includes(changed ? "correct" : "confirm") || r.actions.includes("confirm") ? <button className="primary" disabled={!canAct || r.state === "checking"} onClick={() => decide(r, changed ? "correct" : "confirm")} data-testid="confirm-item">{changed ? "Confirm my correction" : "Confirm as dictated"}</button> : null}
                {(isF || r.actions.includes("correct")) && <button disabled={!editable} onClick={() => focus(r.field, r.category)} data-testid="edit-item">{isF ? "Edit field" : "Edit below"}</button>}
                {isF && changed && <button disabled={!editable} onClick={() => restore(r.field!)} data-testid="restore-item">Restore draft value</button>}
                {r.actions.includes("remove") && r.category === "finding" && !isEmpty(cur) && <button disabled={!canAct} onClick={() => decide(r, "remove")} data-testid="remove-item">Remove this finding</button>}
              </>}
            </div>
          </div>); })}
        {noAssessment && <p className="warn" style={{ margin: "6px 0 0" }} data-testid="need-assessment">An assessment is required before signing.</p>}
        {mode === "off" && <p className="muted" style={{ margin: "6px 0 0", fontSize: 13 }}>The server cannot keep your draft yet, so confirmations are kept on this screen only and the server re-checks everything at Sign.</p>}
        {soft.map((i) => <p key={i.id} className="muted" style={{ margin: "4px 0 0" }}>{i.message}</p>)}
        {note.problems.map((p) => <p key={p} className="bad" style={{ margin: "6px 0 0" }}>Fix before signing: {p}</p>)}
        {complete && <span className="sr" data-testid="review-complete">complete</span>}
        {review && !checking && mode === "on" && left === 0 && total > 0 && <p className="ok" style={{ margin: "6px 0 0" }}>The server confirms nothing is left open.</p>}
      </section>

      <section className="card" aria-label="Assessment and plan">
        <div className="ap">
          {(["assessment_text", "plan_text"] as const).map((k) => (
            <div key={k}><label htmlFor={"f-" + k}>{k === "assessment_text" ? "Assessment" : "Plan"}</label>
              <textarea id={"f-" + k} className={edited(k) ? "edited" : ""} value={note.findings[k] ?? ""} disabled={!editable} onChange={(e) => setField(k, e.target.value)} onBlur={w.flush} />
              {(edited(k) || evidence(k)) && <Source k={k} note={note} baseline={baseline} edited={edited(k)} />}</div>))}
        </div>
        <div className="rowx" style={{ marginTop: 6 }}><label htmlFor="fu" style={{ margin: 0 }}>Follow-up</label>
          <input id="fu" style={{ flex: 1, minWidth: 180 }} value={note.follow_up ?? ""} placeholder="e.g. return 6 weeks" disabled={!editable} onChange={(e) => upd((n) => ({ ...n, follow_up: e.target.value || null }))} /></div>
      </section>

      <section className="card" aria-label="Examination">
        <div className="row between"><h2>Examination</h2><button className="link" onClick={() => setAll(!all)}>{all ? "Show dictated fields only" : "Show all exam fields"}</button></div>
        {exam.length === 0 && <p className="muted">No exam findings were dictated.</p>}
        <table className="exam"><thead><tr><th /><th><span className="eyeb od">OD</span> right</th><th><span className="eyeb os">OS</span> left</th></tr></thead>
          <tbody>{exam.map(([k, label, seg], n) => (
            <tr key={k}><td>{(n === 0 || exam[n - 1][2] !== seg) && <div className="src" style={{ margin: 0 }}>{seg}</div>}{label}</td>
              {["od", "os"].map((e) => { const key = `${k}_${e}`;
                return <td key={e}><input id={"f-" + key} value={note.findings[key] ?? ""} placeholder="not examined" disabled={!editable} aria-label={`${label} ${e.toUpperCase()}`}
                  className={flagged.has(key) ? "hot" : edited(key) ? "edited" : ""} onChange={(ev) => setField(key, ev.target.value)} onBlur={w.flush} />
                  {(edited(key) || evidence(key)) && <Source k={key} note={note} baseline={baseline} edited={edited(key)} />}</td>; })}
            </tr>))}</tbody></table>
        {note.findings.eom && <p><b>Motility:</b> {note.findings.eom}</p>}
      </section>

      <details className="card extras" id="extras"><summary>Orders, prescriptions and codes <span className="src">prepared from the plan; created when you sign</span></summary>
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
