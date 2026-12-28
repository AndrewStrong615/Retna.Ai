"use client";
import { shortcutBlocked } from "@/lib/keys";
// Centre column: the physician's documentation, in reading order.
//  1. Before signing: ONE list of what is left (the server's review items, clinical and billing requirements, a refused signature),
//     each with a direct way to fix it. It reads from the same readiness answer as the action bar, so the two never disagree.
//  2. Examination OD | OS: dictated fields first; an empty cell says "not examined", never looks like a normal finding.
//  3. Assessment and plan, follow-up.
//  4. Codes, orders and prescriptions (a one-line summary; opens by itself when a billing requirement needs it).
// Each entry keeps its source reachable ("Source": the dictated words or "edited by you") without a badge on every row. Editing never
// resolves a warning: the physician confirms each one, and the server re-checks at Sign.
import { Fragment, useEffect, useLayoutEffect, useRef, useState } from "react";
import { fileAgain, sayAgain, PLAN_LINE, planTasks, giveTasks, addWays, asksEye, billTest, TEST_DONE, TESTS, UNCHANGED, TAKEN_OVER, canPrescribe, dropDiagnosis, ADDED_WORDS, choiceOf, claimCodes, intoPlan, keepBoth, NOT_IN_DRAFT, canPick, EXAM, fileLines, GLASSES, isEmpty, planAdds, nowSays, planEnough, planSays, sayLine, stillAdded, KIND_WORDS, MEASURED, useNew as withNew, type Added, type ExamLine, type PlanTask, type Findings, type Note, type Writing, toldSays } from "@/lib/encounter/model";
import { LATERAL, askedSide, icdFormatOk, sideOk, type Req } from "@/lib/encounter/readiness";
import type { useEncounter } from "@/lib/encounter/useEncounter";
import { EYE } from "@/components/Shell";
import { dateWords, dueWords } from "@/lib/time";
import { DoneToday } from "@/components/Treatments";
import { editProcedure } from "@/lib/encounter/treatments";
import { startWriting, WriteRx } from "./WriteRx";
import { SameAgain } from "./SameAgain";
import { NotOffered, withDays } from "./Unchanged";
import { sameDrops } from "@/lib/encounter/unchanged";
import { AddService, DxPick, useBillingCodes, VisitCode } from "./Codes";
import { Menu, MenuItem } from "./Menu";
import { ExamDiffers } from "./ExamBeside";
import { EyeB } from "./Header";
import { AskedLine, type Answers } from "./AskedLine";
import "./signing.css";

type E = ReturnType<typeof useEncounter>;

// A one-line field that grows to show all of its text (an <input> cuts it off, and on a tablet there is no way to see the rest). Still one line of text:
// Enter does nothing, pasted line breaks become spaces.
const GROWS = typeof CSS !== "undefined" && CSS.supports?.("field-sizing", "content");
function Line({ value, onText, className = "", ...rest }: { value: string; onText: (v: string) => void } & Omit<React.TextareaHTMLAttributes<HTMLTextAreaElement>, "value" | "onChange">) {
  const ref = useRef<HTMLTextAreaElement>(null);
  const fit = () => { const el = ref.current; if (!el || GROWS) return; el.style.height = "auto"; el.style.height = el.scrollHeight + 2 + "px"; };
  useLayoutEffect(fit, [value]);
  useEffect(() => { if (GROWS) return; let w = 0; const ro = new ResizeObserver(([e]) => { if (e.contentRect.width !== w) { w = e.contentRect.width; fit(); } }); ro.observe(ref.current!); return () => ro.disconnect(); }, []);
  return <textarea ref={ref} rows={1} {...rest} className={"line " + className} value={value} onChange={(e) => onText(e.target.value.replace(/\s*[\r\n]+\s*/g, " "))}
    onPaste={(e) => { const t = e.clipboardData.getData("text/plain"); if (/[\r\n]/.test(t)) { e.preventDefault(); document.execCommand("insertText", false, t.replace(/[\r\n]+$/, "").replace(/\s*[\r\n]+\s*/g, " ")); } }}   // as typed: cursor and undo stay right
    onKeyDown={(e) => { if (e.key === "Enter" && !e.nativeEvent.isComposing) e.preventDefault(); }} />;
}

function Source({ k, note, baseline, edited }: { k: string; note: Note; baseline: Findings; edited: boolean }) {
  const q = note.evidence.filter((e) => e.field === k).map((e) => e.quote).join(" | ");
  return (
    <details className="why"><summary>Source</summary>
      {edited ? <>Edited by you{!isEmpty(baseline[k]) ? <>; the draft said “{baseline[k]}”</> : "; the draft had nothing here"}.</>
        : q ? <>Dictated: “{q}”</> : !isEmpty(baseline[k]) ? <>Draft (no dictated words matched)</> : <>Not dictated.</>}
    </details>);
}

const FIELD_RX = /^[a-z_]+_(od|os)$|^(eom|test_results|assessment_text|plan_text)$/;
const STATE_WORDS: Record<string, string> = { confirmed: "Confirmed", reopened: "Changed since you confirmed: confirm again", checking: "Checking your latest edit…" };
const GROUP_WORDS: Record<string, string> = { billing: "Billing", clinical: "Required", server: "Server", review: "Review", state: "" };
// list fields arrive as e.g. "procedures[67028-rt#1]": shown as "procedure 67028-RT"
const LIST = /^(procedures|diagnostics|medications|orders|diagnoses)\[([^\]#]+)(?:#\d+)?\]$/;
const label = (f: string) => f === "ambient.correction" ? "spoken correction" : LIST.test(f) ? f.replace(LIST, (_, k, v) => `${k === "diagnoses" ? "diagnosis" : k.replace(/s$/, "")} ${v.toUpperCase()}`) : f.replace(/_(od|os)$/, (_, e) => " " + e.toUpperCase()).replace(/_/g, " ");

const SPEAKING = "What you are saying now is not in this note yet.";
const New = () => <span className="newtag" title="Added to the note from what you said last">new</span>;
// one value on a button: short ones in full, a long one stands in the question above it
const brief = (v: unknown, or: string) => typeof v === "string" && v.length <= 26 ? `“${v}”` : or;

/** Asks the exam to show all its fields. */
const OPEN_EXAM = "aetheris-open-exam";

/** beside: the assistant is on, so one closed line says when today's exam reads differently from the last one. */
export function NoteColumn({ w, beside }: { w: E; beside?: boolean }) {
  const { note, baseline, setField, upd, editable } = w;
  const [all, setAll] = useState(false);
  useEffect(() => { const f = () => setAll(true); addEventListener(OPEN_EXAM, f); return () => removeEventListener(OPEN_EXAM, f); }, []);      // "Write it yourself" on a question about the exam
  const [sources, setSources] = useState(false);   // "Show sources" in the exam: one line per value, off by default to keep the grid dense
  const [codesOpen, setCodesOpen] = useState(false);
  const { can, retry } = useBillingCodes(codesOpen);
  const codesRef = useRef<HTMLDetailsElement>(null);
  const billingBlocked = w.readiness.blockers.some((b) => b.group === "billing" && b.fix !== "add_diagnosis");   // a missing diagnosis is picked in its own card
  useEffect(() => { if (billingBlocked) setCodesOpen(true); }, [billingBlocked]);   // a billing requirement opens the codes by itself (never closes them)
  if (!note) return null;
  const flagged = new Set(w.rows.filter((r) => r.state !== "confirmed" && r.field).map((r) => r.field!));
  const byTech = (k: string) => k === GLASSES && ["od", "os"].some((e) => w.enc?.findings?.[`${k}_${e}`]);      // measured before the doctor came in: signed as it stands, so it is shown
  const exam = EXAM.filter(([k]) => all || note.findings[`${k}_od`] || note.findings[`${k}_os`] || flagged.has(`${k}_od`) || flagged.has(`${k}_os`) || byTech(k));
  const edited = (k: string) => (note.findings[k] ?? null) !== (baseline[k] ?? null);
  // what the words added last brought in, while it stands there as it came
  const came = (k: string) => !!note.added?.fields.includes(k) && !edited(k);
  const cameLine = (list: Added["lines"][number]["list"], x: any) => note.added?.lines.some((a) => a.list === list && a.say === sayLine(list, x)) ? <New /> : null;
  // hover text for an exam value: where it came from (the dictated words, or "edited by you")
  const lastWords = w.enc?.context?.last_exam?.findings;
  const then = (k: string) => !lastWords || String(lastWords[k] ?? "").trim().startsWith(String(note.findings[k] ?? "").trim()) ? w.review?.unchanged?.[k] : undefined;      // taken over from the last exam by a press: the day it was described (not beside a word that is being changed)
  const srcText = (k: string) => then(k) ? `Unchanged since ${dateWords(then(k))}: taken over from the last exam` : edited(k) ? `Edited by you${isEmpty(baseline[k]) ? "; the draft had nothing here" : `; the draft said “${baseline[k]}”`}`
    : note.evidence.filter((e) => e.field === k).map((e) => `Dictated: “${e.quote}”`).join(" | ") || (isEmpty(note.findings[k]) ? "Empty in this note" : "From the draft");
  const problems: any[] = (w.enc?.context?.problems ?? []).filter((p: any) => p.code && icdFormatOk(p.code) && !note.billing.icd10_codes.some((c) => c.code === p.code));
  const codeLine = [...claimCodes(note.billing), ...note.billing.icd10_codes.map((c) => c.code)].join(" · ");
  // vision and eye pressure stand on the eye cards above; here only when the dictation said another number: then both are shown as a question
  const tech = w.enc?.findings ?? {};
  const iopRow = (flagged.has("iop_od") || flagged.has("iop_os")) && <tr><th scope="row">Eye pressure</th>{["od", "os"].map((e) => {
    const t = tech[`iop_${e}`], q = note.evidence.find((x) => x.field === `iop_${e}`)?.quote, said = q?.match(/(\d{1,2})(?!.*\d)/)?.[1] ?? w.rows.find((r) => r.field === `iop_${e}`)?.message.match(/dictated (\d{1,2})/i)?.[1];
    const ask = flagged.has(`iop_${e}`) && said && String(said) !== String(t);
    return <td key={e} className="ro">{isEmpty(t) ? <span className="missing">not recorded</span> : ask ? <span className="hl r" title={`Technician measured ${t}; you dictated ${said}`}>{t} or {said}?</span> : `${t} mmHg`}</td>; })}</tr>;
  const vision = MEASURED.filter(([k]) => k !== "iop" && (flagged.has(`${k}_od`) || flagged.has(`${k}_os`))).map(([k, lab]) => <tr key={k}><th scope="row">{lab}</th>{["od", "os"].map((e) => {
    const t = tech[`${k}_${e}`], ask = w.rows.find((r) => r.state !== "confirmed" && r.field === `${k}_${e}`);
    return <td key={e} className="ro">{isEmpty(t) ? <span className="missing">not recorded</span> : ask ? <span className="hl r" title={ask.message}>{t}?</span> : t}</td>; })}</tr>);
  const measured = vision.length > 0 || !!iopRow;
  const drops = sameDrops(note.findings.plan_text, w.enc?.context?.medications, note.medications, note.findings.assessment_text);
  // beside today's glasses numbers: what the technician measured, and the last signed ones
  const lastGlasses = w.enc?.context?.last_refraction;
  const besideGlasses = (e: string) => { const t = tech[`${GLASSES}_${e}`], was = lastGlasses?.[e];
    return <div className="muted small" data-testid={`glasses-${e}`}>{t && t !== note.findings[`${GLASSES}_${e}`] && <div>Technician today: <b>{t}</b></div>}{was && <div>Last time: {was} · {dateWords(lastGlasses.on)}{lastGlasses.corrected ? `, ${lastGlasses.corrected}` : ""}{lastGlasses.amended ? ", note amended later" : ""}</div>}</div>; };
  return (
    <div className="note" data-testid="note">
      <section className="sec" aria-labelledby="ex-h" data-testid="exam">
        <div className="sechead"><h2 id="ex-h">Exam</h2><Menu label="Exam: what is shown" testId="exam-menu"><MenuItem on={all} onClick={() => setAll(!all)} id="exam-all">Show every exam field</MenuItem>
          <MenuItem on={sources} onClick={() => setSources(!sources)} data-testid="toggle-sources">Show the words it came from</MenuItem></Menu></div>
        {exam.length === 0 && <p className="muted">No exam findings in this note yet.</p>}
        {(exam.length > 0 || measured) && <table className="exam"><thead><tr><th scope="col"><span className="sr">Structure</span></th><th scope="col">Right · <EyeB eye="OD" /></th><th scope="col">Left · <EyeB eye="OS" /></th></tr></thead>
          <tbody>{vision}{iopRow}{exam.map(([k, lab, seg], n) => (<Fragment key={k}>
            {(n === 0 || exam[n - 1][2] !== seg) && <tr className="seg"><th colSpan={3} scope="rowgroup">{seg}</th></tr>}
            <tr><th scope="row">{lab}</th>
              {["od", "os"].map((e) => { const key = `${k}_${e}`, empty = isEmpty(note.findings[key]);
                return <td key={e} className={empty ? "empty" : ""}><div className="val"><Line id={"f-" + key} value={note.findings[key] ?? ""} placeholder={k !== GLASSES ? "not examined" : tech[key] ? "as the technician measured" : "not measured"} disabled={!editable} aria-label={`${lab} ${e.toUpperCase()}`}
                  className={flagged.has(key) ? "hot" : edited(key) ? "edited" : ""} onText={(v) => setField(key, v)} onBlur={w.flush} title={srcText(key)} />{then(key) && note.findings[key] && <span className="muted small since" data-testid={`since-${key}`}>since {dateWords(then(key))}</span>}</div>{came(key) && <New />}{k === GLASSES && besideGlasses(e)}
                  {sources && (edited(key) || note.evidence.some((x) => x.field === key)) && <Source k={key} note={note} baseline={baseline} edited={edited(key)} />}</td>; })}
            </tr></Fragment>))}</tbody></table>}
        {(all || note.findings.eom) && <div className="fu"><label htmlFor="f-eom" className="flabel">Motility</label>
          <Line id="f-eom" value={note.findings.eom ?? ""} placeholder="not examined" disabled={!editable} className={edited("eom") ? "edited" : ""} onText={(v) => setField("eom", v)} onBlur={w.flush} title={srcText("eom")} /></div>}
        {(all || note.findings[TESTS]) && <div className="fu"><label htmlFor={"f-" + TESTS} className="flabel">Tests</label>
          <Line id={"f-" + TESTS} value={note.findings[TESTS] ?? ""} placeholder="no test results" disabled={!editable} className={edited(TESTS) ? "edited" : ""} onText={(v) => setField(TESTS, v)} onBlur={w.flush} title={edited(TESTS) ? srcText(TESTS) : "As dictated"} />{came(TESTS) && <New />}</div>}
        {beside && w.enc && <ExamDiffers enc={w.enc} note={note.findings} review={w.review} />}
      </section>

      <section className="sec" aria-labelledby="ap-h">
        <div className="sechead"><h2 id="ap-h">Assessment &amp; plan</h2></div>
        <div className="ap">
          {(["assessment_text", "plan_text"] as const).map((k) => (
            <div key={k}><label htmlFor={"f-" + k} className="flabel">{k === "assessment_text" ? "Assessment" : "Plan"}</label>{note.added?.fields.includes(k) && <New />}
              <textarea id={"f-" + k} className={(edited(k) ? "edited " : "") + (k === "assessment_text" && w.readiness.blockers.some((b) => b.fix === "assessment") ? "hot" : "")} value={note.findings[k] ?? ""}
                placeholder={k === "assessment_text" ? "No assessment yet" : "No plan yet"} disabled={!editable} onChange={(e) => setField(k, e.target.value)} onBlur={w.flush} />
              {k === "plan_text" && drops && editable && <div className="muted small samedrops" data-testid="same-drops">On the list: {drops.list.join(" · ")} <button className="mini" onClick={() => { setField(k, drops.plan); w.flush(); }}>Write {drops.list.length > 1 ? "them" : "it"} in the plan</button></div>}
              {(edited(k) || note.evidence.some((x) => x.field === k)) && <Source k={k} note={note} baseline={baseline} edited={edited(k)} />}</div>))}
        </div>
        <div className="fu"><label htmlFor="fu" className="flabel">Follow-up</label>{note.added?.fields.includes("follow_up") && <New />}
          <Line id="fu" value={note.follow_up ?? ""} placeholder="e.g. return 6 weeks" disabled={!editable} onText={(v) => upd((n) => ({ ...n, follow_up: v || null }))} onBlur={w.flush} /></div>
        {(w.enc?.context?.recalls ?? []).length > 0 && <div className="recalls" role="group" aria-label="Follow-ups due">
          <span className="flabel">Follow-ups due</span>
          {w.enc.context.recalls.map((r: any) => <label key={r.recall_id} className="tick"><input type="checkbox" disabled={!editable} checked={!!w.fulfil?.has(r.recall_id)}
            onChange={() => { const g = new Set(w.fulfil ?? []); g.has(r.recall_id) ? g.delete(r.recall_id) : g.add(r.recall_id); w.setFulfil(g); }} />
            <span>{r.reason || "follow-up"} <span className={"src" + (dueWords(r, w.enc.context.alerts).late ? " late" : "")}>{dueWords(r, w.enc.context.alerts).say}</span> · Completed by this visit</span></label>)}</div>}
      </section>

      <DoneToday note={note} upd={upd} editable={editable} past={w.enc?.context?.treatments} />

      <details ref={codesRef} className={"sec extras" + (billingBlocked ? " need" : "")} id="extras" data-testid="codes" open={codesOpen} onToggle={(e) => setCodesOpen((e.target as HTMLDetailsElement).open)}>
        <summary><span className="sumt">Codes, orders and prescriptions</span>
          <span className="sumv">{codeLine || "no codes"}{note.medications.length ? ` · ${note.medications.length} Rx` : ""}{note.orders.length ? ` · ${note.orders.length} order${note.orders.length > 1 ? "s" : ""}` : ""}</span>
          {billingBlocked && <span className="chip warn">needs a fix</span>}</summary>
        <p className="muted small">Prepared from the plan; created when you sign. Codes are suggestions checked by the coding rules; a changed code sends the claim to billing review.</p>

        <h3>Diagnoses (ICD-10)</h3>
        {note.billing.icd10_codes.length === 0 && <p className="warn" data-testid="no-dx">No diagnosis code. A claim needs at least one.</p>}
        <table className="codes"><tbody>
          {note.billing.icd10_codes.map((d, i) => <tr key={"x" + i}><td className="code">{d.code}{!icdFormatOk(d.code) && <span className="chip bad">not ICD-10</span>}</td><td>{d.description}{cameLine("icd10_codes", d)}</td><td>{d.eye && d.eye !== "NA" ? <EyeB eye={d.eye} /> : ""}</td>
            <td><button className="link" disabled={!editable} onClick={() => upd((n) => ({ ...n, billing: { ...n.billing, icd10_codes: n.billing.icd10_codes.filter((_, j) => j !== i) } }))} data-testid="remove-dx" aria-label={`Remove ${d.code}`}>Remove</button></td></tr>)}
        </tbody></table>
        {editable && <div className="adddx" role="group" aria-label="Add a diagnosis code">
          {problems.length > 0 && <HistoryPicks problems={problems} w={w} />}
          {codesOpen && <DxPick w={w} id="dx-more" />}
        </div>}

        <h3>Visit and procedures</h3>
        <table className="codes"><tbody>
          <tr><td colSpan={2}><VisitCode w={w} can={can} /></td><td className="muted">visit</td><td /></tr>
          {note.billing.procedures.map((p, i) => <tr key={"p" + i}><td className="code">{p.code}</td><td>{p.description}</td>
            <td><select id={`proc-side-${i}`} value={sideValue(p.modifiers)} aria-label={`Laterality modifier for ${p.code}, line ${i + 1}`} disabled={!editable} onChange={(e) => upd((n) => editProcedure(n, i, e.target.value ? [e.target.value] : []))}>
              <option value="">no modifier</option><option value="RT">-RT</option><option value="LT">-LT</option><option value="50">-50</option>
                {sideValue(p.modifiers) === "mixed" && <option value="mixed" disabled>{p.modifiers.map((m) => "-" + m).join(" ")} (choose one)</option>}</select></td>
            <td><button className="link" disabled={!editable} onClick={() => upd((n) => editProcedure(n, i, null))}>Remove</button></td></tr>)}
          {note.billing.diagnostics.map((d, i) => <tr key={"d" + i}><td className="code">{d.code}</td><td>{d.description}</td><td className="muted">imaging</td>
            <td><button className="link" disabled={!editable} onClick={() => upd((n) => ({ ...n, billing: { ...n.billing, diagnostics: n.billing.diagnostics.filter((_, j) => j !== i) } }))}>Remove</button></td></tr>)}
        </tbody></table>
        <AddService w={w} can={can} retry={retry} />
        {note.billing.ncci_flags.map((x) => <p key={x} className="warn small">NCCI: {x} (the claim will go to billing review)</p>)}

        <h3>Prescriptions and orders</h3>
        {note.medications.map((m, i) => (
          <div key={"m" + i} className="rowx"><span className="chip">{m.refill ? "Refill" : "Rx"}</span>{cameLine("medications", m)}
            <Line style={{ flex: 2, minWidth: 140 }} value={m.name} aria-label="Medication" disabled={!editable} onText={(v) => upd((n) => ({ ...n, medications: n.medications.map((x, j) => j === i ? { ...x, name: v, refill: undefined } : x) }))} />
            <select style={{ width: 84 }} value={m.eye} aria-label="Eye" disabled={!editable} onChange={(e) => upd((n) => ({ ...n, medications: n.medications.map((x, j) => j === i ? { ...x, eye: e.target.value, refill: undefined } : x) }))}>{["OD", "OS", "OU", "NA"].map((x) => <option key={x}>{x}</option>)}</select>
            <Line style={{ flex: 2, minWidth: 140 }} value={m.sig} aria-label="Directions" disabled={!editable} onText={(v) => upd((n) => ({ ...n, medications: n.medications.map((x, j) => j === i ? { ...x, sig: v, refill: undefined } : x) }))} />
            <button className="link" disabled={!editable} onClick={() => upd((n) => ({ ...n, medications: n.medications.filter((_, j) => j !== i) }))}>Remove</button></div>))}
        {note.orders.map((o, i) => <div key={"o" + i} className="rowx"><span className="chip">{o.kind}</span><span style={{ flex: 1 }}>{o.title}{cameLine("orders", o)}</span>{EYE(o.eye)}
          <button className="link" disabled={!editable} onClick={() => upd((n) => ({ ...n, orders: n.orders.filter((_, j) => j !== i) }))}>Remove</button></div>)}
        {note.medications.length > 0 && <p className="muted small">Prescriptions are compared with the allergies and diseases on the chart and those said today, from drug labels. Not compared: doses, and most pairs of drugs.</p>}
        {!note.medications.length && !note.orders.length && <p className="muted small">No orders or prescriptions drafted.</p>}
        <details><summary className="muted small">What was sent for structuring (de-identified)</summary><pre style={{ whiteSpace: "pre-wrap" }}>{note.sent_to_llm}</pre>{!!note.told?.length && <p className="small" data-testid="note-told">{toldSays(note.told, note)}</p>}</details>
      </details>
    </div>
  );
}

// ---- Before signing ------------------------------------------------------------------------------------------------------------
// Rendered beside the note (the margin of the paper, 2026-12-18 redesign), so it computes its own inputs and opens the codes section
// (details#extras, controlled by NoteColumn through onToggle) through the DOM.
/** go: put the words said after the note was made into it (a running microphone is stopped first); live: words may still arrive; waiting: on its way. */
export type Adding = { go: () => void; live: boolean; unclear: boolean; waiting: boolean };   // unclear = the dictated words still hold an open question

type Form = { writing: Writing | null; setWriting: (v: Writing | null) => void; /** the open questions, answered in words (lib/assistant/useAnswers.ts) */ answers: Answers };
export function NoteReview({ w, add, ...form }: { w: E; add: Adding } & Form) {
  const { note } = w;
  if (!note) return null;
  const problems: any[] = (w.enc?.context?.problems ?? []).filter((p: any) => p.code && icdFormatOk(p.code) && !note.billing.icd10_codes.some((c) => c.code === p.code));
  const missingBase = (w.baseBilling?.icd10_codes ?? []).filter((b) => !note.billing.icd10_codes.some((c) => c.code === b.code));
  const picks = problems.filter((p) => !missingBase.some((b) => b.code === p.code));
  const onCodes = (focus = "extras") => {
    const d = document.getElementById("extras") as HTMLDetailsElement | null;
    if (d && !d.open) d.open = true;
    setTimeout(() => { d?.scrollIntoView({ block: "center" }); (document.getElementById(focus) as HTMLElement | null)?.focus(); }, 30);
  };
  return <ReviewPanel w={w} add={add} {...form} onCodes={onCodes} problems={picks} missingBase={missingBase} />;
}

// Does the field hold what was said? Its words, without the structure and the eye in front ("Macular right eye intermediate drusen" / "intermediate drusen, no fluid").
const held = (name: string, field: string, said: string) => { const f = field.toLowerCase(), w = said.toLowerCase().split(/[\s,;]+/).filter(Boolean); return !!f && (w.every((x) => name.split("_").includes(x)) || w.length > 1 && f.includes(w.at(-1)!) && w.slice(-2).every((x) => f.includes(x))); };
// What the server noticed and does not ask about. Words dictated and filed nowhere are left out here only when a question above quotes them already, or when their exam field holds them since.
const unasked = (soft: { field: string | null; message: string }[], rows: { message: string }[], put: (k: string) => string) => [...new Set(soft.flatMap((i) => {
  const said = i.message.match(/dictated \("(.+)"\) but not in the note$/)?.[1];
  return said && i.field && held(i.field, put(i.field), said) ? [] : !said ? i.message.replace(/^[a-z]+(?:_[a-z]+)+: /, "") : rows.some((r) => r.message.includes(said)) ? [] : `Also dictated, not in the note: “${said}”`;
}))];

// Findings that were dictated and are not in the note, as the server understood them: structure, eye and words exactly as one press files them. A line whose
// eye was not said clearly asks for it and stays out until one is picked; what could not be placed is quoted below.
const EYES = [["OD", "Right"], ["OS", "Left"], ["OU", "Both"]] as const;
function ExamLines({ lines, rest, eyes, pick, disabled, last }: { last?: string; lines: ExamLine[]; rest: string[]; eyes: (string | undefined)[]; pick: (i: number, eye: string) => void; disabled: boolean }) {
  const tests = lines[0]?.structure === TESTS || !!last;      // these words may speak against the result: read them before pressing
  return <>
    {lines.length > 0 && <ul className="xlines" data-testid="exam-lines">{lines.map((l, i) => { const name = EXAM.find(([k]) => k === l.structure)?.[1] ?? (l.structure === TESTS ? "Test" : "Motility");
      return <li key={i} data-structure={l.structure}><span className="where">{name} {l.eye && <EyeB eye={l.eye} />}</span><span className="what">{l.words}{last && (!l.since ? <span className="muted small"> · today</span> : l.since !== last && <span className="muted small"> · since {dateWords(l.since)}</span>)}{l.instead && <span className="muted small"> instead of {l.instead}</span>}{l.said && l.said !== lines[i - 1]?.said && <span className="muted small said">“{l.said}”</span>}</span>
        {!l.eye && <span className="eyes" role="group" aria-label={`${name}, ${l.words}: which eye?`}>{EYES.filter(([e]) => canPick(l).includes(e)).map(([e, say]) =>
          <button key={e} aria-pressed={eyes[i] === e} disabled={disabled} onClick={() => pick(i, e)}>{say}</button>)}</span>}</li>; })}</ul>}
    {rest.length > 0 && <div className={tests ? "small" : "muted small"} data-testid="exam-rest">{tests ? <b>Also said: </b> : lines.length > 0 && "Not placed, for you to write: "}{rest.map((q) => last && /^The visit of \d/.test(q) ? withDays(q) : last ? `“${withDays(q)}”` : `“${q}”`).join(" · ")}</div>}
  </>;
}

/** Lines of the plan that nobody is told about: who would get each one, and with several of them a button for each. */
function PlanLines({ tasks, give, disabled }: { tasks: PlanTask[]; give: (ts: PlanTask[]) => void; disabled: boolean }) {
  return <ul className="xlines" data-testid="plan-lines">{tasks.map((t) => <li key={t.words}><span className="where">{t.who[0].toUpperCase() + t.who.slice(1)}</span><span className="what">{t.words}</span>
    {tasks.length > 1 && <span className="eyes"><button disabled={disabled} onClick={() => give([t])} aria-label={`Make a task for the ${t.who}: ${t.words}`}>Make this task</button></span>}</li>)}</ul>;
}

/** Right / Left / Both. `on`: the one that is chosen. */
const EyePick = ({ on, pick, disabled, about }: { on?: string; pick: (eye: string) => void; disabled: boolean; about: string }) =>
  <span className="eyes" role="group" aria-label={`${about}: which eye?`} data-testid="eye-pick">{EYES.map(([e, say]) => <button key={e} aria-pressed={on === e} disabled={disabled} onClick={() => pick(e)}>{say}</button>)}</span>;
/** The side of one procedure line, where the note asks for it: the press writes it, nothing else. */
function SidePick({ at, w }: { at: number; w: E }) {
  const p = w.note?.billing.procedures[at];
  return !p ? null : <EyePick about={p.description || p.code} disabled={!w.editable} pick={(e) => { w.upd((n) => { const c = n.billing.procedures[at]; return c?.code !== p.code ? n : editProcedure(n, at, [...c.modifiers.filter((m) => !["RT", "LT", "50"].includes(m)), { OD: "RT", OS: "LT", OU: "50" }[e]!]); }); w.flush(); }} />;
}

function ReviewPanel({ w, add, onCodes, problems, missingBase, writing, setWriting, answers }: Form & { w: E; add: Adding; onCodes: (focus?: string) => void; problems: any[]; missingBase: { code: string; description: string; eye: string }[] }) {
  // keys 1, 2, 3 press the first, second, third button of the first open review card (the hint is drawn next to each button)
  useEffect(() => {
    let last = 0;
    const key = (e: KeyboardEvent) => {
      if (!/^[1-3]$/.test(e.key) || shortcutBlocked(e)) return;   // not while typing, in a dialog or while signing
      if (e.repeat || e.timeStamp - last < 300) return;           // a key hit twice by mistake would answer the next card as well
      last = e.timeStamp;
      const b = document.querySelectorAll<HTMLButtonElement>('[data-testid=review] .rv:nth-child(1 of [data-open=true]) .acts:not(.writerx .acts) button')[Number(e.key) - 1];
      if (b && !b.disabled) { e.preventDefault(); b.click(); }
    };
    addEventListener("keydown", key); return () => removeEventListener("keydown", key);
  }, []);
  const [offRow, setOffRow] = useState<Record<string, boolean>>({});      // "same plan": a row the physician ticked or took out, by the question and the row
  const [eyeOf, setEyeOf] = useState<Record<string, string | undefined>>({});   // the eye picked for a dictated line, by its words
  const { note, baseline, rows, decide, undecide, restore, checking, mode, review, editable, readiness } = w;
  if (!note) return null;
  const edited = (k: string) => (note.findings[k] ?? null) !== (baseline[k] ?? null);
  const evidence = (f: string | null) => (f ? note.evidence.filter((e) => e.field === f).map((e) => e.quote).join(" | ") : "");
  const focus = (f: string | null, cat?: string) => { if (f?.startsWith("diagnoses[") || cat && cat !== "finding" && cat !== "alert") { onCodes("extras"); return; } const el = f ? document.getElementById("f-" + f) : null; if (el) { (el as HTMLElement).focus(); el.scrollIntoView({ block: "center" }); } };
  // an exam finding is written in the exam: all its fields are opened; the cursor goes into one only when the structure and the eye are known
  const toExam = (l?: ExamLine, field?: string | null) => {
    const b = document.querySelector<HTMLElement>("[data-testid=exam-menu]"), eye = l?.eye ?? (l?.eyes?.length === 1 ? l.eyes[0] : null), k = field?.match(/\[(.+)\]/)?.[1], row = l?.structure ?? EXAM.find(([x]) => x === k)?.[0];
    dispatchEvent(new Event(OPEN_EXAM));
    setTimeout(() => { if (l && (l.structure === "eom" || l.structure === TESTS)) focus(l.structure); else if (row && eye) focus(`${row}_${eye === "OS" ? "os" : "od"}`); else { b?.focus(); (row ? document.getElementById(`f-${row}_od`) : b)?.scrollIntoView({ block: row ? "center" : "start" }); } }, 30); };
  const left = w.openCount, total = rows.length;
  const reqs = readiness.blockers.filter((b) => b.group !== "review" && b.group !== "state");
  // still speaking, nothing written down yet: the button is there already, so one forgotten sentence is "speak, then add"
  const speaking: Req[] = add.live && w.canAdd && !reqs.some((b) => b.fix === "dictation") ? [{ id: "clinical:dictated_more", group: "clinical", fix: "dictation", message: SPEAKING }] : [];
  const now = note.added && !w.saidMore && !add.live && stillAdded(note, baseline);      // while more is being said, the last addition is old news
  const came = now ? [...now.fields.map((k) => label(k.replace(/_text$/, ""))), ...now.lines] : [];
  // the form stands in the card it came from; one asked for in the signing window, or whose card is gone meanwhile, on top
  const form = (r?: (typeof rows)[number]) => writing && <WriteRx v={writing} set={setWriting} note={note} item={r} disabled={!editable} file={(make) => { w.upd((n) => make(n) ?? n); w.flush(); }} />;
  const inCard = (r: (typeof rows)[number]) => writing?.item === r.id && r.state !== "confirmed" && !!r.write;
  const complete = !checking && left === 0 && mode !== "unknown";
  const rejected = w.sign.status === "rejected" ? w.sign : null;
  const title = checking ? "Review (checking your latest edit…)" : left ? <>Needs you <span className="n">{left}</span></> : reqs.length + speaking.length ? `Before signing: ${reqs.length + speaking.length} to fix` : total ? "Review complete" : "Nothing flagged";
  const needDx = reqs.find((b) => b.fix === "add_diagnosis");
  const calm = !checking && !left && !reqs.length && !rejected && !readiness.recheck.length;
  return (
    <section className={"sec review " + (left || reqs.length ? "need" : calm ? "calm" : "")} aria-labelledby="rv-h" data-testid="review" id="before-signing">
      <div className="sechead"><h2 id="rv-h" data-testid="review-title">{title}</h2>
        <span className="src" title={"What produced this draft: " + (note.simulated ? "a keyword parser, not AI" : note.model)}>{note.simulated ? "Simulated draft · not AI" : "AI draft · from dictation"} · v{note.draft_version}</span></div>
      {calm && !speaking.length && <p className="muted small" style={{ margin: 0 }}>{total ? "Every flagged item is confirmed." : "The draft raised nothing to confirm."} {review && mode === "on" ? "The server confirms nothing is left open." : ""}</p>}
      {(came.length > 0 || now && note.added!.nothing && w.justAdded) && <p className="came" role="status" data-testid="added">
        {came.length ? <><b>Added to the note:</b> {came.join(" · ")}</> : <>Nothing new in “{note.added!.words}”: the note says it already.</>}</p>}
      {!answers.asked && (answers.done || answers.say) && <AskedLine a={answers} open={left} />}
      {writing && !rows.some(inCard) && form()}
      {rows.map((r) => {
        const isF = !!r.field && FIELD_RX.test(r.field) && r.category === "finding", cur = r.field ? note.findings[r.field] : undefined, was = r.field ? baseline[r.field] : undefined;
        const changed = isF && r.field ? edited(r.field) : false;
        const done = r.state === "confirmed";
        const drop = dropDiagnosis(note, r);
        const pick = choiceOf(note, r), fresh = pick && withNew(note, pick), both = pick && keepBoth(note, pick), plan = intoPlan(note, r), later = !!pick || r.code?.includes(ADDED_WORDS), still = pick && planSays(note, pick);
        const here = pick && nowSays(note, pick);      // null: that line is gone or was changed by hand meanwhile
        // another check asks about the words added last: "Confirm as dictated" would not say which of the two
        const quotes = [...r.message.matchAll(/[“"]([^”"]{6,})[”"]/g)].some((m) => note.added?.words.includes(m[1]));
        // the same procedure for the other side is usually a second one, not a correction
        const two = !!both && pick.list === "procedures";
        const tests = r.field === "findings[tests]" && r.kind === "uncertain", testsOdd = r.field === "findings[tests]" && !tests, same = r.field === UNCHANGED && !!r.last, bill = r.code === TEST_DONE ? r.test : undefined, glasses = r.field === GLASSES, otherwise = glasses ? r.message.match(/ but the note says (.*?)(?: \(.*\))?$/)?.[1] : undefined,      // the note holds other numbers than the dictation
          words = glasses && !otherwise ? planAdds(note, r.rest ?? []) : null, whyNot = glasses && r.message.match(/(?:not in the note|but the note says .*?) \((.*)\)$/)?.[1];      // "axis 190: an axis is 1 to 180"
        const lines = r.lines ?? [], ek = (i: number) => [note.draft_version, r.id, lines[i].structure, lines[i].words, lines.slice(0, i).filter((l) => l.structure === lines[i].structure && l.words === lines[i].words).length].join(" "),
          eyes = lines.map((l, i) => canPick(l).find((e) => e === eyeOf[ek(i)])),   // a pick counts only while that eye is still on offer
           ready = lines.filter((l, i) => l.eye ?? eyes[i]).length;
        const again = r.again, ak = (i: number) => [note.draft_version, r.message, again!.rows[i].label].join(" "), ticked = again?.rows.map((x, i) => offRow[ak(i)] ?? x.on) ?? [], those = again?.rows.filter((_, i) => ticked[i]) ?? [];
        const doubted = again?.doubt || (tests || same) && !!(r.rest?.length || r.also?.length);      // something else was said about this result: read it first, no answer is highlighted
        const rx = !pick && canPrescribe(r), ask = !pick && !done && asksEye(r, w.transcript), eyeKey = `${note.draft_version} ${r.id} ${r.message}`, eye = ask ? eyeOf[eyeKey] : undefined;
        const write = !pick && !rx && r.write?.length ? r.write : null;      // no sure line: the physician writes it, from the words
        const code = askedSide(r.message), side = code && LATERAL.includes(code) ? note.billing.procedures.findIndex((p) => p.code === code && !sideOk(p.modifiers)) : -1;      // a procedure without its side: only the side answers that
        const jobs = planTasks(note, r), give = (ts: PlanTask[]) => { w.upd((n) => giveTasks(n, ts)); w.flush(); };
        const enough = !pick && planEnough(note, r);      // the plan says it already: nothing to add, only to agree
        const canAct = editable && !(mode === "on" && !(w.inSync && r.fingerprint));
        const bothB = both && <button className={fresh && !two ? "" : "primary"} disabled={!canAct} onClick={() => w.take(r, (n) => keepBoth(n, pick))} data-testid="keep-both">{pick.old && here !== null ? "Keep both" : "Add the new one"}</button>;
        const leave = side >= 0 ? null : r.actions.includes(changed ? "correct" : "confirm") || r.actions.includes("confirm") ? <button className={(r.code === NOT_IN_DRAFT || r.code === PLAN_LINE || again || glasses || tests || testsOdd || bill || drop || later || lines.length > 0) && !enough || rx || write ? "" : "primary"} disabled={!canAct || r.state === "checking"} onClick={() => decide(r, changed ? "correct" : "confirm")} data-testid="confirm-item">{fresh || both ? here === null || !here ? "The note is right" : `Keep ${brief(here, "what the note says")}` : changed ? "Confirm my correction" : later ? "The note is right" : enough ? "Keep as plan text only" : otherwise ? "Keep the note as it is" : bill ? "Not on the claim" : r.code === PLAN_LINE ? "Nobody needs to be told" : r.code === NOT_IN_DRAFT || again || glasses || tests || r.field === UNCHANGED ? "Leave it out" : drop ? `Keep ${drop.code}` : r.field === TAKEN_OVER ? "Keep as it is" : r.kind === "alert" ? "Seen, keep it" : testsOdd ? "Keep as it is" : quotes ? "Keep as it is" : "Confirm as dictated"}</button> : null;
        const edit = r.field === "assessment_text" && r.kind === "required"
                  ? <button className="primary" disabled={!editable} onClick={() => focus("assessment_text", "finding")} data-testid="fix-assessment">Write assessment</button>
                  : !drop && !rx && !write && !bill && !again && r.code !== PLAN_LINE && side < 0 && !(later && !isF) && (isF || r.actions.includes("correct")) && <button disabled={!editable} onClick={() => (tests || testsOdd ? toExam({ structure: TESTS, eye: null, words: "" }) : r.field === UNCHANGED || r.field === TAKEN_OVER ? toExam() : glasses ? toExam({ structure: GLASSES, eye: lines[0]?.eye ?? "OD", words: "" }) : r.code === NOT_IN_DRAFT && !isF ? /^findings/.test(r.field ?? "") ? toExam(lines[0], r.field) : focus("plan_text") : focus(r.field, r.category))} data-testid="edit-item">{isF ? "Edit field" : lines.length || glasses || r.field === UNCHANGED ? "Write it yourself" : r.field === TAKEN_OVER ? "Edit the exam" : "Edit below"}</button>;   // a dictated finding: "Leave it out" stands last, so that key 1 twice files and then writes, never dismisses
        return (
          <div key={r.id} className={"rv " + (done ? "done" : answers.asked === r.id ? "asked" : "")} data-kind={r.kind} data-testid="review-item" data-open={!done} data-state={r.state} data-item={r.id}>
            <div className="rvbody"><span className="kind">{KIND_WORDS[r.kind] ?? "Review"}</span>
              {(() => { // a short title (what), then the reason in grey: "IOP OS" / "dictated 24, technician measured 21"
                const k = r.message.indexOf(": "), head = k > 0 && k < 60 ? r.message.slice(0, k) : "", body = head ? r.message.slice(k + 2) : r.message;
                const title = head && r.field && head.toLowerCase() === r.field.toLowerCase() ? label(r.field) : head || (r.field ? label(r.field) : "");
                if (same && !done) return <><div className="msg" data-testid="unchanged">You said: {[...r.message.matchAll(/"([^"]+)"/g)].map((m) => `“${m[1]}”`).join(" and ")}</div>
                  <div className="small">{lines.some((l) => l.since) ? <>The exam of <b>{dateWords(r.last!.on)}</b>{r.last!.provider && `, ${r.last!.provider}`}. Nothing is in the note before you press.</> : <>{(r.out ?? []).some((o) => !o.why.startsWith("today:")) ? "Not filled in" : "Nothing can be offered"} from the exam of <b>{dateWords(r.last!.on)}</b>{(r.out ?? []).some((o) => !o.why.startsWith("today:")) && ": what does it look like today?"}</>}</div>
                  <ExamLines last={r.last!.on} lines={lines} rest={r.rest ?? []} eyes={eyes} disabled={!canAct} pick={(i, e) => setEyeOf((m) => ({ ...m, [ek(i)]: m[ek(i)] === e ? undefined : e }))} />
                  {!!r.also?.length && <div className="muted small" data-testid="also-today">Also today: {r.also.map((q) => `“${withDays(q)}”`).join(" · ")}</div>}
                  <NotOffered out={r.out ?? []} /></>;
                if (lines.length + (r.rest?.length ?? 0) > 0 && !done) return <><div className="msg">{otherwise ? "Glasses numbers: the note says something else" : `${glasses ? "Glasses numbers" : tests ? "Test result" : "Exam"}: said, not in the note yet`}</div>{otherwise && <div className="small" data-testid="glasses-otherwise">In the note: <b>{otherwise}</b></div>}{glasses && whyNot && <div className="warn small">{whyNot}</div>}<ExamLines lines={lines} rest={r.rest ?? []} eyes={eyes} disabled={!canAct}
                  pick={(i, e) => setEyeOf((m) => ({ ...m, [ek(i)]: m[ek(i)] === e ? undefined : e }))} /></>;
                if (again && !done) return <SameAgain v={again} said={[...r.message.matchAll(/"([^"]+)"/g)].map((m) => m[1])} ticked={ticked} disabled={!canAct} tick={(i) => setOffRow((m) => ({ ...m, [ak(i)]: !ticked[i] }))} />;
                if (r.code === PLAN_LINE && !done && r.tasks) return <><div className="msg">In the plan, but nobody is told</div><PlanLines tasks={jobs} give={give} disabled={!canAct} /></>;
                return <>{title && <div className="msg">{title.charAt(0).toUpperCase() + title.slice(1)}</div>}<div className={title ? "body" : "msg"}>{withDays(body.charAt(0).toUpperCase() + body.slice(1))}</div></>;
              })()}
              {pick && !done && (!r.message.includes(`"${pick.say}"`) || !r.message.includes(`"${here}"`)) && <div className="muted small" data-testid="both-values">In the note now: <b>{here === null ? "that line was changed or removed" : here || "(nothing)"}</b> · said: <b>{pick.say}</b></div>}
              {still && !done && <div className="warn small" data-testid="plan-says">{pick.plan_new && fresh ? <>The plan would then say “{pick.plan_new}” instead of “{still}”</> : <>The plan still says: “{still}”</>}</div>}
              {(ask || side >= 0) && !done && <div className="which" data-testid="which-eye"><span className="small">Which eye?{side >= 0 && note.billing.procedures.filter((p) => p.code === code && sideOk(p.modifiers)).map((p) => ` The other one: ${({ RT: "right", LT: "left", "50": "both" } as Record<string, string>)[p.modifiers.find((m) => /^(RT|LT|50)$/.test(m))!]}.`)}</span>{side >= 0 ? <SidePick at={side} w={w} />
                : <EyePick about={r.message.split(":")[0]} on={eye} disabled={!canAct} pick={(e) => setEyeOf((m) => ({ ...m, [eyeKey]: m[eyeKey] === e ? undefined : e }))} />}</div>}
              {isF && !pick && <div className="muted small">{changed ? <>Your entry: <b>{isEmpty(cur) ? "(empty)" : String(cur)}</b> · draft said: {isEmpty(was) ? "(nothing)" : String(was)}</> : <>Current: <b>{isEmpty(cur) ? "(empty)" : String(cur)}</b></>}</div>}
              {STATE_WORDS[r.state] && <div className={r.state === "reopened" ? "warn small" : "muted small"} data-testid="item-state">{STATE_WORDS[r.state]}{done && r.decision ? ` (${r.decision === "remove" ? "removed" : r.decision === "correct" ? "your correction" : r.kind === "alert" ? "seen, kept" : "as dictated"})` : ""}</div>}
              {evidence(r.field) && <details className="why"><summary>Inspect evidence</summary>Dictated: “{evidence(r.field)}”</details>}</div>
            {inCard(r) ? form(r) : <div className={r.code === NOT_IN_DRAFT && (/^procedures/.test(r.field ?? "") && !enough || rx || write) || bill || doubted ? "acts even" : "acts"}>
              {/* No answers before the server has read the words: they may be other ones, in another order, and "Prescribe" would come up where a finger is on its way to "Keep". */}
              {done ? <button onClick={() => undecide(r)} disabled={!editable} data-testid="undo-confirm">Undo</button> : (r.code === NOT_IN_DRAFT || r.code === PLAN_LINE) && mode !== "off" && !r.fingerprint ? <span className="muted small">Reading the words…</span> : <>
                {lines.length > 0 && <button className={doubted ? "" : "primary"} disabled={!canAct || !ready} onClick={() => { w.upd((n) => fileLines(n, lines, eyes)); w.flush(); setEyeOf({}); }} data-testid="file-lines">{ready === 0 ? "Choose the eye first" : `Put ${ready === 1 ? "1 line" : ready + " lines"} in the ${glasses || tests ? "note" : "exam"}`}</button>}
                {!!again?.rows.length && <button className={doubted ? "" : "primary"} disabled={!canAct || !those.length} onClick={() => w.take(r, (n) => fileAgain(n, those))} data-testid="file-again">{sayAgain(those)}</button>}
                {jobs.length > 0 && <button className="primary" disabled={!canAct} onClick={() => give(jobs)} data-testid="make-tasks">{jobs.length > 1 ? `Make all ${jobs.length} tasks` : `Make a task for the ${jobs[0].who}`}</button>}
                {bill && <button disabled={!canAct} onClick={() => { w.upd((n) => billTest(n, bill)); w.flush(); }} data-testid="bill-test">Add {bill.code} to the claim</button>}
                {words && <button disabled={!canAct} onClick={() => { w.upd((n) => planAdds(n, r.rest ?? []) ?? n); w.flush(); }} data-testid="words-into-plan">Add to plan text only</button>}
                {two && bothB}
                {fresh && <button className={two ? "" : "primary"} disabled={!canAct} onClick={() => w.take(r, (n) => withNew(n, pick))} data-testid="use-new">Use {brief(pick.new, "the new one")}</button>}
                {!two && bothB}
                {still && !pick.plan_new && <button disabled={!editable} onClick={() => focus("plan_text", "finding")} data-testid="edit-plan">Edit the plan</button>}
                {plan && <button disabled={!canAct} onClick={() => w.take(r, (n) => intoPlan(n, r))} data-testid="into-plan">Add to plan text only</button>}
                {write && <button disabled={!canAct || !!writing} onClick={() => setWriting(startWriting(write, r.id))} data-testid="write-it">Write the prescription</button>}
                {enough && !rx && leave}
                {!pick && addWays(note, r, w.transcript, eye).map((a, i) => <button key={i} className={enough || rx || write || /^procedures/.test(r.field ?? "") ? "" : "primary"} disabled={!canAct || a.wait} onClick={() => { w.upd((n) => addWays(n, r, w.transcript, eye).find((x) => x.label === a.label)?.note ?? n); w.flush(); }} data-testid="add-dictated">{a.label}</button>)}
                {side >= 0 && <button disabled={!editable} onClick={() => onCodes("extras")} data-testid="open-codes">Open codes</button>}
                {later && !pick && !plan && r.code?.includes(ADDED_WORDS) && !isF && <button disabled={!editable} onClick={() => onCodes("extras")} data-testid="open-lists">Edit orders and prescriptions</button>}
                {drop && <button className={r.kind === "laterality" ? "" : "primary"} disabled={!canAct} onClick={() => { w.upd((n) => dropDiagnosis(n, r)?.note ?? n); w.flush(); }} data-testid="drop-dx">Remove {drop.code}</button>}
                {r.rest ? <>{edit}{leave}</> : <>{(!enough || rx) && leave}{edit}</>}
                {isF && changed && <button disabled={!editable} onClick={() => restore(r.field!)} data-testid="restore-item">Restore draft value</button>}
                {r.actions.includes("remove") && r.category === "finding" && !isEmpty(cur) && <button disabled={!canAct} onClick={() => decide(r, "remove")} data-testid="remove-item">Remove this finding</button>}
              </>}
            </div>}
            {!done && answers.asked === r.id && <AskedLine a={answers} open={left} />}
          </div>); })}
      {[...speaking, ...reqs].filter((b) => b !== needDx && !(rejected && b.group === "server")).map((b, i, all) => <Requirement key={b.id} b={b} w={w} add={add} onCodes={onCodes} answers={answers}
        recheckShown={!!rejected || all.slice(0, i).some((x) => x.fix === "recheck")} />)}
      <Diagnosis key={note.draft_version} need={needDx} w={w} problems={problems} missingBase={missingBase} />
      {rejected && <div className="rejected" role="alert" data-testid="sign-rejected"><b>The server did not sign this note.</b>
        {rejected.code === "review_required" ? <span> {rejected.problems?.length ?? 0} review item{rejected.problems?.length === 1 ? " is" : "s are"} still open (listed above).</span>
          : <ul>{rejected.problems?.map((p) => <li key={p}>{p}</li>)}</ul>}
        {readiness.blockers.some((b) => b.fix === "recheck") && editable && <button className="link" onClick={w.recheckAtSign} data-testid="recheck">Nothing to change here: check again when I sign</button>}</div>}
      {readiness.recheck.map((r) => <p key={r.id} className="muted small" data-testid="recheck-item">Reported for an earlier version, checked again when you sign: {r.message}</p>)}
      {mode === "off" && <p className="muted small" style={{ margin: "6px 0 0" }} title="This server does not keep working drafts yet: confirmations live on this screen and the server re-checks everything at Sign.">Kept on this screen until you sign; the server re-checks at Sign.</p>}
      {unasked(w.softItems, rows, (k) => isEmpty(baseline[k]) ? note.findings[k] ?? "" : "").map((line) => <p key={line} className="muted small" style={{ margin: "4px 0 0" }} data-testid="unasked">{line}</p>)}
      {complete && <span className="sr" data-testid="review-complete">complete</span>}
    </section>);
}

// The one billing requirement that is fixed right here: the matches for today's assessment stand ready, one press takes one. The card stays after the first
// press (ticked), so a second diagnosis is one press too and nothing jumps under the pointer; a new draft starts afresh.
function Diagnosis({ need, w, problems, missingBase }: { need?: Req; w: E; problems: any[]; missingBase: { code: string; description: string; eye: string }[] }) {
  const [open, setOpen] = useState(!!need);
  useEffect(() => { if (need) setOpen(true); }, [need]);
  if (!need && !(open && w.editable)) return null;
  const said = w.note?.findings.assessment_text;
  return (
    <div className="rv dxcard" data-testid={need ? "requirement" : "dx-card"} data-group="billing" data-fix="add_diagnosis">
      <div className="rvbody">{need ? <><span className="kind billing">Billing</span><div className="msg">{need.message}</div></> : <div className="sechead"><b>Diagnosis codes</b><button className="link" onClick={() => setOpen(false)} data-testid="dx-close">Done</button></div>}
        <div className="muted small" data-testid="today-assessment">Today's assessment: {said ? <q>{said}</q> : <i>not written yet</i>}</div>
        <DxPick w={w} id="dx-search" />
        {need && missingBase.length > 0 && <button className="primary" disabled={!w.editable} onClick={w.restoreDiagnoses} data-testid="restore-dx" title="Codes the draft made from today's dictation, which you removed">Restore {missingBase.map((d) => d.code).join(", ")} <span className="origin">· today's draft</span></button>}
        {problems.length > 0 && <HistoryPicks problems={problems} w={w} />}</div>
    </div>);
}

function Requirement({ b, w, add, onCodes, recheckShown, answers }: { answers: Answers; b: Req; w: E; add: Adding; onCodes: (focus?: string) => void; recheckShown: boolean }) {
  const ed = w.editable;
  return (
    <div className={"rv req" + (answers.asked === b.id ? " asked" : "")} data-item={b.id} data-testid="requirement" data-group={b.group} data-fix={b.message === SPEAKING ? "speaking" : b.fix}>
      <div className="rvbody"><span className={"kind " + b.group}>{GROUP_WORDS[b.group]}</span><div className="msg">{b.message}</div>
        {b.fix === "modifier" && b.field?.startsWith("procedure:") && <div className="which"><span className="small">Which eye?</span><SidePick at={+b.field.slice(10)} w={w} /></div>}
        {b.fix === "dictation" && w.addError && <div className="bad small" role="alert" data-testid="add-error">{w.addError}</div>}
      </div>
      <div className="acts">
        {b.fix === "assessment" && <button className="primary" disabled={!ed} onClick={() => { const el = document.getElementById("f-assessment_text"); el?.focus(); el?.scrollIntoView({ block: "center" }); }} data-testid="fix-assessment">Write assessment</button>}
        {b.fix === "dictation" && w.canAdd && w.correcting && <span className="small" data-testid="more-correct">The correction stands ready beside your words.</span>}
        {b.fix === "dictation" && w.canAdd && !w.correcting && <button className="primary" disabled={!ed || add.unclear} title={add.unclear ? "First answer the questions under the dictated text" : undefined} onClick={add.go} data-testid="more-add">{add.waiting ? "Adding…" : "Add to the note"}</button>}
        {b.fix === "dictation" && b.message !== SPEAKING && <>
          {!w.fromRecording && <button className={w.canAdd ? "link" : "primary"} disabled={!ed} onClick={() => { const el = document.querySelector<HTMLButtonElement>("[data-testid=structure]"); if (el) { el.scrollIntoView({ block: "center" }); el.click(); } else if (!w.corrections || w.stay || confirm("This makes a new draft and replaces your corrections.")) void w.structure(); }} data-testid="more-again">Make the note again</button>}
          <button disabled={!ed} onClick={w.leaveOut} data-testid="more-out">{w.changed ? "Keep the note as it is" : w.fromRecording ? "Done with these words" : "Leave these words out"}</button></>}
        {b.fix === "codes" && <button disabled={!ed} onClick={() => onCodes("extras")} data-testid="open-codes">Open codes</button>}
        {b.fix === "modifier" && !b.field?.startsWith("procedure:") && <button disabled={!ed} onClick={() => onCodes("extras")} data-testid="open-codes">Open codes</button>}
        {b.fix === "recheck" && !recheckShown && <button disabled={!ed} onClick={w.recheckAtSign} data-testid="recheck">Dealt with: check again when I sign</button>}
      </div>
      {answers.asked === b.id && <AskedLine a={answers} open={w.openCount} />}
    </div>);
}

// Diagnoses from the patient's PROBLEM LIST are history (recorded at earlier visits), not today's assessment. They are never
// ranked or suggested as "the" fix (no clinical matching here); they sit behind one click, each labelled with when it was
// recorded, and adding one takes a second, deliberate step that says it must apply to TODAY's visit.
// the select shows the line's real modifiers: one side, none, or a combination that is not a single side (never just the first)
const sideValue = (mods: string[]) => mods.length === 0 ? "" : mods.length === 1 && ["RT", "LT", "50"].includes(mods[0]) ? mods[0] : "mixed";

function HistoryPicks({ problems, w }: { problems: any[]; w: E }) {
  const [open, setOpen] = useState(false), [sel, setSel] = useState<any | null>(null);
  const ed = w.editable;
  if (!open) return <button className="link small" disabled={!ed} onClick={() => setOpen(true)} data-testid="history-open" aria-expanded={false}>Choose from the problem list ({problems.length}, earlier visits)</button>;
  return (
    <div className="history" role="group" aria-label="Problem list diagnoses from earlier visits">
      <div className="muted small">Problem list · recorded at earlier visits, not today's assessment</div>
      <ul>{problems.map((p) => <li key={p.problem_id}><button className={"pick" + (sel?.problem_id === p.problem_id ? " on" : "")} aria-pressed={sel?.problem_id === p.problem_id} disabled={!ed}
        onClick={() => setSel(sel?.problem_id === p.problem_id ? null : p)} data-testid="pick-dx">{p.code} · {p.description}{p.eye && p.eye !== "NA" ? ` ${p.eye}` : ""} <span className="origin">· recorded {String(p.recorded_at ?? "").slice(0, 10) || "earlier"}</span></button></li>)}</ul>
      {sel && <div className="confirmh" data-testid="history-confirm"><span>Add <b>{sel.code}</b> only if today's assessment supports it.</span>
        <button className="primary" disabled={!ed} onClick={() => { w.addDiagnosis({ code: sel.code, description: sel.description, eye: sel.eye ?? "NA" }, "history"); setSel(null); setOpen(false); }} data-testid="confirm-history-dx">It applies today: add {sel.code}</button>
        <button className="link" onClick={() => setSel(null)} data-testid="cancel-history-dx">Cancel</button></div>}
      {!sel && <button className="link small" onClick={() => setOpen(false)}>Close</button>}
    </div>);
}
