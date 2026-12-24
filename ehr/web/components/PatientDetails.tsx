"use client";
// The patient's details on the chart: who they are, how to reach them, insurance. A wrong name, birthday or sex is corrected with a reason; the
// old value stays on file and on this page (backend/app/patients.py). Notes that are signed, letters and claims that have gone out do not change.
import { useEffect, useState } from "react";
import { api, DEMO, errText, link } from "@/lib/api";
import { askBeforeLeaving } from "@/lib/keys";
import { born, type Patient } from "@/lib/people";
import { dateWords } from "@/lib/time";
import { mayJoin } from "@/components/JoinCharts";
import { INSURED, MoreInsurance, toSend } from "@/components/Insurance";
import { LanguageFields } from "@/components/Language";
import { Who } from "@/components/PatientPicker";

export const CONTACT: [string, string][] = [["phone", "Phone"], ["email", "Email"], ["address_line", "Address"], ["city", "City"], ["state", "State"], ["zip", "ZIP"],
  ["emergency_contact", "Emergency contact"], ["insurance_payer_id", "Payer ID"], ["insurance_member_id", "Member ID"],
  ["primary_care_name", "Primary care doctor"], ["primary_care_contact", "Primary care address or fax"], ["referring_name", "Referring doctor"], ["referring_contact", "Referring doctor's address or fax"]];
const WHO = ["first_name", "last_name", "dob", "sex"] as const, REST = [...CONTACT.map(([k]) => k), "language", "needs_interpreter", ...INSURED];
const INSURANCE = ["insurance_payer_id", "insurance_member_id", ...INSURED];
const SEX: Record<string, string> = { M: "male", F: "female", U: "not recorded" };
type V = Record<string, string>;
const pick = (p: any, keys: readonly string[]): V => Object.fromEntries(keys.map((k) => [k, String(k.split(".").reduce((x, y) => x?.[y], p) ?? (k === "sex" ? "U" : ""))]));

export function PatientDetails({ p, done, close, reload }: { p: any; done: (said: { text: string; cls: string } | null) => void; close: () => void; reload: () => void }) {
  const [was, setWas] = useState(() => pick(p, [...WHO, ...REST]));   // what this form was opened with
  const [v, setV] = useState(was);
  const [reason, setReason] = useState("");
  const [ask, setAsk] = useState<{ different_person: boolean; possible_duplicates: Patient[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(""), [joined, setJoined] = useState("");      // joined into another chart meanwhile
  const set = (x: V) => { setV({ ...v, ...x }); setAsk(null); setErr(""); };
  const changed = (keys: readonly string[]) => keys.filter((k) => v[k].trim() !== was[k].trim());
  const who = changed(WHO), first = who.length === 1 && who[0] === "sex" && was.sex === "U";   // nobody had asked for the sex: that is no correction
  const correcting = who.length > 0 && !first;
  useEffect(() => askBeforeLeaving(() => (changed([...WHO, ...REST]).length || reason.trim() ? "The changed details are not saved. Leave and lose them?" : "")), [v, was, reason]);
  const words = (x: V) => `${x.first_name} ${x.last_name}, born ${born(x.dob)}, sex ${SEX[x.sex]}`;

  async function save(confirm = false) {
    if (busy) return;
    setBusy(true); setErr("");
    let said: { text: string; cls: string } | null = null;
    try {
      if (correcting) {
        const r = await api<any>(`/patients/${p.patient_id}/correct`, { body: { ...pick(v, WHO), was: pick(was, WHO), reason, confirm, ...(confirm && { seen: (ask?.possible_duplicates ?? []).map((d) => d.patient_id) }) } });
        const now = pick(r, WHO); setWas({ ...was, ...now }); setV({ ...v, ...now }); setAsk(null);
        said = r.insurance === "active" || r.insurance == null ? { text: `Corrected to ${r.first_name} ${r.last_name}, born ${born(r.dob)}.${r.insurance ? " Insurance was checked again: active." : ""}`, cls: "ok" }
          : { text: `Corrected to ${r.first_name} ${r.last_name}, born ${born(r.dob)}. Insurance was checked again with these details: ${r.insurance}.`, cls: "warn" };
      }
      const rest = [...changed(REST), ...(first ? ["sex"] : [])];
      if (rest.length) await api(`/patients/${p.patient_id}`, { method: "PATCH", body: { ...toSend(v, rest), ...(rest.some((k) => INSURANCE.includes(k)) && { insurance_was: toSend(was, INSURANCE) }) } });
      done(said); return;
    } catch (x: any) {
      setJoined(x.detail?.joined_into ?? "");
      if (x.detail?.possible_duplicates) setAsk(x.detail);
      else {
        // What is on file now? Someone else can have changed it, or it was saved and only the answer was lost. What was typed here stays.
        const now: V | null = await api<any>(`/patients/${p.patient_id}`).then((r) => pick(r, [...WHO, ...REST])).catch(() => null);
        if (now) {
          const mine = Object.fromEntries(Object.keys(v).map((k) => [k, v[k].trim() !== was[k].trim() ? v[k] : now[k]]));
          if (Object.keys(mine).every((k) => mine[k].trim() === now[k].trim())) return done(said ?? { text: "Saved.", cls: "ok" });
          const other = words(now) !== words(was) && words(now) !== words(mine);
          // the plans on file are others now, or in another order: what was typed over the old ones may belong to neither
          if (["insurance_payer_id", "second_payer_id"].some((k) => now[k].trim().toUpperCase() !== was[k].trim().toUpperCase())) for (const k of INSURANCE) mine[k] = now[k];
          setWas(now); setV(mine); setAsk(null); reload();
          setErr((said ? `${said.text} The other details were not saved: ` : "") + errText(x) + (other ? ` On file now: ${words(now)}.` : ""));
        } else setErr((said ? `${said.text} The other details were not saved: ` : "") + errText(x));
      }
    }
    setBusy(false);
  }
  const field = (k: string, label: string, type = "text") => <label key={k}>{label}<input type={type} value={v[k]} {...(type === "date" && { min: "1900-01-01", max: new Date().toLocaleDateString("en-CA") })} onChange={(e) => set({ [k]: e.target.value })} /></label>;
  return <div className="box" style={{ marginBottom: 16 }} data-testid="details"><h3>Patient details</h3><fieldset disabled={busy} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
    <div className="grid">{field("first_name", "First name")}{field("last_name", "Last name")}{field("dob", "Date of birth", "date")}
      <label>Sex<select value={v.sex} onChange={(e) => set({ sex: e.target.value })}><option value="U">Unknown</option><option value="F">Female</option><option value="M">Male</option></select></label></div>
    {correcting && <div className="callout" style={{ margin: "10px 0" }}><label>Why is this changed?<input list="why-corrected" maxLength={300} value={reason} placeholder="e.g. misspelled at registration" onChange={(e) => setReason(e.target.value)} />
        <datalist id="why-corrected">{["Misspelled at registration", "Birthday typed wrong", "Name changed (marriage)", "Read from the ID"].map((x) => <option key={x} value={x} />)}</datalist></label>
      <p className="muted sm" style={{ margin: "6px 0 0" }}>The old {who.includes("first_name") || who.includes("last_name") ? "name" : who.includes("dob") ? "birthday" : "entry"} stays on file. Signed notes, and letters and claims already sent, do not change.</p></div>}
    <div className="grid">{CONTACT.map(([k, l]) => field(k, l))}<LanguageFields v={v as any} set={(x) => set(x as V)} /></div>
    {!DEMO && <MoreInsurance v={v} set={set} />}
    {ask && <div className="alert warn" role="alert" data-testid="look-again">
      {ask.different_person && <p style={{ margin: "0 0 8px" }}><b>This would make {p.first_name} {p.last_name}, born {born(p.dob)}, into somebody else.</b> Everything on this chart, allergies and notes included, would then be under the new name. For another person, register a new patient.</p>}
      {ask.possible_duplicates.length > 0 && <><b>There is already a chart like this:</b>
        {ask.possible_duplicates.map((d) => <div key={d.patient_id} className="row" style={{ marginTop: 8 }}><span style={{ flex: 1 }}><Who p={d} />{d.why && <span className="m" style={{ display: "block" }}>{d.why}</span>}</span><a className="btn" href={link(`/patient?id=${d.patient_id}`)} target="_blank" rel="noreferrer">Look at it</a>{mayJoin() && <a className="btn" href={link(`/join?a=${p.patient_id}&b=${d.patient_id}`)}>Compare and join</a>}</div>)}
        <p className="sm" style={{ margin: "8px 0" }}>If both are the same person, {mayJoin() ? "join the two charts instead of correcting this one" : DEMO ? "use the chart with the history from now on" : "ask the front desk to join the two charts"}.</p></>}
      <button onClick={() => save(true)}>{ask.different_person ? `${p.first_name} ${p.last_name} and ${v.first_name.trim()} ${v.last_name.trim()} are one person: correct this chart` : "Correct it anyway"}</button></div>}
    {err && <p className="bad" role="alert">{err}{joined && <> <a className="btn mini" href={link(`/patient?id=${joined}`)} target="_blank" rel="noreferrer">Open that chart</a></>}</p>}
    <p /><div className="row">{!ask && <button className="primary" disabled={!v.first_name.trim() || !v.last_name.trim() || !v.dob || (correcting && reason.trim().length < 3)} onClick={() => save()}>Save</button>}
      <button onClick={close}>Cancel</button></div></fieldset></div>;
}

/** What a corrected chart said before: papers from elsewhere, old letters and the patient on the phone still use it. */
export function Before({ p }: { p: any }) {
  const rows: any[] = p.corrections ?? [];   // newest first; each holds the values that were replaced
  if (!rows.length) return null;
  return <div className="muted sm" data-testid="corrections" style={{ margin: "0 0 12px" }}>{rows.map((c, i) => {
    const then = i ? rows[i - 1] : p, old = [(c.first_name !== then.first_name || c.last_name !== then.last_name) && `${c.first_name} ${c.last_name}`, c.dob !== then.dob && `born ${born(c.dob)}`,
      (c.sex ?? "U") !== (then.sex ?? "U") && `sex ${SEX[c.sex ?? "U"]}`].filter(Boolean).join(", ");
    return <div key={c.correction_id}>Until {dateWords(c.corrected_at)}: {old} <span>({c.reason}{c.corrected_by_name ? `; corrected by ${c.corrected_by_name}` : ""})</span></div>; })}</div>;
}
