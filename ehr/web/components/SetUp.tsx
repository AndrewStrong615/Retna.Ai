"use client";
// First sign-in, or after a reset: the one-time code from the administrator, then one's own password and phone, saved together.
// Until the last press nothing is saved, so a closed tab or a wrong digit costs nothing and the same code can be used again.
import { useState } from "react";
import { api, go, HOME, role } from "@/lib/api";
import { Authenticator, NewPassword, passwordHint } from "./Authenticator";

type Started = { setup_token: string; full_name: string; email: string; secret: string; otpauth_uri: string };

export function SetUp({ email: typed, top, back }: { email: string; top: (step: string) => React.ReactNode; back: () => void }) {
  const [email, setEmail] = useState(typed), [once, setOnce] = useState("");
  const [s, setS] = useState<Started | null>(null);
  const [a, setA] = useState(""), [b, setB] = useState(""), [code, setCode] = useState("");
  const [err, setErr] = useState(""), [busy, setBusy] = useState(false), [lost, setLost] = useState(false);   // lost: a save that got no answer may have gone through
  const run = async (what: () => Promise<void>) => { setBusy(true); setErr(""); try { await what(); } catch (x: any) {
    setErr(x.status === 429 ? "Too many attempts. Wait 15 minutes, or ask your administrator to unlock the account." : x.message);
  } setBusy(false); };

  const start = (e: React.FormEvent) => { e.preventDefault(); void run(async () => {
    try { setS(await api("/auth/setup", { body: { email, code: once }, auth: "" })); }
    catch (x: any) { throw x.status === 401 ? new Error("Email or code not accepted. A code works once and for 8 hours; ask your administrator for a new one if this one does not work.") : x; }
  }); };
  const finish = (e: React.FormEvent) => { e.preventDefault(); void run(async () => {
    if (passwordHint(a, b)) throw new Error(passwordHint(a, b));
    try {
      const r = await api("/auth/setup/finish", { body: { password: a, code }, auth: s!.setup_token });
      sessionStorage.setItem("token", r.access_token);
      go(HOME[role() ?? "provider"]);
      await new Promise(() => {});   // leaving
    } catch (x: any) {
      if (x.status === 422) setCode("");
      // the key just scanned belongs to this attempt: a new start shows a new one
      if (x.status === 401) { setS(null); setCode(""); throw new Error("That took longer than 15 minutes, so nothing was saved. Start again with the same code, and scan the new picture."); }
      if (x.status === 409) { setS(null); setCode(""); setOnce(""); throw new Error((lost ? "Your password and phone were probably saved the first time: go back to sign-in and try them. If that does not work, ask" : "This one-time code was used already, replaced or ran out. Ask") + " your administrator for a new code."); }
      if (!x.status || x.status >= 500) { setLost(true); throw new Error("The server did not answer. Press Save again."); }
      throw x;
    }
  }); };

  const bad = err && <p className="bad" role="alert" style={{ margin: "12px 0 0" }}>{err}</p>;
  return (
    <>
      {!s ? (
        <form className="card" onSubmit={start} data-testid="setup-start">
          {top("Set up 1 of 2")}
          <h2 className="ttl">One-time code</h2>
          <p className="muted lead">From your clinic&apos;s administrator. With it you choose your own password and connect your phone.</p>
          <label>Email<input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" /></label>
          <label style={{ marginTop: 12 }}>One-time code<input required value={once} onChange={(e) => setOnce(e.target.value)} maxLength={40} placeholder="XXXX-XXXX-XXXX" autoComplete="off" autoCapitalize="characters" spellCheck={false} style={{ fontFamily: "var(--mono)", letterSpacing: ".06em" }} autoFocus /></label>
          {bad}
          <button className="primary big" style={{ width: "100%", marginTop: 16 }} disabled={busy}>Next <kbd>↵</kbd></button>
          <p className="sm" style={{ marginTop: 14 }}><button type="button" className="link" style={{ padding: 0 }} onClick={back}>Back to sign-in</button></p>
        </form>
      ) : (
        <form className="card" onSubmit={finish} data-testid="setup-finish">
          {top("Set up 2 of 2")}
          <h2 className="ttl">Welcome, {s.full_name}</h2>
          <p className="muted lead">Choose a password only you know, then scan the picture with an authenticator app on your phone.</p>
          <input type="email" name="username" value={s.email} readOnly hidden autoComplete="username" />
          <NewPassword a={a} b={b} set={(x, y) => { setA(x); setB(y); }} />
          <div style={{ marginTop: 18 }}><Authenticator secret={s.secret} uri={s.otpauth_uri} /></div>
          <label>6-digit code the app shows<input className="otp" inputMode="numeric" pattern="\d{6}" maxLength={6} required value={code} onChange={(e) => setCode(e.target.value)} autoComplete="one-time-code" /></label>
          {bad}
          <button className="primary big" style={{ width: "100%", marginTop: 14 }} disabled={busy}>{busy ? "Saving…" : "Save and open the EHR"}</button>
        </form>
      )}
    </>);
}
