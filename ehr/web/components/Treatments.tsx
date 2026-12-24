"use client";
// Treatments given (injections, lasers): what this note will record, what the physician needs at the door, and the chart's own list.
import { dateWords } from "@/lib/time";
import { useId, useState } from "react";
import { api, errText } from "@/lib/api";
import { byEye, daysBetween, details, doneToday, drugMissing, drugOffers, drugSaid, EYE_WORDS, isInjection, NEEDS_DRUG, span, what, type Done, type Given, type Quote } from "@/lib/encounter/treatments";
import type { Note } from "@/lib/encounter/model";
import { day, EYE } from "./Shell";

const DRUGS = ["aflibercept 2 mg (Eylea)", "aflibercept 8 mg (Eylea HD)", "faricimab (Vabysmo)", "bevacizumab (Avastin)", "ranibizumab (Lucentis)", "brolucizumab (Beovu)",
  "pegcetacoplan (Syfovre)", "avacincaptad pegol (Izervay)", "triamcinolone (Triesence)", "dexamethasone implant (Ozurdex)", "fluocinolone implant (Iluvien)"];
const NAMES = ["Intravitreal injection", "Panretinal laser (PRP)", "Focal laser", "Laser trabeculoplasty (SLT)", "Laser iridotomy", "YAG capsulotomy", "Cataract surgery", "Vitrectomy"];

export const setTreatment = (n: Note, i: number, v: Partial<Done>): Note => ({ ...n, treatments: details(doneToday(n).map((r, j) => (j === i ? { ...r, ...v } : r))) });

// The signing window's question for one injection: a button per drug that was named, or any other one typed in. Pressed again, the answer is taken back.
export function DrugQuestion({ row, heard, quotes, past, onDrug, onDone }: { row: Done; heard?: string[]; quotes?: Quote[]; past?: Given[]; onDrug: (drug: string | null) => void; onDone: () => void }) {
  const list = useId(), [offers] = useState(() => drugOffers(row, heard, past, quotes)),   // as it was when the question appeared: the chart may be read again behind it, and a button never changes under a finger
    [typing, setTyping] = useState(!offers.length), [text, setText] = useState("");
  // A typed name counts when the field is left (pressing Sign leaves it) or at Enter: half a name is never kept, also when the browser itself is left for a moment.
  const typed = () => { if (!document.hasFocus()) return; const d = drugSaid(text); if (d !== row.drug) { onDrug(d); onDone(); } };
  return (
    <div className="ask" role="group" aria-label={`Which drug: ${row.name}, ${EYE_WORDS[row.eye]}`} data-testid={`ask-drug-${row.eye}`}>
      <span className="q"><b>{row.name}</b> {EYE(row.eye)} Which drug?</span>
      <span className="answers">
        {offers.map(({ drug, last }) => <button key={drug} aria-pressed={!typing && row.drug === drug} onClick={(e) => { if (e.detail > 1) return; setTyping(false); onDrug(!typing && row.drug === drug ? null : drug); onDone(); }}>{drug}{last && <span className="small"> · as on {day(last)}</span>}</button>)}
        {typing ? <><datalist id={list}>{DRUGS.map((d) => <option key={d} value={d} />)}</datalist>
          <input list={list} value={text} placeholder="Name of the drug" aria-label={`Drug, ${row.name} ${row.eye}`} maxLength={120} onChange={(e) => setText(e.target.value)} onBlur={typed}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.nativeEvent.isComposing) typed(); }} autoFocus={offers.length > 0} /></>
          : <button onClick={() => { setTyping(true); setText(""); onDrug(null); }}>Another…</button>}
      </span>
    </div>);
}

// In the note: one line per eye and procedure. The procedure and its eye come from the codes below; the drug is the one thing a code cannot say.
export function DoneToday({ note, upd, editable, past }: { note: Note; upd: (fn: (n: Note) => Note) => void; editable: boolean; past?: Given[] }) {
  const list = useId(), rows = doneToday(note);
  if (!rows.length) return null;
  const set = (i: number, v: Partial<Done>) => upd((n) => setTreatment(n, i, v));
  return (
    <section className="sec donetoday" aria-label="Done today" data-testid="done-today">
      <div className="sechead"><h2>Done today</h2></div>
      <datalist id={list}>{DRUGS.map((d) => <option key={d} value={d} />)}</datalist>
      {rows.map((r, i) => {
        const needs = NEEDS_DRUG.includes(r.code), offers = drugOffers(r, note.drugs_heard, past, note.drug_quotes);
        return <div key={`${r.code}${r.eye}${i}`} className="rowx"><span style={{ minWidth: 150 }}><b>{r.name}</b> {EYE(r.eye)}</span>
          {needs && <><input list={list} value={r.drug ?? ""} placeholder="Which drug was it?" className={r.drug ? "" : "hot"} aria-label={`Drug, ${r.name} ${r.eye}`} disabled={!editable} maxLength={120}
              onChange={(e) => set(i, { drug: e.target.value || null })} style={{ flex: 2, minWidth: 190 }} data-testid={`drug-${r.eye}`} />
            <input value={r.lot ?? ""} placeholder="Lot no. (optional)" aria-label={`Lot number, ${r.name} ${r.eye}`} disabled={!editable} maxLength={60} onChange={(e) => set(i, { lot: e.target.value || null })} style={{ flex: 1, minWidth: 110 }} />
            {!r.drug && editable && <span className="row small" style={{ gap: "6px 8px" }}>{offers.some((o) => !o.last) && <span className="muted">Named in the dictation:</span>}
              {offers.map((o) => <button key={o.drug} className="link" onClick={() => set(i, { drug: o.drug })}>{o.last ? `Same as ${day(o.last)}: ` : ""}{o.drug}</button>)}</span>}</>}
        </div>; })}
      <p className="muted small">Goes on the treatment history when you sign.{rows.some((r) => NEEDS_DRUG.includes(r.code) && !r.drug) ? " Without the drug, a technician is asked to add it." : ""} To change the procedure or the eye, use the codes below.</p>
    </section>);
}

const Row = ({ t, before }: { t: Given; before?: Given }) => (
  <div className="item"><b>{dateWords(t.done_on)}</b> {what(t)}
    <div className="src">{[before && `${span(daysBetween(before.done_on, t.done_on))} after the one before`, t.va && `vision ${t.va}`, t.iop != null && `pressure ${t.iop}`, !t.encounter_id && "entered by hand", t.note].filter(Boolean).join(" · ")}</div></div>);

// At the door: per eye, how long ago the last injection was and with what, then the ones before.
export function TreatmentHistory({ rows, visit }: { rows: Given[] | undefined; visit: { encounter_id: string; date_of_service: string } }) {
  const eyes = byEye(rows, visit);
  if (!eyes.length) return <p className="muted">None recorded.</p>;
  return <>{eyes.map(({ eye, rows: r }) => {
    const inj = r.filter(isInjection), ago = inj[0] && daysBetween(inj[0].done_on, visit.date_of_service);
    const line = (t: Given) => <Row key={t.treatment_id} t={t} before={isInjection(t) ? inj[inj.indexOf(t) + 1] : undefined} />;
    return <div key={eye} data-testid={`treated-${eye}`}>
      <div className="item"><b>{EYE_WORDS[eye]}</b>{inj[0] && <>: last injection {ago ? `${span(ago)} ago` : "today"} · {inj.length} recorded</>}</div>
      {r.slice(0, 2).map(line)}
      {r.length > 2 && <details><summary>{r.length - 2} earlier</summary>{r.slice(2).map(line)}</details>}</div>; })}</>;
}

// "Done: intravitreal injection OD, faricimab" for one visit
export const DoneAt = ({ rows, encounterId }: { rows: Given[] | undefined; encounterId: string }) => {
  const mine = (rows ?? []).filter((t) => t.encounter_id === encounterId);
  return mine.length ? <div data-testid="done-at">Done: {mine.map((t, i) => <span key={t.treatment_id}>{i > 0 && "; "}{t.name} {EYE(t.eye)}{t.drug ? ` ${t.drug}` : drugMissing(t) ? " (drug not recorded)" : ""}</span>)}</div> : null;
};

// The signed note's own list: as signed, with what happened to it since.
export function SignedTreatments({ list, rows, encounterId }: { list: { code: string; name: string; eye: string; drug: string | null; lot: string | null }[] | undefined; rows: Given[] | undefined; encounterId: string }) {
  const left = (rows ?? []).filter((t) => t.encounter_id === encounterId);
  return <>{(list ?? []).map((s, i) => {   // two alike: each takes its own row, the one with its drug first
    const mine = left.filter((t) => t.name === s.name && t.eye === s.eye), now = mine.find((t) => t.drug === s.drug) ?? mine.find((t) => !s.drug && t.filled_at);
    if (now) left.splice(left.indexOf(now), 1);
    return <div key={i} className="item" data-testid="signed-treatment">Done: {s.name} {EYE(s.eye)} {s.drug ?? (now?.drug ? `${now.drug} (added after signing)` : drugMissing(s) ? <span className="warn">drug not recorded</span> : "")}
      {(s.lot ?? now?.lot) && <span className="muted"> lot {s.lot ?? now?.lot}</span>}{!now && <b> · taken off the chart afterwards</b>}</div>; })}</>;
}

// On the patient's chart: everything recorded, with the ways to complete or correct it.
export function TreatmentsBox({ pid, rows, onChange, provider }: { pid: string; rows: Given[]; onChange: () => void; provider: boolean }) {
  const drugs = useId(), names = useId();
  const [add, setAdd] = useState<Record<string, string> | null>(null), [fill, setFill] = useState<{ id: string; drug: string; lot: string } | null>(null), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const send = async (path: string, body: object, then: () => void) => { setErr(""); setBusy(true); try { await api(path, { body }); then(); onChange(); } catch (x) { setErr(errText(x)); } setBusy(false); };
  const off = (t: Given) => { const reason = prompt(`Take "${what(t)}", ${EYE_WORDS[t.eye].toLowerCase()}, ${day(t.done_on)} off the list? It stays on file as a mistake. Why?`); if (reason) send(`/treatments/${t.treatment_id}/remove`, { reason }, () => {}); };
  return (
    <fieldset className="lists" data-testid="treatments" disabled={busy} aria-busy={busy} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}><datalist id={drugs}>{DRUGS.map((d) => <option key={d} value={d} />)}</datalist><datalist id={names}>{NAMES.map((d) => <option key={d} value={d} />)}</datalist>
      <div className="row between"><h3>Treatments</h3><button className="link" onClick={() => setAdd(add ? null : { name: "Intravitreal injection", eye: "" })}>{add ? "Cancel" : "Add an earlier one"}</button></div>
      {err && <p className="bad" role="alert">{err}</p>}
      {add && <div className="row" style={{ flexWrap: "wrap", marginBottom: 8 }}>
        <input list={names} value={add.name} placeholder="What was done" aria-label="Treatment" onChange={(e) => setAdd({ ...add, name: e.target.value })} style={{ flex: 2, minWidth: 150 }} />
        <select value={add.eye} aria-label="Eye" onChange={(e) => setAdd({ ...add, eye: e.target.value })} style={{ width: 90 }}><option value="" disabled>Eye?</option>{["OD", "OS", "OU", "NA"].map((x) => <option key={x} value={x}>{x === "NA" ? "no eye" : x}</option>)}</select>
        <input type="date" value={add.done_on ?? ""} aria-label="Date given" onChange={(e) => setAdd({ ...add, done_on: e.target.value })} style={{ width: 150 }} />
        <input list={drugs} value={add.drug ?? ""} placeholder="Drug" aria-label="Drug" onChange={(e) => setAdd({ ...add, drug: e.target.value })} style={{ flex: 2, minWidth: 140 }} />
        <input value={add.note ?? ""} placeholder="Where, how many before" aria-label="Note" onChange={(e) => setAdd({ ...add, note: e.target.value })} style={{ flex: 2, minWidth: 140 }} />
        <button className="primary" disabled={!add.name.trim() || !add.done_on || !add.eye} onClick={() => send(`/patients/${pid}/treatments`, add, () => setAdd(null))}>Save</button></div>}
      {!rows.length && <p className="muted">None recorded. Injections, lasers and surgery of a signed visit appear here by themselves.</p>}
      {rows.map((t) => <div key={t.treatment_id} className={"item" + (t.removed_at ? " struck" : "")}><b>{day(t.done_on)}</b> {EYE(t.eye)} {what(t)}{t.lot && <span className="muted"> lot {t.lot}</span>} {t.note && <span className="muted">{t.note}</span>}
        <span className="src"> {t.source === "signed visit" ? "signed visit" : `entered by ${t.recorded_by_name ?? t.source}`}{t.removed_at && ` · taken off ${day(t.removed_at)}: ${t.removed_reason}`}</span>
        {!t.removed_at && (drugMissing(t) || !t.lot && t.encounter_id && t.drug) && fill?.id !== t.treatment_id && <button className="link" onClick={() => setFill({ id: t.treatment_id, drug: "", lot: "" })}>{t.drug ? "Add lot number" : "Add the drug"}</button>}
        {!t.removed_at && (provider || t.source !== "signed visit") && <button className="link" onClick={() => off(t)}>Entered by mistake</button>}
        {fill?.id === t.treatment_id && <div className="row">{!t.drug && <input list={drugs} value={fill.drug} placeholder="Drug" aria-label="Drug given" onChange={(e) => setFill({ ...fill, drug: e.target.value })} />}
          {!t.lot && <input value={fill.lot} placeholder="Lot number" aria-label="Lot number" onChange={(e) => setFill({ ...fill, lot: e.target.value })} />}
          <button className="primary" disabled={!fill.drug.trim() && !fill.lot.trim()} onClick={() => send(`/treatments/${t.treatment_id}/fill`, { drug: fill.drug || null, lot: fill.lot || null }, () => setFill(null))}>Save</button>
          <button className="link" onClick={() => setFill(null)}>Cancel</button></div>}</div>)}
    </fieldset>);
}
