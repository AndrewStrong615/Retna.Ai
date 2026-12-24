"use client";
// The second insurers' part of paid claims (backend/app/second_claims.py): only there while something is open; the patient owes nothing for these visits yet.
import { useState } from "react";
import { api, errText, link } from "@/lib/api";
import { usd } from "@/components/Account";

const SAID: Record<string, string> = { review: "needs review", pending: "goes out by itself", submitting: "being sent", forwarded: "passed on by the first insurer" };
/** Also one whose first insurer's claim was corrected or taken back since: nothing hangs on it any more. */
export const settled = (s: any) => ["paid", "closed"].includes(s.status) || !s.stands;

export function SecondClaims({ rows, done }: { rows: any[]; done: (m: { text: string; cls: string }) => unknown }) {
  const [all, setAll] = useState(false), [busy, setBusy] = useState(false);
  const [ask, setAsk] = useState<{ id: string; what: "send" | "close"; text: string; sure: boolean; paid?: string; earlier?: string } | null>(null);
  const shown = rows.filter((s) => all || !settled(s)), over = rows.filter(settled).length;
  if (!rows.length) return null;
  const act = async (s: any, what: string, said: string, body: any = {}) => {
    setBusy(true);
    try { await api(`/second-claims/${s.second_id}/${what}`, { body }); setAsk(null); await done({ text: `${s.last_name}, ${s.first_name}: ${said}`, cls: "ok" }); }
    catch (x: any) {
      if (what === "send" && x.status === 422) setAsk({ id: s.second_id, what: "send", text: errText(x), sure: false });
      else if (what === "close" && x.status === 422 && !body.earlier_payment) setAsk({ id: s.second_id, what: "close", text: body.reason, sure: false, paid: errText(x) });      // a second insurer has paid before
      else await done({ text: errText(x), cls: "bad" });
    }
    setBusy(false);
  };
  return <section className="box" style={{ marginBottom: 18 }} data-testid="second-claims"><h2>Second insurers{over > 0 && <button className="mini r" onClick={() => setAll(!all)}>{all ? "Hide what is settled" : `Show settled (${over})`}</button>}</h2>
    {shown.length === 0 ? <p className="muted" style={{ margin: 0 }}>Nothing is open.</p> : <div style={{ overflowX: "auto" }}><table>
      <thead><tr><th>Date</th><th>Patient</th><th>Insurer</th><th>Left by the first</th><th>Status</th><th /></tr></thead>
      <tbody>{shown.map((s) => {
        const stuck = s.stands && (["review", "rejected", "error", "denied"].includes(s.status) || s.late), form = ask?.id === s.second_id && ask;
        return <tr key={s.second_id}><td className="muted day">{s.date_of_service}</td><td><a className="nmlink" href={link(`/patient?id=${s.patient_id}`)}>{s.last_name}, {s.first_name}</a></td>
          <td>{s.payer_id}<div className="muted sm">after {s.first_payer ?? "the first insurer"}</div></td><td className="mono">{usd(s.first_left)}</td>
          <td className="sm"><span className={"pill " + (s.attention ? "warn" : s.status === "paid" ? "ok" : "")}>{SAID[s.status] ?? s.status}</span>
            {s.status === "paid" && <div>paid {usd(s.paid_amount)}, patient owes {usd(s.patient_responsibility)}</div>}{s.denial_code && <div className="bad">denied {s.denial_code}</div>}
            {!s.stands && <div className="muted">Outdated: the first insurer&apos;s claim was corrected or taken back since.</div>}{s.stands && s.late && <div className="warn">No answer for more than 30 days: ask them</div>}{s.stands && s.stuck && <div className="warn">Not sent for more than a day: ask your administrator whether the billing worker is running</div>}
            {s.status_detail && <div className="muted" style={{ whiteSpace: "pre-line" }}>{s.status_detail}</div>}</td>
          <td style={{ textAlign: "right" }}>{form ? <form style={{ display: "grid", gap: 8, textAlign: "left" }} onSubmit={(e) => { e.preventDefault(); void (form.what === "send" ? act(s, "send", "goes to the second insurer", { not_on_file: true }) : act(s, "close", form.earlier === "stands" ? "the earlier payment counts" : "the patient owes what the first insurer left", { reason: form.text, ...(form.earlier && { earlier_payment: form.earlier }) })); }}>
              {form.what === "send" ? <label className="row"><input type="checkbox" required checked={form.sure} onChange={(e) => setAsk({ ...form, sure: e.target.checked })} /><span>{form.text}. I asked: it is not on file.</span></label>
                : <label>Why does nothing come from {s.payer_id}?<input autoFocus required minLength={3} maxLength={500} value={form.text} placeholder="e.g. plan ended before the visit" onChange={(e) => setAsk({ ...form, text: e.target.value })} /></label>}
              {form.paid && <fieldset style={{ border: 0, padding: 0, margin: 0 }}><legend>{form.paid}.</legend>{[["stands", "It stands: the patient owes only the rest"], ["taken back", "They took it back"]].map(([k, w]) =>
                <label key={k} className="row"><input type="radio" required name={`earlier-${s.second_id}`} checked={form.earlier === k} onChange={() => setAsk({ ...form, earlier: k })} /><span>{w}</span></label>)}</fieldset>}
              <div className="row"><button className="primary mini" disabled={busy}>{form.what === "send" ? "Send it" : form.earlier === "stands" ? "Count the earlier payment" : `The patient owes ${usd(s.first_left)}`}</button><button type="button" className="mini" disabled={busy} onClick={() => setAsk(null)}>Cancel</button></div></form>
            : <span className="row claimacts">{stuck && <button className={(s.status === "review" ? "primary " : "") + "mini"} disabled={busy} onClick={() => act(s, "send", "goes to the second insurer")}>{s.status === "review" ? "Send" : "Send again"}</button>}
              {s.undecided && !["pending", "submitting"].includes(s.status) && <button className="mini" disabled={busy} onClick={() => act(s, "remit", "the answer is posted")}>Post 835</button>}
              {stuck && <button className="mini" disabled={busy} onClick={() => setAsk({ id: s.second_id, what: "close", text: "", sure: false })}>Bill the patient…</button>}{s.stands && s.status === "closed" && <button className="mini" disabled={busy} onClick={() => act(s, "send", "goes to the second insurer")}>Send after all</button>}</span>}</td></tr>; })}</tbody></table></div>}
  </section>;
}
