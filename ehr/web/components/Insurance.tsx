"use client";
// A second insurer, and plans that belong to somebody else: behind one button, so that nobody with one insurer of their own sees more boxes.
// Which insurer comes first is what the clinic says; nothing here guesses it (backend/app/insured.py).
import { useRef, useState } from "react";
import { born } from "@/lib/people";

type V = Record<string, string>;
const HOLDER = ["relation", "first_name", "last_name", "dob"], HOLDERS = ["insurance_holder", "second_holder"];
const RELATION: Record<string, string> = { spouse: "husband or wife", child: "parent", other: "somebody else" };      // what the patient is to them -> who they are
/** The form keeps plain text: "insurance_holder.first_name". */
export const INSURED = ["second_payer_id", "second_member_id", ...HOLDERS.flatMap((h) => HOLDER.map((k) => `${h}.${k}`))];
export const SHOWN: [string, string][] = [["insurance_holder", "Insured through"], ["second_payer_id", "Second insurer, payer ID"], ["second_member_id", "Second insurer, member ID"], ["second_holder", "Second insurer, insured through"]];
/** One plan in a line: "PLAN-A, member A1, through Ann Holder, born ...". */
export const plan = (c: any, k: "insurance" | "second") => [c[`${k}_payer_id`], c[`${k}_member_id`] && `member ${c[`${k}_member_id`]}`, c[`${k}_holder`] && `through ${words(c[`${k}_holder`])}`].filter(Boolean).join(", ");
export const words = (x: any): any => (x && typeof x === "object" ? `${x.first_name} ${x.last_name}, born ${born(x.dob)} (${RELATION[x.relation]})` : x);

/** What the API takes, from the changed boxes: a plan holder goes as a whole. Throws what is still missing, in words. */
export function toSend(v: V, keys: string[]) {
  const out: Record<string, unknown> = Object.fromEntries(keys.filter((k) => !k.includes(".")).map((k) => [k, v[k].trim() || null]));
  if (HOLDERS.some((h) => v[`${h}.relation`] && HOLDER.some((k) => !v[`${h}.${k}`].trim()))) throw new Error("Enter the first name, last name and birthday of the person who holds the plan.");
  for (const h of HOLDERS) if (keys.some((k) => k.startsWith(h + "."))) out[h] = v[`${h}.relation`] ? Object.fromEntries(HOLDER.map((k) => [k, v[`${h}.${k}`].trim() || null])) : null;
  return out;
}

export function MoreInsurance({ v, set }: { v: V; set: (x: V) => void }) {
  const [open, setOpen] = useState(false), shown = useRef(false);      // once there it stays: emptying its last box must not take it away under the hand
  shown.current ||= open || INSURED.some((k) => v[k]);
  if (!shown.current) return <button type="button" className="mini" style={{ marginTop: 10 }} onClick={() => setOpen(true)}>Second insurer, or a plan held by someone else</button>;
  const box = (k: string, label: string, type = "text") => <label>{label}<input type={type} value={v[k]} {...(type === "date" && { min: "1900-01-01", max: new Date().toLocaleDateString("en-CA") })} onChange={(e) => set({ [k]: e.target.value })} /></label>;
  const through = (h: string, whose: string) => <><label>{whose}<select autoFocus={open && h === "insurance_holder"} value={v[`${h}.relation`]} onChange={(e) => set(e.target.value ? { [`${h}.relation`]: e.target.value } : Object.fromEntries(HOLDER.map((k) => [`${h}.${k}`, ""])))}>
      <option value="">The patient</option>{Object.entries(RELATION).map(([k, w]) => <option key={k} value={k}>Their {w === "somebody else" ? "guardian, or somebody else" : w}</option>)}</select></label>
    {v[`${h}.relation`] && <>{box(`${h}.first_name`, "Holder's first name")}{box(`${h}.last_name`, "Holder's last name")}{box(`${h}.dob`, "Holder's date of birth", "date")}</>}</>;
  const second = INSURED.some((k) => k.startsWith("second_") && v[k]), none = !v.insurance_payer_id && !v.insurance_member_id;      // the first plan has ended: who held it goes with it
  const two = ["payer_id", "member_id", ...HOLDER.map((k) => `holder.${k}`)];
  return <div className="box" style={{ marginTop: 12 }} data-testid="more-insurance">
    <h3>First insurer{v.insurance_payer_id && `: ${v.insurance_payer_id}`}</h3>
    <div className="grid">{through("insurance_holder", "Who holds this plan?")}</div>
    <h3 style={{ marginTop: 14 }}>Second insurer</h3>
    <div className="grid">{box("second_payer_id", "Payer ID (second)")}{box("second_member_id", "Member ID (second)")}{through("second_holder", "Who holds the second plan?")}</div>
    <p className="muted sm" style={{ margin: "8px 0" }}>The first insurer gets the claim. What it leaves goes to the second one, and the patient owes nothing until that one has answered. For visits the first one has paid already, the biller is asked. Not sure which comes first? Ask the patient or the insurers.</p>
    {second && <div className="row">{v.second_payer_id && <button type="button" className="mini" onClick={() => set(Object.fromEntries(two.flatMap((k) => [[`insurance_${k}`, v[`second_${k}`]], [`second_${k}`, none ? "" : v[`insurance_${k}`]]])))}>Make {v.second_payer_id} the first insurer</button>}
      <button type="button" className="mini" onClick={() => set(Object.fromEntries(two.map((k) => [`second_${k}`, ""])))}>Remove the second insurer</button></div>}
  </div>;
}
