"use client";
// What a patient gets on paper about money: the statement of what is left to pay, and the receipt (backend/app/statements.py says what is on them).
// usePaper() prints sheets from any page: they stand outside the app, are never seen on the screen, and while they stand the printer gets nothing else.
import { useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import "./paper.css";

const usd = (x: any) => `$${Number(x).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const plus = (a: string, b: string) => (Math.round(Number(a) * 100) + Math.round(Number(b) * 100)) / 100;
// with the year, always: paper is read later
export const longDay = (s: string) => new Date(s.slice(0, 10) + "T12:00:00").toLocaleDateString("en-US", { year: "numeric", month: "long", day: "numeric" });

export function usePaper() {
  const [sheets, setSheets] = useState<{ all: React.ReactNode } | null>(null);
  useEffect(() => {
    if (!sheets) return;
    document.body.classList.add("papers-on"); window.print();
    // for three minutes: the browser says "printing is over" (afterprint) too early on an iPad, and sometimes never
    const t = setTimeout(() => setSheets(null), 180000);
    return () => { clearTimeout(t); document.body.classList.remove("papers-on"); };
  }, [sheets]);
  return { print: useCallback((all: React.ReactNode) => setSheets({ all }), []), paper: sheets && createPortal(<div className="papers" data-testid="papers">{sheets.all}</div>, document.body) };
}

function Head({ c }: { c: any }) {
  const town = [[c.city, c.state].filter(Boolean).join(", "), c.zip].filter(Boolean).join(" ");
  return <header><div><b>{c.name}</b>{c.address_line && <div>{c.address_line}</div>}{town && <div>{town}</div>}</div>{c.phone && <b className="phone">{c.phone}</b>}</header>;
}

export function Statement({ s }: { s: any }) {
  const c = s.clinic, some = Number(s.ask) > 0, before = s.replaces.map((x: any) => longDay(x.day)).join(" and ");
  const place = [c.address_line, c.city, [c.state, c.zip].filter(Boolean).join(" ")].filter(Boolean).join(", ");
  return (
    <article className="sheet" data-testid="statement-paper" aria-label={`Statement for ${s.patient}`}>
      <Head c={c} />
      <address>{s.to.map((x: string, i: number) => <div key={i}>{x}</div>)}</address>
      <h1>{some ? "Statement" : `Please do not pay the statement of ${before}`}</h1>
      <p>{longDay(s.day)}. Patient: {s.patient}</p>
      {some ? <p className="ask"><span>Please pay</span> <b>{usd(s.ask)}</b></p>
        : <p className="ask"><span>{s.unknown.length ? "We do not know yet what is left to pay. We will write to you when we do." : "You do not owe us anything now."}</span></p>}
      {s.replaces.map((x: any) => <p key={x.day + x.amount}>The statement of {longDay(x.day)} asked for {usd(x.amount)}. <b>Please do not pay that amount.</b></p>)}
      {s.visits.length > 0 && <table>
        <thead><tr><th>Your visit</th><th>Charge</th><th>Insurance paid</th><th>Taken off</th><th>You paid</th><th>Left to pay</th></tr></thead>
        <tbody>{s.visits.map((v: any, i: number) => <tr key={i}><td>{longDay(v.day)}</td><td>{usd(v.charged)}</td><td>{v.insurance === null ? "not billed" : usd(v.insurance)}</td>
          <td>{v.taken_off === null ? "" : usd(plus(v.taken_off, v.not_charged))}</td><td>{usd(v.paid)}</td><td><b>{usd(v.left)}</b></td></tr>)}</tbody>
      </table>}
      {s.unknown.length > 0 && <section><h2>Not known yet</h2><ul>{s.unknown.map((u: any, i: number) => <li key={i}>Visit of {longDay(u.day)}: {u.why}</li>)}</ul>{some && <p>Please do not pay anything for {s.unknown.length > 1 ? "these visits" : "this visit"} now.</p>}</section>}
      {s.payments.length > 0 && <section><h2>Payments we have on file</h2><ul>{s.payments.map((p: any, i: number) => <li key={i}>{longDay(p.day)}: {p.kind === "refund" ? "we gave back" : "you paid"} {usd(p.amount)}{p.method !== "other" && ` (${p.method})`}{p.taken_back && <b>. Taken back on {longDay(p.taken_back)}: it does not count</b>}</li>)}</ul></section>}
      {some && <section><h2>How to pay</h2><p>At our front desk{place && <>, or by check to {c.name}, {place}. Please write the patient&apos;s name on the check</>}.</p></section>}
      <section><h2>Questions?</h2><p>{c.phone ? <>Call us: <b>{c.phone}</b>.</> : <>Ask at our front desk.</>} {some && "If you cannot pay all of it at once, or think something is wrong, please tell us."}</p></section>
      <footer>{some && "This statement replaces every earlier one. Payments are counted toward the oldest bill first. "}What came in after {longDay(s.day)} is not on this page.</footer>
    </article>
  );
}

export function Receipt({ r }: { r: any }) {
  const back = r.kind === "refund";
  return (
    <article className="sheet" data-testid="receipt-paper" aria-label={`Receipt for ${r.patient}`}>
      <Head c={r.clinic} />
      <h1>{back ? "Receipt for a refund" : "Receipt"}</h1>
      {r.taken_back && <p className="void">This {r.kind} was taken back on {longDay(r.taken_back)}. This receipt does not count.</p>}
      <p className="ask"><span>{back ? "Given back" : "Paid"}</span> <b>{usd(r.amount)}</b></p>
      <table className="plain"><tbody>
        <tr><th>Patient</th><td>{r.patient}</td></tr><tr><th>Date</th><td>{longDay(r.day)}</td></tr>{r.method !== "other" && <tr><th>How</th><td>{r.method[0].toUpperCase() + r.method.slice(1)}</td></tr>}
        <tr><th>{back ? "Given by" : "Received by"}</th><td>{r.taken_by}</td></tr><tr><th>Receipt number</th><td>{r.number}</td></tr></tbody></table>
      <footer>Thank you. Please keep this page.</footer>
    </article>
  );
}

// for the staff, on the screen: what the clinic's own details lack
export function Missing({ keys }: { keys: string[] }) {
  return <p className="warn" data-testid="clinic-missing">Your clinic&apos;s {keys.map((k) => (k === "phone" ? "phone number" : "address")).join(" and ")} {keys.length > 1 ? "are" : "is"} not on file, so the page cannot say {keys.includes("phone") ? "whom to call" : "where to send a check"}. An administrator enters {keys.length > 1 ? "them" : "it"} on the Balances page.</p>;
}
