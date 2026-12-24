"use client";
// Billing: claims needing a person first (review queue), then every claim's trip through the
// (test) clearinghouse: 999 and 277CA acknowledgements, 835 payment or denial, correction (a new claim that replaces the old one) or resending.
import { Fragment, useEffect, useState } from "react";
import { api, DEMO, errText, link, role } from "@/lib/api";
import { billing, ClaimDetail, codeText, CORRECTABLE, sentence, StillWaiting, takenBack } from "@/components/ClaimDetail";
import { Msg, Shell } from "@/components/Shell";
import { usd } from "@/components/Account";
import { SecondClaims } from "@/components/SecondClaims";
import { TryAgain } from "@/components/TryAgain";

const CLS: Record<string, string> = { accepted: "ok", paid: "ok", rejected: "bad", denied: "bad", error: "bad", review: "warn", pending: "warn", queued: "warn", submitting: "warn" };

// The exam beside a procedure (scribe.EXAM_SEPARATE): the modifier it lacks, or "" once it is there.
const separate = (r: any, x: string) => { const m = /add modifier (25|57)/.exec(x)?.[1] ?? ""; return r.cpt_codes.some((c: any) => c.modifiers.includes(m)) ? "" : m; };
const settled = (r: any, x: string) => (!r.no_insurer && x.startsWith("no insurance on file")) || (x.includes("add modifier") && !separate(r, x));

export default function Claims() {
  const [rows, setRows] = useState<any[]>([]), [seconds, setSeconds] = useState<any[]>([]);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [lost, setLost] = useState(""), [lostSeconds, setLostSeconds] = useState(""), [known, setKnown] = useState(false);   // known: the list has come at least once
  const [tab, setTab] = useState<number | null>(null);
  const [open, setOpen] = useState<{ id: string; edit: boolean; wait?: boolean } | null>(null);
  const loadRows = (background = false) => api("/claims", { background }).then((x) => { setRows(x); setLost(""); setKnown(true); }).catch((x) => setLost(errText(x)));
  const loadSeconds = async (background = false) => { if (!DEMO && billing()) await api("/second-claims", { background }).then((x) => { setSeconds(x); setLostSeconds(""); }).catch((x) => setLostSeconds(errText(x))); };
  const load = (background = false) => Promise.all([loadRows(background), loadSeconds(background)]);
  // Every 5 s while a claim is just going out, else once a minute: the list holds every unpaid claim, and each read is audited.
  const moving = rows.some((r) => ["pending", "queued", "submitting"].includes(r.clearinghouse_status) && Date.now() - Date.parse(r.next_attempt_at ?? r.created_at) < 120000);
  useEffect(() => void load(), []);
  useEffect(() => { const t = setInterval(() => load(true), moving ? 5000 : 60000); return () => clearInterval(t); }, [moving]);
  const [busy, setBusy] = useState("");
  const act = async (id: string, what: string, said = `${what} done`, body?: any) => {
    setBusy(id);
    try { await api(`/claims/${id}/${what}`, { method: "POST", body }); setMsg({ text: `Claim ${id.slice(0, 8)}: ${said}`, cls: "ok" }); await load(); }
    catch (x) { setMsg({ text: errText(x), cls: "bad" }); if ((x as any)?.status === 409) await loadRows(); }   // it changed meanwhile: show how it stands, below the reason
    setBusy("");
  };
  const show = (id: string, edit: boolean, wait = false) => { setTab(t); setOpen((o) => ({ id, edit: edit || (o?.id === id && o.edit), wait: wait || (o?.id === id && !!o.wait) })); };   // stay on this tab, and never close a half-filled form
  const review = rows.filter((r) => r.clearinghouse_status === "review" && !r.closed_at);
  const GROUPS: [string, (r: any) => boolean][] = [
    ["Needs review", (r) => (r.clearinghouse_status === "review" && !r.closed_at) || r.stuck],
    ["No answer", (r) => r.overdue],
    ["Sent", (r) => !r.overdue && !r.stuck && !r.closed_at && !["review", "paid", "denied", "rejected", "error"].includes(r.clearinghouse_status)],
    ["Paid", (r) => r.clearinghouse_status === "paid"],
    ["Denied", (r) => !r.closed_at && ["denied", "rejected", "error"].includes(r.clearinghouse_status)],
    ["Closed", (r) => r.closed_at && r.clearinghouse_status !== "paid"],
    ["All", () => true],
  ];
  const t = tab ?? (review.length ? 0 : GROUPS.length - 1);
  const shown = rows.filter(GROUPS[t][1]);
  if (["No answer", "Denied"].includes(GROUPS[t][0])) shown.reverse();   // oldest first: payers stop accepting late claims
  const unpaid = rows.filter((r) => r.clearinghouse_status !== "paid" && !r.closed_at).reduce((n, r) => n + Number(r.total_charges || 0), 0);
  const mine = rows.filter((r) => (billing() ? r.attention : r.can_answer)).length + seconds.filter((s) => s.attention).length;
  return (
    <Shell crumb={<b>Claims</b>} right={<span className="chipl">Test clearinghouse · nothing sent to payers</span>}>
      <div className="ph"><div><h1>Claims</h1><div className="sub">{known ? `$${unpaid.toFixed(2)} not paid yet · ${mine} need${mine === 1 ? "s" : ""} you` : !lost && "Loading..."}</div></div>{billing() && <a className="r btn" href={link("/claims/prices")}>Prices</a>}</div>
      <Msg m={msg} />
      <TryAgain what={known ? "The claims below may be out of date." : "The claims could not be loaded."} err={lost} again={() => loadRows()} />
      <TryAgain what="The claims to second insurers could not be loaded." err={lostSeconds} again={() => loadSeconds()} />
      <SecondClaims rows={seconds} done={(m) => { setMsg(m); return load(); }} />
      <div className="tabs" role="tablist">{GROUPS.map(([l, f], k) => <button key={l} role="tab" aria-selected={t === k} className={t === k ? "on" : ""} onClick={() => setTab(k)}>{l}{known && <b>{rows.filter(f).length}</b>}</button>)}</div>
      <div style={{ overflowX: "auto" }}><table>
        <thead><tr><th>Date</th><th>Patient</th><th>Codes</th><th>Charge</th><th>Status</th><th>Why / acknowledgements</th><th /></tr></thead>
        <tbody>
          {shown.map((r) => (<Fragment key={r.claim_id}>
            <tr className={r.clearinghouse_status === "review" && r === review[0] ? "sel" : ""}>
              <td className="muted day">{r.date_of_service}</td><td><b>{r.last_name}, {r.first_name}</b></td><td className="mono sm">{codeText(r)}</td><td className="mono" style={{ whiteSpace: "nowrap" }}>{usd(r.total_charges)}{r.to_do?.some((x: any) => x.kind === "price") && <span className="warn"> + ?</span>}</td>
              <td>{r.closed_at && r.clearinghouse_status !== "paid" ? <span className="pill">{r.self_pay_amount != null ? "patient billed" : `closed, was ${r.clearinghouse_status}`}</span> : <span className={"pill " + (CLS[r.clearinghouse_status] ?? "")}>{takenBack(r) ? "taken back" : r.clearinghouse_status}</span>}
                {r.environment !== "production" && <div className="muted sm" title={r.coding_version ?? ""}>TEST claim: not sent to a payer</div>}</td>
              <td className="sm">{r.closed_at && <div><b>{r.self_pay_amount != null ? `Billed to the patient, ${usd(r.self_pay_amount)}:` : "Closed:"}</b> {r.closed_reason}</div>}{r.correction_reason && <div><b>{r.frequency_code === "8" ? "Take back:" : "Corrected:"}</b> {r.correction_reason}</div>}
                {!r.closed_at && r.to_do?.map((x: any) => x.kind === "price"
                  ? <div key={x.code} className="warn">No price for {x.code} ({x.words}){billing() && <>: <a href={link(`/claims/prices?code=${x.code}`)}>{role() === "admin" ? "enter it" : "your administrator enters it"}</a></>}</div>
                  : <div key={x.drug.join()} className="warn">{x.given ? `How is ${x.given} billed?` : "Which drug was injected?"} {sentence(x.why)}</div>)}
                {r.clearinghouse_status === "review" && !r.closed_at && !r.no_insurer && !r.to_do?.length && !r.waiting_for_confirmation?.length && (r.review_reasons ?? []).every((x: string) => settled(r, x)) && <div>Complete now: approve it</div>}
                {r.waiting_for_confirmation?.length > 0 && <div className="warn">Waiting for {r.provider_name} to confirm: {r.waiting_for_confirmation.join(", ")}</div>}
                {r.overdue && <div className="warn">No answer from the payer{r.submitted_at && ` since ${r.submitted_at.slice(0, 10)}`}: ask them</div>}
                {r.stuck && <div className="warn">Not sent for more than a day: ask your administrator whether the billing worker is running</div>}
                {!r.overdue && !r.closed_at && r.check_on && ["submitted", "accepted"].includes(r.clearinghouse_status) && <div>Ask the payer again on {r.check_on}</div>}
                {r.review_reasons?.filter((x: string) => !settled(r, x)).map((x: string) => <div key={x}>{x}{separate(r, x) && r.clearinghouse_status === "review" && !r.closed_at && billing() && <> <button className="mini" disabled={busy === r.claim_id} onClick={() => act(r.claim_id, "exam-separate", `modifier ${separate(r, x)} added`)}>{r.provider_name} says it was separate: add {separate(r, x)}</button></>}</div>)}
                <span className="muted">{r.ack_999 && <div>999: {r.ack_999}</div>}{r.ack_277ca && <div>277CA: {r.ack_277ca}</div>}
                  {r.paid_amount != null && <div>paid ${r.paid_amount}, {r.second_status && r.second_status !== "closed" ? "left" : "patient owes"} ${r.patient_responsibility}{r.second_status === "paid" ? ", then the second insurer paid" : r.second_status && r.second_status !== "closed" ? " for the second insurer" : ""}</div>}
                  {r.denial_code && <div className="bad">denied {r.denial_code}</div>}{r.status_detail && <div style={{ whiteSpace: "pre-line" }}>{r.status_detail}</div>}</span></td>
              <td style={{ textAlign: "right" }}><span className="row claimacts">
                {r.clearinghouse_status === "review" && !r.closed_at && billing() && <>{role() !== "biller" && <a className="btn sm" href={link(`/visit?id=${r.encounter_id}`)}>Note</a>}{r.to_do?.some((x: any) => x.kind === "drug") ? <button className="primary mini" onClick={() => show(r.claim_id, false)}>Drug…</button> : <button className={r.review_reasons?.some((x: string) => separate(r, x)) ? "mini" : "primary mini"} disabled={busy === r.claim_id || r.waiting_for_confirmation?.length > 0 || r.to_do?.length > 0} onClick={() => act(r.claim_id, "approve", `approved, ${usd(r.total_charges)}`, { state: r.state })}>Approve and submit</button>}</>}
                {["submitted", "accepted"].includes(r.clearinghouse_status) && billing() && <button className="mini" onClick={() => act(r.claim_id, "remit")}>Post 835</button>}
                {["rejected", "error"].includes(r.clearinghouse_status) && r.paid_amount == null && !r.closed_at && billing() && <button className="mini" title="Send the same claim again, after fixing something outside it such as the member ID" onClick={() => act(r.claim_id, "resubmit")}>Resend</button>}
                {r.late && !r.closed_at && billing() && <button className="mini" onClick={() => show(r.claim_id, false, true)}>Still waiting…</button>}
                {r.no_insurer && ["review", "rejected", "error"].includes(r.clearinghouse_status) && (r.frequency_code ?? "1") === "1" && !r.closed_at && billing() && <button className="mini" onClick={() => show(r.claim_id, true)}>Bill the patient…</button>}
                {(r.late || CORRECTABLE.includes(r.clearinghouse_status)) && billing() && <button className="mini" onClick={() => show(r.claim_id, true)}>{takenBack(r) ? "Bill again" : r.closed_at ? "Correct" : r.clearinghouse_status === "paid" ? "Correct or take back" : "Correct or close"}</button>}
                {r.can_answer && <button className="primary mini" onClick={() => show(r.claim_id, true)}>Answer</button>}
                <button className="mini" onClick={() => show(r.claim_id, false)}>History</button></span></td>
            </tr>
            {open?.id === r.claim_id && <tr><td colSpan={7}>{open!.wait && <StillWaiting id={r.claim_id} onDone={(text) => { setOpen(null); setMsg({ text, cls: "ok" }); load(); }} />}<ClaimDetail key={r.claim_id} id={r.claim_id} edit={open!.edit} onChange={load} onClose={() => setOpen(null)}
              onDone={(text) => { setOpen(null); setMsg({ text, cls: "ok" }); setTab(0); load(); }} /></td></tr>}</Fragment>))}
        </tbody>
      </table></div>
      {known && shown.length === 0 && <p className="muted" style={{ padding: "12px 10px" }}>{rows.length ? "No claims in this list." : "No claims yet."}</p>}
    </Shell>
  );
}
