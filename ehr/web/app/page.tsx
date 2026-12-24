"use client";
// Sign in: password, then a 6-digit authenticator code (enrolled on first sign-in). A new or reset account starts with the
// one-time code from the administrator instead (components/SetUp.tsx).
import { useEffect, useState } from "react";
import { LEFT_OUT } from "@/components/Demo";
import { api, DEMO, go, HOME, qs, role } from "@/lib/api";
import { Authenticator } from "@/components/Authenticator";
import { SetUp } from "@/components/SetUp";

export default function Login() {
  const [email, setEmail] = useState("provider@demo.example");
  const [password, setPassword] = useState("");
  const [pending, setPending] = useState<string | null>(null);
  const [enroll, setEnroll] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [code, setCode] = useState("");
  const [err, setErr] = useState("");
  const [ended, setEnded] = useState(false), [changed, setChanged] = useState(false), [setup, setSetup] = useState(false);
  useEffect(() => { setEnded(qs("ended") === "1"); setChanged(qs("changed") === "1"); }, []);

  // The server's words, made actionable. 429 = too many attempts (the same answer for every account, real or not).
  const explain = (x: any, step: "password" | "code") =>
    x?.status === 429
      ? "Too many sign-in attempts. Wait 15 minutes, or ask a clinic admin to unlock your account."
      : x?.status === 401 && step === "code"
        ? "Code not accepted. Enter the newest code from your authenticator app (each code works once)."
        : x.message;

  async function signIn(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    try {
      const r = await api("/auth/login", { body: { email, password }, auth: "" });
      if (!r.mfa_enrolled) setEnroll(await api("/auth/mfa/enroll", { method: "POST", auth: r.pending_token }));
      setPending(r.pending_token);   // last: step 2 appears whole, or the authenticator's code would push "Sign in" away under a press
    } catch (x: any) {
      setErr(explain(x, "password"));
    }
  }

  async function verify(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    try {
      const r = await api("/auth/mfa/verify", { body: { code }, auth: pending! });
      sessionStorage.setItem("token", r.access_token);
      go(HOME[role() ?? "provider"]);
    } catch (x: any) {
      setCode("");
      if (x?.status === 401 && /token/.test(x.message)) {   // the password step is over 5 minutes old, or the sign-in was reset since
        setPending(null); setEnroll(null);
        return setErr("This sign-in ran out or was reset. Start again with your password, or with the one-time code if your administrator gave you one.");
      }
      setErr(explain(x, "code"));
    }
  }

  const top = (step: string) => <div className="cardtop"><span className="logo" aria-hidden="true" /><b>Aetheris</b><span className="muted sm">{step}</span></div>;
  if (setup) return <main className="signin"><h1 className="sr">Aetheris EHR</h1><SetUp email={/@demo\.example$/.test(email) ? "" : email} top={top} back={() => { setSetup(false); setErr(""); }} /></main>;
  return (
    <main className="signin">
      <h1 className="sr">Aetheris EHR</h1>
      {changed && !pending && <p className="msg ok" role="status">Your password was changed and every device signed out. Sign in with the new one.</p>}
      {ended && !pending && <p className="msg warn" role="status">Your session ended (signed out, timed out or ended from another device). Sign in again.{qs("lost") === "1" && " What was on the page and not saved yet is gone: check the visit you were working on."}</p>}
      {!pending ? (
        <form className="card" onSubmit={signIn}>
          {top("Step 1 of 2")}
          <h2 className="ttl">Sign in</h2>
          <p className="muted lead">Use your clinic email and password. A 6-digit code from your authenticator comes next.</p>
          <label>Email<input value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" /></label>
          <label style={{ marginTop: 12 }}>Password<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" /></label>
          <button className="primary big" style={{ width: "100%", marginTop: 16 }}>Continue <kbd>↵</kbd></button>
          {!DEMO && <p className="sm" style={{ marginTop: 14 }}><button type="button" className="link" style={{ marginBottom: 6 }} onClick={() => setSetup(true)}>I have a one-time code</button><br /><span className="muted">Forgot your password or lost your phone? Your clinic&apos;s administrator gives you one.</span></p>}
          <p className="muted sm" style={{ marginTop: 16 }}>Demo accounts: frontdesk@, technician@, provider@, biller@, admin@demo.example, password demo-password-1234.{DEMO && " In this demo any password and any 6-digit code work."}</p>
          {DEMO && <p className="muted sm" data-testid="left-out">{LEFT_OUT}</p>}
        </form>
      ) : (
        <form className="card" onSubmit={verify}>
          {top("Step 2 of 2")}
          {enroll ? (
            <>
              <h2 className="ttl">Set up your authenticator</h2>
              <p className="muted lead">Every account uses a second factor. Scan this with an authenticator app on your phone, then enter the 6-digit code it shows.</p>
              <Authenticator secret={enroll.secret} uri={enroll.otpauth_uri} />
            </>
          ) : <><h2 className="ttl">Enter your code</h2><p className="muted lead">Open your authenticator app and type the 6-digit code for <b style={{ color: "var(--ink)" }}>{email}</b>.</p></>}
          <label>6-digit code<input className="otp" inputMode="numeric" pattern="\d{6}" maxLength={6} value={code} onChange={(e) => setCode(e.target.value)} autoComplete="one-time-code" autoFocus /></label>
          <button className="primary big" style={{ width: "100%", marginTop: 14 }}>Sign in <kbd>↵</kbd></button>
          <div className="muted sm" style={{ marginTop: 16, display: "flex", justifyContent: "space-between" }}><span>5 wrong codes lock the account for 15 min</span></div>
        </form>
      )}
      {err && <p className="bad" role="alert">{err}</p>}
    </main>
  );
}
