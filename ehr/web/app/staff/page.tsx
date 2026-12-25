"use client";
// The clinic's accounts, for the administrator: add someone, correct a name or NPI, change a role, reset a sign-in, close an account.
// Nobody sees or sets another person's password: adding and resetting give a one-time code to hand over in person. Every rule is
// the server's (app/staff.py, migration 042); what gives access asks for the administrator's own 6-digit code when the last one is
// over 15 minutes old (the server answers 428), and then carries on where it was.
import { useEffect, useState } from "react";
import { askBeforeLeaving } from "@/lib/keys";
import { api, claim, errText, link, type Role } from "@/lib/api";
import { Msg, ROLE_NAME, Shell } from "@/components/Shell";
import { Modal } from "@/components/encounter/Modal";
import "@/components/encounter/encounter.css";
import { TryAgain } from "@/components/TryAgain";

type Notice = { text: string; cls: string } | null;
type Issued = { name: string; email: string; code: string; expires_at: string };
const when = (s: string) => new Date(s).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
const plural = (n: number, one: string, many: string) => (n === 1 ? `1 ${one}` : `${n} ${many}`);

export default function Staff() {
  const [rows, setRows] = useState<any[] | null>(null);
  const [msg, setMsg] = useState<Notice>(null);
  const [lost, setLost] = useState("");   // why it could not be loaded
  const [open, setOpen] = useState<string | "new" | null>(null);
  const [issued, setIssued] = useState<Issued | null>(null);
  const [ask, setAsk] = useState<((ok: boolean) => void) | null>(null);   // the 6-digit question, while one is waiting
  const load = () => api<any[]>("/users").then((x) => { setRows(x); setLost(""); }).catch((x) => { setRows(null); setLost(errText(x)); });
  useEffect(() => void load(), []);
  useEffect(() => { if (issued) return askBeforeLeaving(() => "The one-time code is not shown again. Leave without it?") as () => void; }, [issued]);

  // Send it; if the server first wants to know that it is really the administrator, ask and send the same thing once more.
  const send = async (path: string, body?: unknown, method = "POST") => {
    const once = () => api(path, { method, body }).catch((x: any) => {
      if (!x.status || x.status >= 500) throw new Error("The server did not answer, so this may or may not have been saved. Close this window and look at the list. If a one-time code got lost, open the person and reset the sign-in: that gives a new one.");
      throw x;
    });
    try { return await once(); }
    catch (x: any) {
      if (x.status !== 428) throw x;
      const ok = await new Promise<boolean>((done) => setAsk(() => done));
      setAsk(null);
      if (!ok) throw new Error("Nothing was changed.");
      return once();
    }
  };
  const close = () => { setOpen(null); void load(); };   // read again each time: something may have been saved before an error, or by somebody else
  const done = (text: string) => { setOpen(null); setMsg({ text, cls: "ok" }); void load(); };
  const giveCode = (p: { full_name: string; email: string }, r: any) => { setOpen(null); setMsg(null); setIssued({ name: p.full_name, email: p.email, code: r.code, expires_at: r.expires_at }); void load(); };

  const admins = (rows ?? []).filter((u) => u.role === "admin" && !u.disabled_at);
  const active = (rows ?? []).filter((u) => !u.disabled_at), closed = (rows ?? []).filter((u) => u.disabled_at);
  const row = (u: any) => (
    <button key={u.user_id} className="li" style={{ flexWrap: "wrap", rowGap: 4 }} onClick={() => { setMsg(null); setOpen(u.user_id); }} data-testid="person">
      <div style={{ flex: "1 1 220px", minWidth: 0 }}><b>{u.full_name}</b> <span className="muted">{ROLE_NAME[u.role as Role]}</span><div className="m" style={{ overflowWrap: "anywhere" }}>{u.email}</div></div>
      <div className="r" style={{ flexWrap: "wrap", justifyContent: "flex-end" }}>
        {!u.disabled_at && u.role === "provider" && !u.npi && <span className="pill warn">NPI missing</span>}
        {!u.disabled_at && u.locked_until && <span className="pill warn">locked until {new Date(u.locked_until).toLocaleTimeString([], { timeStyle: "short" })}</span>}
        <State u={u} /></div>
    </button>);
  return (
    <Shell crumb={<b>Staff</b>}>
      <div style={{ maxWidth: 860 }}>
        <div className="ph"><div><h1>Staff</h1><div className="sub">Everyone who can sign in at this clinic.</div></div>
          <div className="r"><a className="btn" href={link("/bring")}>Bring patients from an old system</a><button className="primary" onClick={() => { setMsg(null); setOpen("new"); }}>Add a person</button></div></div>
        <Msg m={msg} />
        <TryAgain what="Could not load the accounts." err={lost} again={load} />
        {rows && admins.filter((u) => u.has_password).length === 1 && <div className="callout" style={{ marginBottom: 14 }} data-testid="one-admin">You are the only administrator. If you lose your phone or password, nobody here can let you back in: {admins.length > 1 ? "the second administrator has not used their one-time code yet." : "add a second administrator. A person has one role, so a doctor who becomes Admin can no longer sign visits."}</div>}
        {rows === null && !lost && <p className="muted">Loading…</p>}
        {rows && <div className="qlist">{active.map(row)}</div>}
        {closed.length > 0 && <details style={{ marginTop: 18 }}><summary className="muted">Closed accounts ({closed.length})</summary><div className="qlist" style={{ marginTop: 8 }}>{closed.map(row)}</div></details>}
      </div>
      {open === "new" && <Add send={send} onClose={close} onCode={giveCode} />}
      {open && open !== "new" && rows && <Manage key={open} u={rows.find((u) => u.user_id === open)} send={send} onClose={close} onCode={giveCode} onDone={done} />}
      {issued && <Code c={issued} onClose={() => setIssued(null)} />}
      {ask && <Confirm answer={ask} />}
    </Shell>
  );
}

function State({ u }: { u: any }) {
  if (u.disabled_at) return <span className="pill">closed {new Date(u.disabled_at).toLocaleDateString([], { dateStyle: "medium" })}</span>;
  if (!u.has_password) return u.code_expires_at && new Date(u.code_expires_at) > new Date()
    ? <span className="pill info">code valid until {when(u.code_expires_at)}</span> : <span className="pill warn">code ran out: reset sign-in</span>;
  return <span className="muted sm">{u.last_sign_in ? `Last sign-in ${when(u.last_sign_in)}` : "No sign-in on record"}</span>;
}

type Send = (path: string, body?: unknown, method?: string) => Promise<any>;
type Fields = { full_name: string; email: string; npi: string; role: Role };

function PersonFields({ f, set, self }: { f: Fields; set: (f: Fields) => void; self?: boolean }) {
  return (
    <>
      <label>Name, as it should stand on notes and letters<input data-autofocus required minLength={2} maxLength={120} value={f.full_name} onChange={(e) => set({ ...f, full_name: e.target.value })} placeholder={f.role === "provider" ? "Dr. Ana Ruiz" : "Ana Ruiz"} /></label>
      <label>Email, used to sign in<input type="email" required disabled={self} maxLength={254} value={f.email} onChange={(e) => set({ ...f, email: e.target.value })} autoComplete="off" /></label>
      <label>Role<select value={f.role} disabled={self} onChange={(e) => set({ ...f, role: e.target.value as Role })}>{(Object.keys(ROLE_NAME) as Role[]).map((r) => <option key={r} value={r}>{ROLE_NAME[r]}</option>)}</select></label>
      {(f.role === "provider" || f.npi) && <label>NPI (10 digits, goes on every claim)<input inputMode="numeric" maxLength={14} value={f.npi} onChange={(e) => set({ ...f, npi: e.target.value })} /></label>}
    </>);
}

function Add({ send, onClose, onCode }: { send: Send; onClose: () => void; onCode: (p: Fields, r: any) => void }) {
  const [f, setF] = useState<Fields>({ full_name: "", email: "", npi: "", role: "technician" });
  const [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const save = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setErr("");
    try { onCode(f, await send("/users", { ...f, npi: f.npi || null })); } catch (x) { setErr(errText(x)); setBusy(false); }
  };
  return (
    <Modal label="Add a person" narrow onClose={() => !busy && onClose()} testId="add-person">
      <form onSubmit={save} style={{ display: "grid", gap: 12 }}>
        <h2>Add a person</h2>
        <PersonFields f={f} set={(x) => { setF(x); setErr(""); }} />
        <p className="muted sm" style={{ margin: 0 }}>You get a one-time code to hand over. They choose their own password and set up their own phone with it.</p>
        {err && <p className="bad" role="alert" style={{ margin: 0 }}>{err}</p>}
        <div className="row"><button className="primary" disabled={busy}>{busy ? "Adding…" : "Add and show the code"}</button><button type="button" onClick={onClose} disabled={busy}>Cancel</button></div>
      </form>
    </Modal>);
}

// What stays behind when a doctor's account is closed or stops being a doctor's: nobody else can sign their visits.
const Left = ({ u }: { u: any }) => (!u.open_visits && !u.booked ? null
  : <div className="callout r" role="alert" data-testid="left-behind">{u.open_visits > 0 && <p style={{ margin: 0 }}><b>{plural(u.open_visits, "visit is", "visits are")} not signed.</b> Only {u.full_name} can do that; afterwards other doctors can only cancel. Ask for the signature first.</p>}
    {u.booked > 0 && <p style={{ margin: u.open_visits ? "6px 0 0" : 0 }}><b>{plural(u.booked, "patient is", "patients are")} booked with {u.full_name}.</b> Give them another doctor on the Schedule.</p>}</div>);

function Manage({ u, send, onClose, onCode, onDone }: { u: any; send: Send; onClose: () => void; onCode: (p: Fields, r: any) => void; onDone: (text: string) => void }) {
  const [was] = useState<Fields>({ full_name: u.full_name, email: u.email, npi: u.npi ?? "", role: u.role });   // as opened: the list may be read again behind this window
  const [f, setF] = useState<Fields>(was);
  const [step, setStep] = useState<"" | "reset" | "close">("");
  const [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const self = u.user_id === claim("sub"), path = `/users/${u.user_id}`;
  const role = f.role !== was.role;
  // only what was changed here: this list may be older than what another administrator saved
  const changed = { ...(f.full_name !== was.full_name && { full_name: f.full_name }), ...(f.email !== was.email && { email: f.email }), ...(f.npi !== was.npi && { npi: f.npi || null }), ...(role && { role: f.role }) };
  const dirty = Object.keys(changed).length > 0;
  const run = async (what: () => Promise<void>) => { setBusy(true); setErr(""); try { await what(); } catch (x) { setErr(errText(x)); setBusy(false); } };
  const save = (e: React.FormEvent) => { e.preventDefault(); void run(async () => {
    await send(path, changed, "PATCH");
    onDone(`Saved.${role && u.has_password ? ` ${f.full_name} signs in again and then works as ${ROLE_NAME[f.role]}.` : ""}`);
  }); };
  const bad = err && <p className="bad" role="alert" style={{ margin: 0 }}>{err}</p>;
  const back = <button type="button" onClick={() => { setStep(""); setErr(""); }} disabled={busy}>Back</button>;
  return (
    <Modal label={u.full_name} narrow onClose={() => !busy && onClose()} testId="manage">
      {u.disabled_at ? <div style={{ display: "grid", gap: 12 }}>
        <h2>{u.full_name}</h2>
        <p style={{ margin: 0 }}>Closed {when(u.disabled_at)}. Notes and signatures stay as they are.</p>{bad}
        <div className="row"><button className="primary" disabled={busy} onClick={() => run(async () => { await send(`${path}/disabled`, { disabled: false }); onDone(`${u.full_name} can sign in again${u.has_password ? " with the password and phone they had" : " once you reset their sign-in"}.`); })}>Open the account again</button><button onClick={onClose} disabled={busy}>Cancel</button></div>
      </div> : step === "reset" ? <div style={{ display: "grid", gap: 12 }}>
        <h2>Reset sign-in for {u.full_name}?</h2>
        <p style={{ margin: 0 }}>For a forgotten password or a lost phone. The old password and phone stop working at once and every device is signed out. Give the new code only to {u.full_name}, in person.</p>{bad}
        <div className="row"><button className="primary" disabled={busy} onClick={() => run(async () => onCode(was, await send(`${path}/reset`)))}>{busy ? "Resetting…" : "Reset and show the code"}</button>{back}</div>
      </div> : step === "close" ? <div style={{ display: "grid", gap: 12 }}>
        <h2>Close the account of {u.full_name}?</h2>
        <p style={{ margin: 0 }}>They are signed out everywhere at once and cannot sign in. Everything they wrote stays. You can open the account again.</p>
        <Left u={u} />{bad}
        <div className="row"><button className="primary" disabled={busy} onClick={() => run(async () => { await send(`${path}/disabled`, { disabled: true }); onDone(`The account of ${u.full_name} is closed.`); })}>{busy ? "Closing…" : "Close the account"}</button>{back}</div>
      </div> : <form onSubmit={save} style={{ display: "grid", gap: 12 }}>
        <h2>{u.full_name}</h2>
        <PersonFields f={f} set={(x) => { setF(x); setErr(""); }} self={self} />
        {role && was.role === "provider" && <Left u={u} />}
        {role && f.role === "admin" && <p className="muted sm" style={{ margin: 0 }}>An administrator can add people, reset sign-ins and close accounts, yours included. It replaces their work as {ROLE_NAME[was.role]}.</p>}
        {bad}
        <div className="row"><button className="primary" disabled={busy || !dirty}>{busy ? "Saving…" : "Save"}</button><button type="button" onClick={onClose} disabled={busy}>Cancel</button></div>
        <hr style={{ width: "100%", border: 0, borderTop: "1px solid var(--line2)", margin: "4px 0" }} />
        {self ? <p className="muted sm" style={{ margin: 0 }}>This is your own account: another administrator changes its email or role, resets its sign-in or closes it. Your password is under Sessions.</p>
          : dirty ? <p className="muted sm" style={{ margin: 0 }}>Save first to reset the sign-in or close the account.</p>
          : <div className="row"><button type="button" disabled={busy} onClick={() => setStep("reset")}>{u.has_password ? "Reset sign-in" : "New one-time code"}</button>
            {u.locked_until && <button type="button" disabled={busy} onClick={() => run(async () => { await send(`${path}/unlock`); onDone(`${u.full_name} can try again now.`); })}>Unlock</button>}
            <button type="button" disabled={busy} onClick={() => setStep("close")}>Close account</button></div>}
      </form>}
    </Modal>);
}

// Shown once: the server keeps only a fingerprint of it.
function Code({ c, onClose }: { c: Issued; onClose: () => void }) {
  return (
    <Modal label="One-time code" narrow onClose={() => {}} testId="one-time-code">
      <h2>One-time code for {c.name}</h2>
      <p className="mono" data-testid="code" style={{ font: "700 30px var(--mono)", letterSpacing: ".04em", textAlign: "center", padding: "14px 0", margin: "10px 0", background: "var(--bg)", borderRadius: 10 }}>{c.code}</p>
      <p>Write it down and hand it to {c.name} yourself. On the sign-in page they press <b>I have a one-time code</b> and enter <b style={{ overflowWrap: "anywhere" }}>{c.email}</b> and this code.</p>
      <p className="muted">It works once, until {when(c.expires_at)}. It is not shown again; if it gets lost, reset the sign-in for a new one.</p>
      <div className="row"><button className="primary" onClick={onClose}>I have written it down</button></div>
    </Modal>);
}

function Confirm({ answer }: { answer: (ok: boolean) => void }) {
  const [code, setCode] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const go = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setErr("");
    try { await api("/auth/confirm", { body: { code } }); answer(true); }
    catch (x: any) { setErr(x.status === 429 ? "Too many wrong codes. Wait 15 minutes." : errText(x)); setCode(""); setBusy(false); }
  };
  return (
    <Modal label="Is it you?" narrow onClose={() => !busy && answer(false)} testId="confirm-code">
      <form onSubmit={go} style={{ display: "grid", gap: 12 }}>
        <h2>Is it you?</h2>
        <p style={{ margin: 0 }}>This gives somebody access to patient records. Enter the 6-digit code from your own authenticator app.</p>
        <label>6-digit code<input data-autofocus className="otp" inputMode="numeric" pattern="\d{6}" maxLength={6} required value={code} onChange={(e) => setCode(e.target.value)} autoComplete="one-time-code" /></label>
        {err && <p className="bad" role="alert" style={{ margin: 0 }}>{err}</p>}
        <div className="row"><button className="primary" disabled={busy}>Continue</button><button type="button" onClick={() => answer(false)} disabled={busy}>Cancel</button></div>
      </form>
    </Modal>);
}
