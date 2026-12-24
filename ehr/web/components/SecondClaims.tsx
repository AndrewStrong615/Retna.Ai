"use client";
// The second insurers' part of paid claims (backend/app/second_claims.py): only there while something is open; the patient owes nothing for these visits yet.
import { useState } from "react";
import { api, errText, link } from "@/lib/api";
import { usd } from "@/components/Account";

const SAID: Record<string, string> = { review: "needs review", pending: "goes out by itself", submitting: "being sent", forwarded: "passed on by the first insurer" };
/** Also one whose first insurer's claim was corrected or taken back since, or that was sent again: nothing hangs on it any more. */
export const settled = (s: any) => ["paid", "closed"].includes(s.status) || !s.stands;

export function SecondClaims({ rows, done }: { rows: any[]; done: (m: { text: string; cls: string }) => unknown }) {
  const [all, setAll] = useState(false), [busy, setBusy] = useState(false);
  const [ask, setAsk] = useState<{ id: string; what: "send" | "close"; text: string; number: string; none: boolean; owes: string } | null>(null);
  const shown = rows.filter((s) => all || !settled(s)), over = rows.filter(settled).length;
  if (!rows.length) return null;
  const act = async (s: any, what: string, said: string, body: any = {}) => {
    setBusy(true);
    try { await api(`/second-claims/${s.second_id}/${what}`, { body }); setAsk(null); await done({ text: `${s.last_name}, ${s.first_name}: ${said}`, cls: "ok" }); }
    catch (x: any) {
      if (what === "send" && x.detail?.message) setAsk({ id: s.second_id, what: "send", text: errText(x), number: x.detail.number ?? "", none: false, owes: "" });      // it had a claim for this visit before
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
            {["paid", "closed"].includes(s.status) && <div>{s.status === "paid" && `paid ${usd(s.paid_amount)}, `}patient owes {usd(s.patient_responsibility)}</div>}{s.denial_code && <div className="bad">denied {s.denial_code}</div>}
            {!s.stands && <div className="muted">{s.superseded_at ? "Sent again, or changed by hand, since." : "Outdated: the first insurer's claim was corrected or taken back since."}</div>}{s.stands && s.late && <div className="warn">No answer for more than 30 days: ask them</div>}{s.stands && s.stuck && <div className="warn">Not sent for more than a day: ask your administrator whether the billing worker is running</div>}
            {s.status_detail && <div className="muted" style={{ whiteSpace: "pre-line" }}>{s.status_detail}</div>}</td>
          <td style={{ textAlign: "right" }}>{form ? <form style={{ display: "grid", gap: 8, textAlign: "left", minWidth: 240, maxWidth: 420 }} onSubmit={(e) => { e.preventDefault(); void (form.what === "send" ? act(s, "send", "goes to the second insurer", form.none ? { not_on_file: true } : { replaces: form.number.trim() }) : act(s, "close", `the patient owes ${usd(form.owes)}`, { reason: form.text, patient_owes: form.owes })); }}>
              {form.what === "send" ? <fieldset style={{ border: 0, padding: 0, margin: 0, display: "grid", gap: 8 }}><legend style={{ marginBottom: 8 }}>{form.text}</legend>
                <label className="row" style={{ flexWrap: "nowrap" }}><input type="radio" name={`has-${s.second_id}`} checked={!form.none} onChange={() => setAsk({ ...form, none: false })} /><span>A claim, and this one replaces it. Its number there:</span></label>
                {!form.none && <input aria-label="The insurer's claim number" required maxLength={50} value={form.number} onChange={(e) => setAsk({ ...form, number: e.target.value })} />}
                <label className="row" style={{ flexWrap: "nowrap" }}><input type="radio" name={`has-${s.second_id}`} checked={form.none} onChange={() => setAsk({ ...form, none: true })} /><span>Nothing for this visit: I asked</span></label></fieldset>
                : <>{s.paid_before && <div className="warn">A second insurer has paid for this visit before (Show settled). If that payment still counts, enter what it left.</div>}
                  <label>The patient owes ($)<input type="number" autoFocus required min={0} max={Number(s.first_left)} step="0.01" value={form.owes} onChange={(e) => setAsk({ ...form, owes: e.target.value })} /></label>
                  <label>Why?<input required minLength={3} maxLength={500} value={form.text} placeholder="e.g. plan ended before the visit" onChange={(e) => setAsk({ ...form, text: e.target.value })} /></label></>}
              <div className="row"><button className="primary mini" disabled={busy}>{form.what === "send" ? "Send it" : "Save"}</button><button type="button" className="mini" disabled={busy} onClick={() => setAsk(null)}>Cancel</button></div></form>
            : <span className="row claimacts">{stuck && <button className={(s.status === "review" ? "primary " : "") + "mini"} disabled={busy} onClick={() => act(s, "send", "goes to the second insurer")}>{s.status === "review" ? "Send" : "Send again"}</button>}
              {s.undecided && !["pending", "submitting"].includes(s.status) && <button className="mini" disabled={busy} onClick={() => act(s, "remit", "the answer is posted")}>Post 835</button>}
              {(stuck || (s.stands && settled(s))) && <button className="mini" disabled={busy} onClick={() => setAsk({ id: s.second_id, what: "close", text: "", number: "", none: false, owes: stuck && !s.paid_before ? Number(s.first_left).toFixed(2) : "" })}>{stuck ? "Bill the patient…" : "Change what the patient owes…"}</button>}{s.stands && s.status === "closed" && <button className="mini" disabled={busy} onClick={() => act(s, "send", "goes to the second insurer")}>Send after all</button>}</span>}</td></tr>; })}</tbody></table></div>}
  </section>;
}
