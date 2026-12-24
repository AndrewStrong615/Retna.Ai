"use client";
// One claim opened from the Claims page: every version of it (nothing is overwritten), and the form that replaces it with
// a corrected one. The server decides what may be corrected and checks every code (backend/app/claims.py).
import { useEffect, useState } from "react";
import { api, errText, link, role } from "@/lib/api";
import { usd } from "@/components/Account";
import { TryAgain } from "@/components/TryAgain";

export const codeText = (r: any) => (r.cpt_codes ?? []).map((c: any) => [c.code, ...c.modifiers].join("-") + (c.units > 1 ? ` x${c.units}` : "")).join(" · ");
const dxText = (r: any) => (r.icd10_codes ?? []).map((d: any) => d.code).join(" · ");
export const billing = () => ["biller", "admin"].includes(role() ?? "");
export const takenBack = (c: any) => c.frequency_code === "8" && c.clearinghouse_status === "paid";
export const CORRECTABLE = ["review", "rejected", "error", "denied", "paid"];

export function ClaimDetail({ id, edit, onDone, onChange, onClose }: { id: string; edit: boolean; onDone: (text: string) => void; onChange: () => void; onClose: () => void }) {
  const [c, setC] = useState<any>(null);
  const [err, setErr] = useState(""), [lost, setLost] = useState("");   // lost: why the claim could not be loaded
  const load = () => api(`/claims/${id}`).then((x) => { setC(x); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => void load(), [id]);
  const late = async (old: string) => { setErr(""); try { await api(`/claims/${old}/remit`, { method: "POST" }); } catch (x) { setErr(errText(x)); } await load(); };
  const again = <TryAgain what={c ? "The claim below may be out of date." : "The claim could not be loaded."} err={lost} again={load} />;
  if (!c) return <>{!lost && <p className="muted">Loading the claim…</p>}{again}</>;
  return (
    <div className="box" data-testid="claim-detail">{again}
      <h2>Claim history<span className="r"><button className="mini" onClick={onClose}>Close</button></span></h2>
      <ol style={{ margin: "0 0 12px", paddingLeft: 20 }}>
        {c.versions.map((v: any) => (
          <li key={v.claim_id} style={{ marginBottom: 6 }}>
            <span className="mono">{codeText(v)}</span> · <span className="mono">{dxText(v)}</span> · {usd(v.total_charges)} · <b>{v.clearinghouse_status}</b>
            {takenBack(v) && ": the payer took the claim back"}{!takenBack(v) && v.cancelled && " (taken back)"}{v.superseded_at && " (replaced)"}{v.denial_code && ` · denied ${v.denial_code}`}{v.paid_amount != null && ` · paid $${v.paid_amount}`}
            {v.ack_277ca && ` · 277CA ${v.ack_277ca}`}{v.payer_claim_number && ` · payer's number ${v.payer_claim_number}`}
            <div className="muted">{v.replaces_claim_id
              ? `${v.frequency_code === "8" ? "Take-back requested" : "Corrected"} ${new Date(v.created_at).toLocaleString()} by ${v.corrected_by_name ?? "billing"}: ${v.correction_reason}${v.original_ref ? ` · ${v.frequency_code === "8" ? "of" : "replaces"} payer claim ${v.original_ref}` : ""}`
              : `From the signed visit, ${new Date(v.created_at).toLocaleString()}`}{v.prior_auth_number && ` · prior auth ${v.prior_auth_number}`}</div>
            {v.submitted_at && <div className="muted">Sent {new Date(v.submitted_at).toLocaleString()}{v.payer_id && ` to ${v.payer_id}, member ${v.member_id ?? "none"}`}, clearinghouse reference {v.clearinghouse_ref ?? "none"}</div>}
            {v.closed_at && <div>{v.self_pay_amount != null ? `Billed to the patient (${usd(v.self_pay_amount)})` : "Closed"} {new Date(v.closed_at).toLocaleString()} by {v.closed_by_name ?? "billing"}: {v.closed_reason}</div>}
            {v.check_on && <div className="muted" style={{ whiteSpace: "pre-line" }}>{v.status_detail}</div>}
            {(v.superseded_at || (v.closed_at && ["error", "rejected"].includes(v.clearinghouse_status))) && ["submitted", "accepted", "error", ...(c.versions.some((x: any) => x.self_pay_amount != null) ? ["rejected"] : [])].includes(v.clearinghouse_status) && billing() && <button className="mini" onClick={() => late(v.claim_id)}>The payer answered this one after all: post 835</button>}
          </li>))}
      </ol>
      {err && <div className="alert bad" role="alert">{err}</div>}
      {billing() && c.drugs?.map((d: any) => <Drug key={d.drug.join()} id={id} d={d} state={c.state} onSaved={async () => { await load(); onChange(); }} onLost={setErr} />)}
      {edit && !c.superseded_at && (c.late || CORRECTABLE.includes(c.clearinghouse_status)) && billing() && <><Form c={c} onDone={onDone} />
        {c.self_pay && <BillPatient c={c} onDone={onDone} />}
        {!c.closed_at && c.clearinghouse_status !== "paid" && <CloseClaim id={id} onDone={onDone} />}
        {c.voidable.length > 0 && <VoidClaim key={c.voidable.map((v: any) => v.payer_id).join()} c={c} onDone={onDone} />}</>}
      {edit && role() === "provider" && c.waiting_for_confirmation.length > 0 && <Answer c={c} onDone={onDone} />}
    </div>
  );
}

export const sentence = (s: string) => s[0].toUpperCase() + s.slice(1) + (/[.?]$/.test(s) ? "" : ".");

// How an injected drug is billed. A dose the chart settles is there already; everything else is asked, and last time's answer only stands ready.
function Drug({ id, d, state, onSaved, onLost }: { id: string; d: any; state: string; onSaved: () => Promise<void>; onLost: (text: string) => void }) {
  const [edit, setEdit] = useState(!d.lines.length && !d.not_billed);
  const give = d.lines.find((l: any) => !l.modifiers.includes("JW")), waste = d.lines.find((l: any) => l.modifiers.includes("JW"));
  const from = give ? { code: give.code, units: give.units, single_dose: give.modifiers.includes("JZ") || !!waste } : d.last_time ?? { code: d.code ?? "", units: d.units ?? "", single_dose: d.code ? true : null };
  const [f, setF] = useState<any>({ wasted: waste?.units ?? 0, ...from });
  const [no, setNo] = useState(d.not_billed ?? "");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const eye = ({ OD: ", right eye", OS: ", left eye", OU: ", both eyes" } as Record<string, string>)[d.eye] ?? "";
  const save = async (e: React.FormEvent, body: any) => {
    e.preventDefault(); setBusy(true); setErr("");
    try { await api(`/claims/${id}/drug`, { body: { drug: d.drug, given: d.given, asked: d.asked, state, ...body } }); await onSaved(); setEdit(false); }
    catch (x) { setErr(errText(x)); if ((x as any)?.status === 409) { await onSaved(); onLost(errText(x)); } }   // the chart or the claim changed: show what it says now, and why
    setBusy(false);
  };
  return (
    <div className="callout" data-testid="drug-box" style={{ display: "grid", gap: 8, marginBottom: 12 }}>
      <div><b>{d.given ?? "Drug not on the chart"}</b>{eye} <span className="muted">({d.name})</span>
        {!edit && <> · {d.not_billed ? `not billed: ${d.not_billed}` : <span className="mono">{codeText({ cpt_codes: d.lines })}</span>} <button type="button" className="mini" onClick={() => setEdit(true)}>Change</button></>}</div>
      {edit && <>
        {d.why && <div className="warn">{sentence(d.why)}</div>}
        {d.given && !d.amiss && <form className="row" onSubmit={(e) => save(e, { code: f.code.trim().toUpperCase(), units: Number(f.units), wasted: Number(f.wasted), single_dose: f.single_dose })}>
          <label style={{ width: 110 }}>Drug code<input required pattern="[A-Za-z][0-9]{4}" title="A letter and four digits, such as J9035" value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} /></label>
          <label style={{ width: 110 }}>Units given<input type="number" required min={1} max={9999} step={1} value={f.units} onChange={(e) => setF({ ...f, units: e.target.value })} /></label>
          <label style={{ width: 130 }}>Units thrown away<input type="number" required min={0} max={9999} step={1} value={f.wasted} onChange={(e) => setF({ ...f, wasted: e.target.value })} /></label>
          <label>It came from<select required value={f.single_dose == null ? "" : String(f.single_dose)} onChange={(e) => setF({ ...f, single_dose: e.target.value === "true" })}>
            <option value="" disabled>choose…</option><option value="true">a single-dose vial or syringe</option><option value="false">a vial for several doses</option></select></label>
          <button className="mini" disabled={busy}>The clinic paid for it: bill it this way</button></form>}
        {d.last_time && !give && <div className="muted">Filled in as billed last time to this insurer. Check it.</div>}
        {d.dose && <div className="muted">The chart says {d.eye === "OU" ? `${d.dose} in each eye` : d.dose}: {d.units} units{d.unit && ` of ${d.unit}`} in all.</div>}
        <form className="row" onSubmit={(e) => save(e, { not_billed: no })}>
          <label style={{ flex: "1 1 240px" }}>{d.given && !d.amiss ? "Or it" : "It"} is not billed, because<input required minLength={3} maxLength={300} value={no} placeholder="e.g. a sample, or sent by a specialty pharmacy" onChange={(e) => setNo(e.target.value)} /></label>
          <button className="mini" disabled={busy}>Do not bill it</button></form></>}
      {err && <div className="alert bad" role="alert">{err}</div>}
    </div>
  );
}

export function StillWaiting({ id, onDone }: { id: string; onDone: (text: string) => void }) {
  const ahead = (days: number) => new Date(Date.now() + days * 864e5).toLocaleDateString("en-CA");   // YYYY-MM-DD, local
  const [note, setNote] = useState("");
  const [on, setOn] = useState(ahead(14));   // limits below stay a day inside the server's, whose date can differ
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const save = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setErr("");
    try { await api(`/claims/${id}/still-waiting`, { body: { note, check_on: on } }); onDone(`Back on this list on ${on}, unless the payer answers first.`); }
    catch (x) { setErr(errText(x)); setBusy(false); }
  };
  return (
    <form className="row" onSubmit={save} data-testid="waiting-form" style={{ marginBottom: 12 }}>
      <label style={{ flex: "1 1 240px" }}>What the payer said<input autoFocus required minLength={3} maxLength={500} value={note} placeholder="e.g. received, still in process" onChange={(e) => setNote(e.target.value)} /></label>
      <label>Ask again on<input type="date" required min={ahead(2)} max={ahead(59)} value={on} onChange={(e) => setOn(e.target.value)} /></label>
      <button className="primary mini" disabled={busy}>Keep waiting</button>
      {err && <div className="alert bad" role="alert">{err}</div>}
    </form>
  );
}

function CloseClaim({ id, onDone }: { id: string; onDone: (text: string) => void }) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const save = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setErr("");
    try { await api(`/claims/${id}/close`, { body: { reason } }); onDone("Claim closed. It stays in the Closed list, and correcting it there bills it again."); }
    catch (x) { setErr(errText(x)); setBusy(false); }
  };
  return (
    <form onSubmit={save} data-testid="close-form" style={{ display: "grid", gap: 8, marginTop: 20 }}>
      <h2 style={{ margin: 0 }}>Or close it: nothing more will be billed</h2>
      <div className="row"><label style={{ flex: "1 1 240px" }}>Why<input required minLength={3} maxLength={500} value={reason} placeholder="e.g. denial is right, or the earlier claim was paid" onChange={(e) => setReason(e.target.value)} /></label>
        <button disabled={busy}>Close claim</button></div>
      {err && <div className="alert bad" role="alert">{err}</div>}
    </form>
  );
}

function BillPatient({ c, onDone }: { c: any; onDone: (text: string) => void }) {
  const s = c.self_pay;
  const [reason, setReason] = useState("");
  const [sure, setSure] = useState(false);
  const [asked, setAsked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const save = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setErr("");
    try { await api(`/claims/${c.claim_id}/bill-patient`, { body: { reason, amount: s.amount, not_insured: sure, not_on_file: asked } }); onDone(`The patient now owes ${usd(s.amount)} for this visit. No insurer was billed.`); }
    catch (x) { setErr(errText(x)); setBusy(false); }
  };
  return (
    <form onSubmit={save} data-testid="self-pay-form" style={{ display: "grid", gap: 8, marginTop: 20 }}>
      <h2 style={{ margin: 0 }}>Or bill the patient: no insurance covers this visit</h2>
      {s.no_fee.length > 0 ? <p className="warn" style={{ margin: 0 }}>The price list has no price for {s.no_fee.join(", ")}. <a className="btn" href={link(`/claims/prices?code=${s.no_fee[0]}`)}>Prices</a></p> : s.open ? <p className="warn" style={{ margin: 0 }}>First say above how the injected drug is billed.</p> : !Number(s.amount) ? <p style={{ margin: 0 }}>There is nothing to charge for this visit. Close the claim instead.</p> : <>
        <p style={{ margin: 0 }}>The patient will owe <b>{usd(s.amount)}</b>{s.discount > 0 && ` (${usd(s.charges)} less the clinic's ${s.discount}% self-pay discount)`}. Nothing is sent to an insurer. If insurance turns up later, correct the claim: the patient&apos;s charge then ends.</p>
        {s.insurer && <label className="row"><input type="checkbox" required checked={sure} onChange={(e) => setSure(e.target.checked)} /> The chart names an insurer ({s.insurer}). It does not cover this visit, or the patient asked not to use it.</label>}
        {s.unsure && <label className="row"><input type="checkbox" required checked={asked} onChange={(e) => setAsked(e.target.checked)} /> A claim for this visit may have been received. I asked: neither the clearinghouse nor an insurer has it.</label>}
        <div className="row"><label style={{ flex: "1 1 240px" }}>Why<input required minLength={3} maxLength={500} value={reason} placeholder="e.g. patient has no insurance" onChange={(e) => setReason(e.target.value)} /></label>
          <button disabled={busy || c.waiting_for_confirmation.length > 0}>Bill the patient {usd(s.amount)}</button></div></>}
      {err && <div className="alert bad" role="alert">{err}</div>}
    </form>
  );
}

function VoidClaim({ c, onDone }: { c: any; onDone: (text: string) => void }) {
  const [reason, setReason] = useState("");
  const [payer, setPayer] = useState("");
  const [pick, setPick] = useState(c.voidable.length > 1 ? -1 : 0);   // two insurers can both have paid: never guess whose payment goes back
  const paid = c.voidable[pick];
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const save = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setErr("");
    try { await api(`/claims/${c.claim_id}/void`, { body: { reason, insurer: paid.payer_id, payer_claim_number: payer.trim() || null } }); onDone("Ready to take back. Nothing is sent until it is approved."); }
    catch (x) { setErr(errText(x)); setBusy(false); }
  };
  return (
    <form onSubmit={save} data-testid="void-form" style={{ display: "grid", gap: 8, marginTop: 20 }}>
      <h2 style={{ margin: 0 }}>Or take it back: this visit should never have been billed</h2>
      <p className="muted" style={{ margin: 0 }}>{paid ? `${paid.payer_id ?? "The payer"} cancels the claim and takes its $${paid.paid_amount} back.` : "More than one insurer paid for this visit."} If only a code is wrong, correct the claim instead.</p>
      {c.voidable.length > 1 && <fieldset style={{ border: 0, padding: 0, margin: 0 }}><legend>Whose payment is taken back?</legend>
        {c.voidable.map((v: any, k: number) => <label className="row" key={k}><input type="radio" name="void_insurer" required checked={pick === k} onChange={() => setPick(k)} /> {v.payer_id ?? "insurer not recorded"} <span className="muted">(paid ${v.paid_amount})</span></label>)}</fieldset>}
      <div className="row"><label style={{ flex: "1 1 240px" }}>Why<input required minLength={3} maxLength={500} value={reason} placeholder="e.g. billed to the wrong patient" onChange={(e) => setReason(e.target.value)} /></label>
        {paid && !paid.payer_number && <label>Payer&apos;s claim number (on the remittance)<input required maxLength={50} value={payer} onChange={(e) => setPayer(e.target.value)} /></label>}
        <button disabled={busy}>Take claim back</button></div>
      {err && <div className="alert bad" role="alert">{err}</div>}
    </form>
  );
}

function Answer({ c, onDone }: { c: any; onDone: (text: string) => void }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const codes = c.waiting_for_confirmation.join(", ");
  const say = async (supported: boolean) => {
    setBusy(true); setErr("");
    try {
      await api(`/claims/${c.claim_id}/answer`, { body: { supported, codes: c.waiting_for_confirmation, text } });
      onDone(supported ? `Amendment added. Billing can now approve ${codes}.` : `Billing was told the visit does not support ${codes}.`);
    } catch (x) { setErr(errText(x)); setBusy(false); }
  };
  return (
    <div data-testid="answer-form" style={{ display: "grid", gap: 12 }}>
      <h2 style={{ margin: 0 }}>Does the visit support this claim?</h2>
      <div>This claim bills <span className="mono">{c.claim_codes.join(" · ")}</span></div>
      <div>You signed or confirmed <span className="mono">{c.confirmed_codes.join(" · ")}</span></div>
      <div className="warn">Not confirmed yet: {codes}</div>
      <p className="muted" style={{ margin: 0 }}>Yes means every code above was done, that many times. Your words are added to the note as an amendment, and it replaces what you confirmed before for billing. <a className="btn" href={link(`/visit?id=${c.encounter_id}`)}>Open the note</a></p>
      <label>What was done, or why not<textarea autoFocus maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} /></label>
      {err && <div className="alert bad" role="alert">{err}</div>}
      <div className="row"><button className="primary" disabled={busy || text.trim().length < 3} onClick={() => say(true)}>Yes: amend the note and confirm</button>
        <button disabled={busy || text.trim().length < 3} onClick={() => say(false)}>No: tell billing</button></div>
    </div>
  );
}

function Form({ c, onDone }: { c: any; onDone: (text: string) => void }) {
  const [reason, setReason] = useState("");
  const [lines, setLines] = useState<any[]>(c.cpt_codes.filter((l: any) => !l.drug).map((l: any) => ({ ...l, mods: l.modifiers.join(" ") })));
  const drugs = c.cpt_codes.filter((l: any) => l.drug);   // they come from the chart and stay with the claim
  const [dx, setDx] = useState<any[]>(c.icd10_codes ?? []);
  const [auth, setAuth] = useState(c.auth_on_file ?? c.prior_auth_number ?? "");
  const [payer, setPayer] = useState(c.payer_number ?? "");
  const [notOnFile, setNotOnFile] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [sendTo, setSendTo] = useState(c.insurer_changed ? "" : c.payer_id ?? "");   // asked, never guessed, when the chart's insurer changed since
  const [member, setMember] = useState(c.member_id ?? "");
  const target = c.insurers.find((i: any) => i.payer_id === sendTo);
  const moved = (!!c.payer_id && !!sendTo && sendTo !== c.payer_id) || !!target?.other_plan;      // to another insurer, or to the other of two plans at one insurer
  const processed = moved ? target.processed : c.payer_processed;
  const numberAt = (p: string) => { const i = c.insurers.find((x: any) => x.payer_id === p); return i?.as_second ? i.as_second.number ?? "" : i?.number || (c.payer_id && p && p !== c.payer_id ? "" : c.payer_number ?? ""); };
  useEffect(() => setPayer(numberAt(sendTo)), [c.payer_number]);   // a late answer posted from the history above
  // The server asks for this too: the failed claim itself may be on file, or a payer number is being taken back.
  const failed = c.clearinghouse_status === "error", unsure = failed || c.late;
  const asked = !!c.payer_id && c.insurers.length > 1;
  const second = target?.as_second;      // this insurer got the visit as the second one: replaced by its number, or not on file there
  const asSecond = second && ["", ...(target.number !== second.number ? [target.number] : [])].includes(payer.trim());      // no number, or the one of its older claim as the first insurer
  const mustCheck = asSecond ? true : moved ? unsure || !!target.open_elsewhere : unsure ? ["", c.original_ref, ...c.versions.map((v: any) => v.payer_claim_number)].includes(payer.trim()) : !!c.original_ref && !processed && !payer.trim() && !c.cancelled;
  const askNumber = second ? true : moved ? target.billed || target.processed : processed || unsure || !!c.replaces_claim_id;
  const put = (set: any, k: number, patch: any) => set((xs: any[]) => xs.map((x, i) => (i === k ? { ...x, ...patch } : x)));
  const drop = (set: any, k: number) => set((xs: any[]) => xs.filter((_, i) => i !== k));
  const save = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setErr("");
    try {
      const r = await api(`/claims/${c.claim_id}/correct`, { body: { reason,
        cpt_codes: lines.map((l) => ({ code: l.code.trim().toUpperCase(), description: l.description ?? "", modifiers: l.mods.toUpperCase().split(/[\s,-]+/).filter(Boolean), ...(/^[a-z]/i.test(l.code.trim()) && Number(l.units) > 1 && { units: Number(l.units) }) })),
        icd10_codes: dx.map((d) => ({ code: d.code.trim().toUpperCase(), description: d.description ?? "", eye: d.eye })),
        prior_auth_number: auth.trim() || null, payer_claim_number: (askNumber && payer.trim()) || null, not_on_file: mustCheck && notOnFile, send_to: (asked && sendTo) || null,
        member_id: target && !target.on_chart && member.trim() !== (target.member_id ?? "") ? member.trim() || null : null } });
      onDone(r.waiting_for_confirmation.length ? `Corrected claim saved. It waits for the physician to confirm: ${r.waiting_for_confirmation.join(", ")}`
        : "Corrected claim saved. Check it, then approve it to send.");
    } catch (x) { setErr(errText(x)); setBusy(false); }
  };
  return (
    <form onSubmit={save} data-testid="correct-form" style={{ display: "grid", gap: 12 }}>
      <h2 style={{ margin: 0 }}>{c.cancelled && !c.payer_processed ? "Bill this visit again" : "Correct this claim"}</h2>
      {c.status_detail && <div className="callout">{c.status_detail}</div>}
      <label>What was wrong<input autoFocus required minLength={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} /></label>
      <div className="grid2c">
        <fieldset style={{ border: 0, padding: 0, margin: 0 }}><legend className="muted">Procedure codes and modifiers</legend>
          {lines.map((l, k) => <div className="row" key={k} style={{ flexWrap: "nowrap", marginTop: 6 }}>
            <input aria-label={`Code ${k + 1}`} required value={l.code} onChange={(e) => put(setLines, k, { code: e.target.value, description: "" })} />
            <input aria-label={`Modifiers for ${l.code || `line ${k + 1}`}`} placeholder="modifiers" value={l.mods} onChange={(e) => put(setLines, k, { mods: e.target.value })} />
            {/^[a-z]/i.test(l.code.trim()) && <input type="number" min={1} max={9999} aria-label={`Units of ${l.code}`} title="Units" value={l.units ?? 1} onChange={(e) => put(setLines, k, { units: e.target.value })} />}
            <button type="button" className="mini" aria-label={`Remove ${l.code || `line ${k + 1}`}`} onClick={() => drop(setLines, k)}>Remove</button></div>)}
          <button type="button" className="mini" style={{ marginTop: 6 }} onClick={() => setLines([...lines, { code: "", description: "", mods: "" }])}>Add code</button>
          {drugs.length > 0 && <div className="muted" style={{ marginTop: 6 }}>The drug stays on the claim: <span className="mono">{codeText({ cpt_codes: drugs })}</span>. Change it on the corrected claim.</div>}</fieldset>
        <fieldset style={{ border: 0, padding: 0, margin: 0 }}><legend className="muted">Diagnoses, main one first</legend>
          {dx.map((d, k) => <div className="row" key={k} style={{ flexWrap: "nowrap", marginTop: 6 }}>
            <input aria-label={`Diagnosis ${k + 1}`} required value={d.code} onChange={(e) => put(setDx, k, { code: e.target.value, description: "" })} />
            <select aria-label={`Eye for ${d.code || `diagnosis ${k + 1}`}`} value={d.eye} onChange={(e) => put(setDx, k, { eye: e.target.value })}>
              {["OD", "OS", "OU", "NA"].map((x) => <option key={x}>{x}</option>)}</select>
            <button type="button" className="mini" aria-label={`Remove ${d.code || `diagnosis ${k + 1}`}`} onClick={() => drop(setDx, k)}>Remove</button></div>)}
          <button type="button" className="mini" style={{ marginTop: 6 }} onClick={() => setDx([...dx, { code: "", description: "", eye: "NA" }])}>Add diagnosis</button></fieldset>
      </div>
      {asked &&
        <fieldset style={{ border: 0, padding: 0, margin: 0 }}><legend>Which insurer covered this visit?</legend>
          {c.insurers.map((i: any) => (
            <label className="row" key={i.payer_id}><input type="radio" name="send_to" required checked={sendTo === i.payer_id}
              onChange={() => { setSendTo(i.payer_id); setMember(i.member_id ?? ""); setPayer(numberAt(i.payer_id)); setAuth(i.payer_id === c.payer_id ? c.auth_on_file ?? c.prior_auth_number ?? "" : ""); }} /> {i.payer_id}
              <span className="muted">({[i.payer_id === c.payer_id && "this claim went to them", i.on_chart && "on the chart now", i.as_second ? `got this visit as the second insurer${i.as_second.number ? `, number ${i.as_second.number}` : ""}` : i.payer_id !== c.payer_id && !i.number && "gets a new claim"].filter(Boolean).join(", ")})</span></label>))}</fieldset>}
      {target && !target.on_chart && <label>Member ID at {sendTo}<input value={member} maxLength={80} onChange={(e) => setMember(e.target.value)} /></label>}
      <div className="grid2c">
        <label>Prior authorization number<input value={auth} maxLength={50} onChange={(e) => setAuth(e.target.value)} /></label>
        {askNumber &&
          <label>Payer&apos;s claim number (on the remittance)<input value={payer} maxLength={50} required={processed} onChange={(e) => setPayer(e.target.value)} /></label>}
      </div>
      {mustCheck &&
        <label className="row"><input type="checkbox" checked={notOnFile} onChange={(e) => setNotOnFile(e.target.checked)} /> I checked: {asSecond ? (payer.trim() ? `${sendTo} does not have the claim it got as the second insurer` : `${sendTo} has no claim for this visit, not as the second insurer either`) : moved ? `${target.open_elsewhere ?? c.payer_id} does not have a claim for this visit` : failed ? "the clearinghouse does not have the failed claim" : c.late ? "the payer does not have this claim" : "the payer has no claim with that number"}</label>}
      {err && <div className="alert bad" role="alert">{err}</div>}
      <div className="row"><button className="primary" disabled={busy || !lines.length || !dx.length}>Save corrected claim</button>
        <span className="muted">The signed note and this version stay as they are. Nothing is sent until the new claim is approved.</span></div>
    </form>
  );
}
