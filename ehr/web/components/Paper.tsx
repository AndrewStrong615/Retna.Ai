"use client";
// What a patient gets on paper about money: the statement of what is left to pay, and the receipt (backend/app/statements.py says what is on them).
// usePaper() prints sheets from any page: they stand outside the app, are never seen on the screen, and while they stand the printer gets nothing else.
// The page has no margin of its own (the sheet brings it): else the browser prints its own lines there, with the web address and the patient's number in it.
import { useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { errText } from "@/lib/api";
import "./paper.css";

// what the desk is told when the answer to a press on Print did not come: pressing again is safe, the server knows the press by its number
export const notPrinted = (x: any) => (x?.status && x.status < 500 ? errText(x) : "No answer from the server, so nothing was printed. Press Print again: nobody gets two.");

export const usd = (x: any) => `$${Number(x).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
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
  return { print: useCallback((all: React.ReactNode) => setSheets({ all }), []), paper: sheets && createPortal(<div className="papers" data-testid="papers"><style>{"@page { margin: 0; }"}</style>{sheets.all}</div>, document.body) };
}

function Head({ c }: { c: any }) {
  const town = [[c.city, c.state].filter(Boolean).join(", "), c.zip].filter(Boolean).join(" ");
  return <header><div><b>{c.name}</b>{c.address_line && <div>{c.address_line}</div>}{town && <div>{town}</div>}</div>{c.phone && <b className="phone">{c.phone}</b>}</header>;
}

// One sheet, or as many as it needs: who it is about stands at the top of each, because loose sheets of two patients must not be mixed up.
function Sheet({ what, who, children, ...rest }: { what: string; who: string; children: React.ReactNode; "data-testid": string }) {
  return <article className="sheet" aria-label={`${what} for ${who}`} {...rest}>
    <table className="frame"><thead><tr><td>{what} · {who}</td></tr></thead><tbody><tr><td>{children}</td></tr></tbody><tfoot><tr><td /></tr></tfoot></table></article>;
}

export function Statement({ s }: { s: any }) {
  const c = s.clinic, some = Number(s.ask) > 0, before = s.replaces.map((x: any) => longDay(x.day)).join(" and ");
  const place = [c.address_line, c.city, [c.state, c.zip].filter(Boolean).join(" ")].filter(Boolean).join(", ");
  return (
    <Sheet data-testid="statement-paper" what={`${some ? "Statement" : "Letter"} of ${longDay(s.day)}`} who={s.patient}>
      <Head c={c} />
      <address>{s.to.map((x: string, i: number) => <div key={i}>{x}</div>)}</address>
      <h1>{some ? "Your bill" : `Please do not pay our earlier statement of ${before}`}</h1>
      <p>{longDay(s.day)}. Patient: {s.patient}</p>
      {some ? <p className="ask"><span>Please pay</span> <b>{usd(s.ask)}</b></p>
        : <p className="ask"><span>{s.unknown.length ? "We do not know yet what is left to pay. We will write to you if there is anything to pay." : "You do not owe us anything now."}</span></p>}
      {s.replaces.map((x: any) => <p key={x.day + x.amount}>Our earlier statement of {longDay(x.day)} asked for {usd(x.amount)}. <b>Please do not pay that amount.</b></p>)}
      {s.replaces.length > 0 && <p>If you have already sent it, please call us.</p>}
      {s.visits.length > 0 && <table>
        <thead><tr><th>Your visit</th><th>Charge</th><th>Insurance paid</th><th>Discount</th><th>You paid</th><th>Left to pay</th></tr></thead>
        <tbody>{s.visits.map((v: any, i: number) => <tr key={i}><td>{longDay(v.day)}</td><td data-label="Charge">{usd(v.charged)}</td>
          {v.together != null ? <td colSpan={2} data-label="Insurance and discount">{usd(plus(v.together, v.not_charged))} together</td> : <><td data-label="Insurance paid">{v.insurance === null ? "not billed" : usd(v.insurance)}</td><td data-label="Discount">{usd(plus(v.taken_off, v.not_charged))}</td></>}
          <td data-label="You paid">{usd(v.paid)}</td><td data-label="Left to pay"><b>{usd(v.left)}</b></td></tr>)}</tbody>
      </table>}
      {s.unknown.length > 0 && <section><h2>Not known yet</h2><ul>{s.unknown.map((u: any, i: number) => <li key={i}>Visit of {longDay(u.day)}: {u.why}</li>)}</ul>{some && <p>Please do not pay anything for {s.unknown.length > 1 ? "these visits" : "this visit"} now.</p>}</section>}
      {s.payments.length > 0 && <section><h2>Payments since our last statement</h2><ul>{s.payments.map((p: any, i: number) => <li key={i}>{longDay(p.day)}: {p.kind === "refund" ? "we gave back" : "you paid"} {usd(p.amount)}{p.method !== "other" && ` (${p.method})`}{p.taken_back && <b>. This payment is not counted: it did not go through or was entered by mistake ({longDay(p.taken_back)})</b>}</li>)}</ul></section>}
      {some && <section><h2>How to pay</h2><p>At our front desk{place && <>, or by check to {c.name}, {place}. Please write the patient&apos;s name on the check</>}.</p></section>}
      <section><h2>Questions?</h2><p>{c.phone ? <>Call us: <b>{c.phone}</b>.</> : <>Ask at our front desk.</>} {some && "If you cannot pay all of it at once, or think something is wrong, please tell us."}</p></section>
      <footer>{some && "This statement replaces every earlier one. Payments are counted toward the oldest visit first. "}Payments we received after this page was printed are not on it.</footer>
    </Sheet>
  );
}

export function Receipt({ r }: { r: any }) {
  const back = r.kind === "refund";
  return (
    <Sheet data-testid="receipt-paper" what="Receipt" who={r.patient}>
      <Head c={r.clinic} />
      <h1>{back ? "Receipt for a refund" : "Receipt"}</h1>
      {r.taken_back && <p className="void">This receipt does not count. The {r.kind} did not go through or was entered by mistake ({longDay(r.taken_back)}).</p>}
      <p className="ask"><span>{back ? "Given back" : "Paid"}</span> <b>{usd(r.amount)}</b></p>
      <table className="plain"><tbody>
        <tr><th>Patient</th><td>{r.patient}</td></tr><tr><th>Date</th><td>{longDay(r.day)}</td></tr>{r.method !== "other" && <tr><th>{back ? "Given back by" : "Paid by"}</th><td>{r.method[0].toUpperCase() + r.method.slice(1)}</td></tr>}
        <tr><th>{back ? "Entered by" : "Received by"}</th><td>{r.taken_by}</td></tr><tr><th>Receipt number</th><td>{r.number}</td></tr></tbody></table>
      {!r.taken_back && <footer>{!back && "Thank you. "}Please keep this page.</footer>}
    </Sheet>
  );
}

// for the staff, on the screen: what the clinic's own details lack
export function Missing({ keys }: { keys: string[] }) {
  return <p className="warn" data-testid="clinic-missing">Your clinic&apos;s {keys.map((k) => (k === "phone" ? "phone number" : "address")).join(" and ")} {keys.length > 1 ? "are" : "is"} not on file, so the page cannot say {keys.includes("phone") ? "whom to call" : "where to send a check"}. An administrator enters {keys.length > 1 ? "them" : "it"} on the Balances page.</p>;
}
