"use client";
// The glasses prescription (backend/app/glasses.py): the question in the signing window, and its place on the signed note, where the signing physician can correct, confirm or withdraw it.
import { useEffect, useState } from "react";
import { askBeforeLeaving } from "@/lib/keys";
import { setGlasses, type GlassesOffer } from "@/lib/encounter/adapter";
import { dateWords } from "@/lib/time";
import type { useEncounter } from "@/lib/encounter/useEncounter";
import { EyeB } from "./Header";

export const REFRACTION = { code: "92015", description: "Refraction", modifiers: [] as string[] };
const once = (f: () => void) => (e: React.MouseEvent) => { if (e.detail < 2) f(); };      // the second half of a double click is no press of its own
const noRepeat = (e: React.KeyboardEvent) => { if (e.key === "Enter" && e.repeat) e.preventDefault(); };
const Numbers = ({ od, os }: { od: string | null; os: string | null }) => <><EyeB eye="OD" /> {od ?? "no numbers"}<br /><EyeB eye="OS" /> {os ?? "no numbers"}</>;

/** The question in the signing window. Never answered in advance: whether glasses are to be made cannot be read out of a note (backend/app/glasses.py). */
export function GlassesQuestion({ offer, on, setOn }: { offer: GlassesOffer; on: boolean | null; setOn: (on: boolean | null) => void }) {
  const who = offer.technician, press = (v: boolean) => once(() => setOn(on === v ? null : v));      // pressed again, the answer is taken back
  return (
    <div className="ask" role="group" aria-label="Write a glasses prescription?" data-testid="glasses-question">
      <span className="q"><b>Glasses prescription?</b> <span className="why"><Numbers od={offer.od} os={offer.os} />{who.length > 0 && <><br />{who.length > 1 ? "As the technician measured it." : `${who[0]} as the technician measured it.`}</>}</span></span>
      <span className="answers"><button aria-pressed={on === true} data-testid="glasses-write" onClick={press(true)}>Write it</button><button aria-pressed={on === false} data-testid="glasses-none" onClick={press(false)}>None today</button></span>
    </div>);
}
/** The refraction is billed only by a press. */
export function RefractionCode({ billed, onBill }: { billed: boolean; onBill: (add: boolean) => void }) {
  return <>{billed ? "On the claim (92015)" : "Not billed (Medicare does not pay it)"}{" "}<button className="link" data-testid="glasses-bill" onKeyDown={noRepeat} onClick={once(() => onBill(!billed))}>{billed ? "Take 92015 off" : "Add 92015"}</button></>;
}

type Eye = { sph?: number; cyl?: number; axis?: number; add?: number; prism?: [number, string][]; balance?: boolean };
const power = (v: number) => (v < 0 ? "-" : "+") + Math.abs(v).toFixed(2);
/** The stored numbers of one eye, written the way they are typed. */
export function rxLine(e: Eye): string {
  if (e.balance) return "balance";
  return [e.sph ? power(e.sph) : "plano", e.cyl ? `${power(e.cyl)} x ${String(e.axis).padStart(3, "0")}` : e.sph ? "sphere" : "", e.add ? `add ${power(e.add)}` : "", e.prism?.length ? "prism " + e.prism.map(([a, b]) => `${a} ${b}`).join(" ") : ""].filter(Boolean).join(" ");
}

export type Standing = { state: string | null; on: string | null; visit: string | null };
/** Why a prescription on file does not print (glasses.standing), in the words of the signed note and the charts. */
export const notPrinted = (s?: Standing): string => !s?.state || s.state === "withdrawn" ? "" : ({
  newer: `Not printed any more: there is a newer one, of the visit on ${dateWords(s.on ?? "")}.`, expired: "Expired, not printed any more.", held: "The note was corrected after this was written, so it is not printed any more.",
  again: `Not printed any more: glasses were measured again on ${dateWords(s.on ?? "")}.`, unsigned: "Typed before the visit was signed, so it is not printed." }[s.state] ?? "Not printed.");

export function SignedGlasses({ w }: { w: ReturnType<typeof useEncounter> }) {
  const { enc } = w, f = enc.findings ?? {}, rx = [...(enc.prescriptions ?? [])].reverse().find((r: any) => r.kind === "glasses"), live = rx && !rx.withdrawn;
  const [edit, setEdit] = useState<{ od: string; os: string; reason: string } | null>(null), [busy, setBusy] = useState(false), [err, setErr] = useState(""), mine = w.provider && !!enc.glasses?.mine, why = live ? notPrinted(enc.glasses) : "";
  // the question of the signing window was left open: the front desk is told to ask until one of the two is said
  const asked = [...(enc.notes ?? [])].reverse().find((n: any) => n.kind === "signed")?.content?.glasses, unanswered = !rx && !!asked?.od && !!asked?.os && asked.prescribed == null && !(enc.notes ?? []).some((n: any) => n.kind === "amendment" && n.content.glasses === "none");
  useEffect(() => askBeforeLeaving(() => (edit ? "The glasses prescription you are writing is not saved. Leave and lose it?" : "")), [edit]);
  if (!rx && !f.refraction_od && !f.refraction_os) return null;
  const send = async (body: { od?: string; os?: string; withdrawn?: boolean; reason: string }) => {
    if (busy) return;
    setBusy(true); setErr("");
    try { await setGlasses(enc.encounter_id, { ...body, was: rx?.rx_id ?? null, note_version: Math.max(...enc.notes.map((n: any) => n.version)) }); setEdit(null); await w.load(false); }
    catch (x: any) { setErr(String(x.message ?? x)); await w.load(false).catch(() => {}); }      // someone may have been faster: show what stands now, and keep what was typed
    setBusy(false);
  };
  const box = (e: "od" | "os") => <label className="fld"><EyeB eye={e.toUpperCase()} /><input value={edit![e]} aria-label={`Glasses ${e.toUpperCase()}`} placeholder="-2.25 -0.50 x 090 add +2.00" onChange={(x) => setEdit({ ...edit!, [e]: x.target.value })} /></label>;
  return (
    <div className="item" data-testid="signed-glasses">
      {live ? <><b>Glasses prescription</b>, expires {dateWords(rx.expires_on)}:<br /><Numbers od={rxLine(rx.od)} os={rxLine(rx.os)} /></> : rx ? <b>Glasses prescription withdrawn.</b> : <>No glasses prescription was written.</>}
      {rx?.reason && <div className="muted small" data-testid="glasses-reason">{dateWords(rx.created_at)}: {rx.reason}</div>}
      {why && <p className="warn" data-testid="glasses-held">{why}{mine && !edit && ["held", "again", "unsigned"].includes(enc.glasses.state) && <> <button disabled={busy} onClick={once(() => void send({ od: rxLine(rx.od), os: rxLine(rx.os), reason: "looked at again: still right" }))}>Still right</button></>}</p>}
      {mine && !edit && <div className="rxacts"><button className="link" data-testid="glasses-correct" onClick={() => setEdit({ od: live ? rxLine(rx.od) : f.refraction_od ?? "", os: live ? rxLine(rx.os) : f.refraction_os ?? "", reason: "" })}>{live ? "Correct or withdraw" : "Write one"}</button>
        {unanswered && <button className="link" data-testid="glasses-none-needed" disabled={busy} onClick={once(() => void send({ withdrawn: true, reason: "none needed" }))}>None needed</button>}</div>}
      {edit && <div className="rxedit">{box("od")}{box("os")}
        <label className="fld">Reason<input value={edit.reason} aria-label="Reason" placeholder={live ? "What was wrong" : "Written after signing"} onChange={(x) => setEdit({ ...edit, reason: x.target.value })} /></label>
        <div className="row"><button className="primary" disabled={busy || edit.reason.trim().length < 3 || !edit.od.trim() || !edit.os.trim()} onClick={once(() => void send({ od: edit.od, os: edit.os, reason: edit.reason }))}>Save the prescription</button>
          {live && <button disabled={busy || edit.reason.trim().length < 3} onClick={once(() => void send({ withdrawn: true, reason: edit.reason }))}>Withdraw it</button>}
          <button disabled={busy} onClick={() => { setEdit(null); setErr(""); }}>Cancel</button></div></div>}
      {err && <p className="bad" role="alert">{err}</p>}
    </div>);
}
