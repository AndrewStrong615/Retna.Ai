"use client";
// Allergies, medications and problems, with their source and date, and quick add (intake reconciliation).
import { UseWords } from "@/components/UseWords";
import { useEffect, useState } from "react";
import { api, errText } from "@/lib/api";
import { day, EYE } from "./Shell";

type Lists = { allergies: any[]; medications: any[]; problems?: any[]; asked?: Record<string, any> };   // problems: absent for the front desk

// An empty list means "none" only if the patient was asked: then who asked and when, else null.
export const saidNone = (lists: any, list: "allergies" | "medications") => (lists.asked?.[list]?.known_none ? lists.asked[list] : null);

export function ChartLists({ pid, lists, onChange, edit = true, canStop = true, onTyping }: { pid: string; lists: Lists; onChange: () => void; edit?: boolean; canStop?: boolean; onTyping?: (unsaved: boolean) => void }) {
  const [add, setAdd] = useState<"" | "allergies" | "medications" | "problems">("");
  const [v, setV] = useState<Record<string, string>>({});
  const [err, setErr] = useState(""), [busy, setBusy] = useState<string[]>([]);   // the saves under way: only the button that was pressed is grey
  const typing = !!add && !!(v.a?.trim() || v.b?.trim());
  useEffect(() => onTyping?.(typing), [typing]);
  async function send(path: string, body: object, then?: () => void) {
    setErr(""); setBusy((b) => [...b, path]);
    try { await api(path, { body }); then?.(); }
    catch (x) { setErr(errText(x)); }
    onChange();   // also after a failure: the lists show what the server really has
    setBusy((b) => b.filter((p) => p !== path));
  }
  const own = (list: string) => `/patients/${pid}/${list}`, saving = !!add && busy.includes(own(add));
  function save() {
    const body = add === "allergies" ? { substance: v.a, reaction: v.b || undefined }
      : add === "medications" ? { name: v.a, sig: v.b || undefined, eye: v.eye || "NA" }
      : { description: v.a, code: v.b ? v.b.toUpperCase() : undefined, eye: v.eye || "NA" };
    void send(own(add), body, () => { setAdd(""); setV({}); });   // until then no other form can be opened: what is typed here would be gone with it
  }
  function stop(m: any, mistake = false) {   // mistake: never this patient's, so a copy of the record leaves it out
    const what = `${m.name}${m.eye && m.eye !== "NA" ? ` ${m.eye}` : ""}`;
    const reason = prompt(mistake ? `${what} was put on this chart by mistake, and this patient never had it? How did it happen? (for example: another patient's)`
      : `${what} comes off the list. Why? (for example: finished, burns and the patient quit, never took it) The patient can read this in a copy of the record.`);
    if (reason) void send(`/medications/${m.med_id}/stop`, { reason, mistake });
  }
  function off(a: any) {
    const reason = prompt(`Take the allergy to ${a.substance} off the list? Prescriptions will no longer be checked against it. Why was it wrong?`);
    if (reason) void send(`/allergies/${a.allergy_id}/remove`, { reason });
  }
  function end(p: any, outcome: "resolved" | "mistake") {
    const before = (lists.problems ?? []).filter((x) => x.replaced_by === p.problem_id).map((x) => x.description).join(", ");   // the server puts these back
    const reason = prompt(outcome === "resolved" ? `${p.description} is resolved? How is it known? (for example: cataract removed 12 March)` : `${p.description} was entered by mistake? Prescriptions will no longer be checked against it.${before ? ` "${before}" goes back on the list.` : ""} Why was it wrong?`);
    if (reason) void send(`/problems/${p.problem_id}/end`, { outcome, reason });
  }
  const asked = (list: "allergies" | "medications", shown: string[]) => void send(own("asked"), { list, shown });
  // under each list: when it was last gone through with the patient, and the button that records it
  const review = (list: "allergies" | "medications", shown: string[], none: string) => {
    const a = lists.asked?.[list], known = shown.length ? (a?.holds ? a : null) : saidNone(lists, list);
    return <div className="row between">
      <span className={edit || shown.length || known ? "muted" : "warn"}>{shown.length ? (known ? `Checked with the patient ${a.asked_on} (${a.by}).` : a ? "Changed since it was last checked with the patient." : "Not checked with the patient yet.")
        : known ? `${none}: asked ${a.asked_on} (${a.by}).` : a?.mentioned ? "None recorded, but a note since speaks of an allergy: read it and ask the patient." : "None recorded: ask the patient."}</span>
      {edit && !known?.today && add !== list && <button className="mini" disabled={busy.includes(own("asked"))} onClick={() => asked(list, shown)}>{shown.length ? "Checked with the patient" : `Patient says: ${none.toLowerCase()}`}</button>}
    </div>;
  };
  // edit={false}: to read. Where an entry came from and what is over wait behind Edit or one line
  const over = (list: any[], word: (over: any[]) => string, row: (x: any) => React.ReactNode) => edit ? list.map(row) : <>{list.filter((x) => x.status === "active").map(row)}
    {list.some((x) => x.status !== "active") && <details><summary>{word(list.filter((x) => x.status !== "active"))}</summary>{list.filter((x) => x.status !== "active").map(row)}</details>}</>;
  // a drug that was only changed is still being taken, one entered by mistake never was: neither is named among the stopped ones
  const gone = (l: any[]) => { const off = l.filter((m) => !m.replaced_by && !m.mistake), slips = l.filter((m) => m.mistake).length, n = l.length - off.length - slips;
    return [off.length && `Stopped: ${off.map((m) => m.name + (["OD", "OS", "OU"].includes(m.eye) ? ` ${m.eye}` : "")).join(", ")}`, n && `${n} changed`, slips && `${slips} entered by mistake`].filter(Boolean).join(" · "); };
  const src = (r: any) => edit && <span className="src">{r.source} · {day(r.recorded_at)}</span>;
  const head = (k: typeof add, label: string) => (
    <div className="row between"><h3>{label}</h3>{edit && <button className="link" disabled={saving} onClick={() => (setAdd(add === k ? "" : k), setV({}))}>{add === k ? "Cancel" : "Add"}</button>}</div>
  );
  // while it is being saved nobody can type over it
  const form = (a: string, b: string, eye = false) => (
    <fieldset className="row" disabled={saving} aria-busy={saving} style={{ border: 0, padding: 0, margin: "0 0 8px", minWidth: 0 }}>
      <input placeholder={a} value={v.a ?? ""} onChange={(e) => setV({ ...v, a: e.target.value })} style={{ flex: 2 }} aria-label={a} />
      <input placeholder={b} value={v.b ?? ""} onChange={(e) => setV({ ...v, b: e.target.value })} style={{ flex: 2 }} aria-label={b} />
      {eye && <select value={v.eye ?? "NA"} onChange={(e) => setV({ ...v, eye: e.target.value })} style={{ flex: 1 }} aria-label="Eye">
        {["NA", "OD", "OS", "OU"].map((x) => <option key={x} value={x}>{x === "NA" ? "no eye" : x}</option>)}</select>}
      <button className="primary" disabled={!v.a} onClick={save}>{saving ? "Saving…" : "Save"}</button>
    </fieldset>
  );
  return (
    <div className="lists">
      {err && <p className="bad" role="alert">{err}</p>}
      <section>
        {head("allergies", "Allergies")}
        {add === "allergies" && form("Substance (e.g. sulfa)", "Reaction")}
        {lists.allergies.map((a) => <div key={a.allergy_id} className="item"><span className="chip bad">{a.substance}</span> {a.reaction} {src(a)}
          {edit && canStop && <button className="link" disabled={busy.includes(`/allergies/${a.allergy_id}/remove`)} onClick={() => off(a)}>Entered by mistake</button>}</div>)}
        {review("allergies", lists.allergies.map((a) => a.allergy_id), "No known allergies")}
      </section>
      <section>
        {head("medications", "Medications")}
        {add === "medications" && form("Medication", "Directions (sig)", true)}
        {over(lists.medications, gone, (m) => (
            <div key={m.med_id} className={"item" + (m.status === "stopped" ? " struck" : "")}>
              <b>{m.name}</b> {EYE(m.eye)} {m.sig} {src(m)}{m.status === "active" && <UseWords m={m} />}
              {m.status === "stopped" && <span className="src"> · {m.replaced_by ? "changed" : m.mistake ? "entered by mistake, taken off" : "stopped"} {day(m.stopped_at)}{!m.replaced_by && m.stopped_reason ? `: ${m.stopped_reason}` : ""}</span>}
              {m.status === "active" && (m.erx_status === "not-sent" || m.erx_status === "failed") ? <span className="chip warn">not sent to pharmacy</span> : null}
              {edit && canStop && m.status === "active" && <><button className="link" disabled={busy.includes(`/medications/${m.med_id}/stop`)} onClick={() => stop(m)}>Stop</button>{m.use_kind && <> <button className="link" disabled={busy.includes(`/medications/${m.med_id}/use`)} onClick={() => void send(`/medications/${m.med_id}/use`, { seen: m.use_words })}>Used as listed again</button></>}{!m.encounter_id && <> <button className="link" disabled={busy.includes(`/medications/${m.med_id}/stop`)} onClick={() => stop(m, true)}>Entered by mistake</button></>}</>}
            </div>))}
        {review("medications", lists.medications.filter((m) => m.status === "active").map((m) => m.med_id), "No medications")}
      </section>
      {lists.problems && <section>
        {head("problems", "Problems / diagnoses")}
        {add === "problems" && form("Problem", "ICD-10 (optional)", true)}
        {lists.problems.length === 0 ? <p className="muted">None recorded.</p> :
          over(lists.problems, (l) => `${l.length} ended`, (p) => <div key={p.problem_id} className={"item" + (p.status === "active" ? "" : " struck")}>{p.description} {EYE(p.eye)} <span className="muted">{p.code}</span> {src(p)}
            {p.status !== "active" && <span className="src"> · {({ resolved: "resolved", mistake: "entered by mistake", replaced: "replaced" } as Record<string, string>)[p.status]}{p.ended_at ? ` ${day(p.ended_at)}: ${p.ended_reason}` : ""}</span>}
            {edit && canStop && p.status === "active" && <><button className="link" disabled={busy.includes(`/problems/${p.problem_id}/end`)} onClick={() => end(p, "resolved")}>Resolved</button><button className="link" disabled={busy.includes(`/problems/${p.problem_id}/end`)} onClick={() => end(p, "mistake")}>Entered by mistake</button></>}</div>)}
      </section>}
    </div>
  );
}
